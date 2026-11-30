import random
from celery import Celery
from celery.schedules import crontab
from celery.utils.log import get_task_logger
from jinja2 import Template

from app.config import settings
from app.sync_db import get_sync_db
from app.utils.alerts import send_alert
from app.utils.rate_limiter import can_send_message, record_message_sent
from app.utils.linkedin_client import (
    get_linkedin_profile_unipile,
    send_message_unipile,
    extract_profile_slug,
    LinkedInCheckpointError,
)
from app.utils.security import scan_inbound_text, PromptInjectionError
from app.utils.llm_parser import parse_alumni_reply

celery_app = Celery("envoy_worker", broker=settings.REDIS_URL, backend=settings.REDIS_URL)
logger = get_task_logger(__name__)

celery_app.conf.beat_schedule = {
    "nightly-stale-alumni-fetch": {
        "task": "app.tasks.schedule_stale_alumni_outreach",
        "schedule": crontab(hour=2, minute=0),
    },
}
celery_app.conf.timezone = "Asia/Kolkata"

TEMPLATES = [
    Template(
        "Hi {{ first_name }}, hope you're doing great! We're updating our official "
        "alumni directory for the {{ batch }} batch. Are you still with "
        "{{ last_company }}, or have you transitioned to a new role recently? "
        "Just a quick one-line reply helps us keep records accurate!"
    ),
    Template(
        "Hey {{ first_name }}! Checking in from the college alumni cell. We're "
        "running a quick periodic check on our records. Could you confirm your "
        "current company and designation whenever you get a moment? Thanks a ton!"
    ),
    Template(
        "Hello {{ first_name }}, greetings from your alma mater! We are compiling "
        "current placement records for the {{ batch }} batch. Could you share your "
        "latest work update (current organization and city)? Best wishes!"
    ),
]


def _get_next_available_account():
    with get_sync_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, account_name, unipile_account_id FROM linkedin_accounts "
                "WHERE status = 'ACTIVE' AND unipile_account_id IS NOT NULL "
                "ORDER BY last_used_at ASC NULLS FIRST"
            )
            for acc_id, name, unipile_id in cur.fetchall():
                if can_send_message(str(acc_id)):
                    cur.execute(
                        "UPDATE linkedin_accounts SET last_used_at = NOW() WHERE id = %s",
                        (acc_id,),
                    )
                    return {
                        "id": acc_id,
                        "account_name": name,
                        "unipile_account_id": unipile_id,
                    }
    return None


def _mark_account_cooldown(account_id: int, account_name: str, reason: str):
    with get_sync_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE linkedin_accounts SET status = 'COOLDOWN' WHERE id = %s",
                (account_id,),
            )
    send_alert(f"Account [{account_name}] moved to COOLDOWN. Reason: {reason}")


@celery_app.task(name="app.tasks.schedule_stale_alumni_outreach")
def schedule_stale_alumni_outreach():
    with get_sync_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, first_name, graduation_year, current_company, linkedin_url
                FROM alumni
                WHERE verification_status = 'STALE'
                  AND last_verified_at < NOW() - INTERVAL '180 days'
                  AND linkedin_url IS NOT NULL
                ORDER BY last_verified_at ASC
                LIMIT 150
                FOR UPDATE SKIP LOCKED;
                """
            )
            rows = cur.fetchall()
            for i, (row_id, fname, grad_year, company, li_url) in enumerate(rows):
                dispatch_linkedin_message.apply_async(
                    kwargs={
                        "alumni_id": str(row_id),
                        "first_name": fname,
                        "batch": str(grad_year),
                        "last_company": company,
                        "profile_url": li_url,
                    },
                    countdown=i * 180 + random.randint(0, 60),
                )
                cur.execute(
                    "UPDATE alumni SET verification_status = 'OUTREACH_QUEUED' WHERE id = %s",
                    (row_id,),
                )
    logger.info(f"Queued {len(rows)} stale alumni for staggered outreach.")


@celery_app.task(bind=True, max_retries=3, name="app.tasks.dispatch_linkedin_message")
def dispatch_linkedin_message(
    self, alumni_id: str, first_name: str, batch: str, last_company: str, profile_url: str
):
    account = _get_next_available_account()
    if not account:
        logger.warning("All active Unipile accounts hit daily limit. Retrying in 1 hour.")
        raise self.retry(countdown=3600)

    try:
        profile = get_linkedin_profile_unipile(account["unipile_account_id"], profile_url)
        provider_id = profile.get("provider_id")
        live_company = (profile.get("current_company") or "").strip()

        if provider_id:
            with get_sync_db() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE alumni SET linkedin_provider_id = %s WHERE id = %s",
                        (provider_id, alumni_id),
                    )

        if live_company and last_company and live_company.lower() != last_company.strip().lower():
            with get_sync_db() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE alumni
                        SET current_company = %s,
                            current_designation = COALESCE(%s, current_designation),
                            current_location = COALESCE(%s, current_location),
                            last_verified_at = NOW(),
                            verification_status = 'COMPLETED'
                        WHERE id = %s
                        """,
                        (
                            live_company,
                            profile.get("current_designation"),
                            profile.get("current_location"),
                            alumni_id,
                        ),
                    )
            logger.info(f"Auto-reconciled {first_name} via profile sync ({live_company}); skipped DM.")
            return {"status": "auto_reconciled", "company": live_company}

        message_body = random.choice(TEMPLATES).render(
            first_name=first_name,
            batch=batch,
            last_company=last_company or "your previous organization",
        )

        result = send_message_unipile(
            account_id=account["unipile_account_id"],
            provider_id=provider_id,
            message_text=message_body,
            is_connected=profile.get("is_connected", False),
        )
        record_message_sent(str(account["id"]))

        with get_sync_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO outreach_log
                        (alumni_id, linkedin_account_id, profile_url, message_text, status)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (alumni_id, account["id"], profile_url, message_body, result),
                )
                cur.execute(
                    "UPDATE alumni SET verification_status = 'CONTACTED' WHERE id = %s",
                    (alumni_id,),
                )

        logger.info(f"Sent ({result}) to {first_name} via [{account['account_name']}].")
        return {"status": "success", "result": result, "account_used": account["account_name"]}

    except LinkedInCheckpointError as e:
        _mark_account_cooldown(account["id"], account["account_name"], str(e))
        raise self.retry(countdown=60)

    except Exception as e:
        logger.error(f"Failed to process {alumni_id}: {e}")
        with get_sync_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE alumni SET verification_status = 'STALE' WHERE id = %s",
                    (alumni_id,),
                )
        return {"status": "failed", "error": str(e)}


@celery_app.task(name="app.tasks.process_inbound_reply")
def process_inbound_reply(sender_provider_id: str, reply_text: str, profile_url: str = ""):
    try:
        scan_inbound_text(reply_text)
        extracted = parse_alumni_reply(reply_text)

        with get_sync_db() as conn:
            with conn.cursor() as cur:
                row = None
                if sender_provider_id:
                    cur.execute(
                        """
                        SELECT id FROM alumni
                        WHERE linkedin_provider_id = %s
                          AND verification_status IN ('CONTACTED', 'OUTREACH_QUEUED')
                        LIMIT 1
                        """,
                        (sender_provider_id,),
                    )
                    row = cur.fetchone()

                if not row and profile_url:
                    reply_slug = extract_profile_slug(profile_url)
                    cur.execute(
                        """
                        SELECT id FROM alumni
                        WHERE linkedin_url LIKE %s
                          AND verification_status IN ('CONTACTED', 'OUTREACH_QUEUED')
                        LIMIT 1
                        """,
                        (f"%/in/{reply_slug}%",),
                    )
                    row = cur.fetchone()

                if not row:
                    logger.warning(f"No matching contacted alumni for sender: {sender_provider_id}")
                    return

                alumni_id = row[0]

                if extracted.confidence_score >= 0.85:
                    cur.execute(
                        """
                        UPDATE alumni
                        SET current_company = COALESCE(%s, current_company),
                            current_designation = COALESCE(%s, current_designation),
                            current_location = COALESCE(%s, current_location),
                            last_verified_at = NOW(),
                            verification_status = 'COMPLETED',
                            raw_reply_text = %s
                        WHERE id = %s
                        """,
                        (
                            extracted.current_company,
                            extracted.current_designation,
                            extracted.current_location,
                            reply_text,
                            alumni_id,
                        ),
                    )
                    logger.info(f"Auto-verified alumni {alumni_id} (conf={extracted.confidence_score:.2f})")
                else:
                    cur.execute(
                        """
                        UPDATE alumni
                        SET verification_status = 'NEEDS_HUMAN_REVIEW',
                            raw_reply_text = %s
                        WHERE id = %s
                        """,
                        (reply_text, alumni_id),
                    )
                    logger.info(f"Flagged alumni {alumni_id} for human review (conf={extracted.confidence_score:.2f})")

                cur.execute(
                    """
                    UPDATE outreach_log
                    SET reply_received_at = NOW(), status = 'REPLY_RECEIVED'
                    WHERE id = (
                        SELECT id FROM outreach_log
                        WHERE alumni_id = %s AND reply_received_at IS NULL
                        ORDER BY sent_at DESC
                        LIMIT 1
                    )
                    """,
                    (str(alumni_id),),
                )

    except PromptInjectionError:
        logger.warning(f"Blocked prompt injection from sender {sender_provider_id}")
    except Exception as e:
        logger.error(f"Error parsing reply from {sender_provider_id}: {e}")