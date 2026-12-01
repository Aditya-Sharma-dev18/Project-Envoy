from urllib.parse import urlparse
import httpx
from app.config import settings


class LinkedInCheckpointError(Exception):
    pass


CHECKPOINT_ERROR_TYPES = {
    "errors/account_restricted",
    "errors/action_required",
    "errors/password_reset_required",
    "errors/unknown_authentication_context",
}


def extract_profile_slug(profile_url: str) -> str:
    path = urlparse(profile_url).path.strip("/")
    parts = [p for p in path.split("/") if p]
    if "in" in parts:
        idx = parts.index("in")
        if idx + 1 < len(parts):
            return parts[idx + 1]
    return parts[-1] if parts else profile_url


def _headers() -> dict:
    return {
        "X-API-KEY": settings.UNIPILE_API_KEY,
        "accept": "application/json",
    }


def _check_response(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except Exception:
        data = {}

    if resp.status_code in (401, 403) or data.get("type") in CHECKPOINT_ERROR_TYPES:
        raise LinkedInCheckpointError(
            data.get("detail") or data.get("title") or f"HTTP {resp.status_code}"
        )

    resp.raise_for_status()
    return data


def _parse_headline(headline: str | None) -> tuple[str | None, str | None]:
    if not headline:
        return None, None
    for sep in (" at ", " @ "):
        if sep in headline:
            role, company = headline.split(sep, 1)
            return role.strip(), company.split("|")[0].strip()
    return headline.strip(), headline.strip()


def get_linkedin_profile_unipile(account_id: str, profile_url: str) -> dict:
    slug = extract_profile_slug(profile_url)
    url = f"{settings.UNIPILE_BASE_URL.rstrip('/')}/{account_id}/users/{slug}"

    with httpx.Client(timeout=30.0) as client:
        resp = client.get(url, headers=_headers())
        data = _check_response(resp)

    experiences = data.get("work_experience") or []
    current_exp = experiences[0] if experiences else {}
    specifics = data.get("specifics") or {}

    headline = data.get("description") or data.get("headline")
    parsed_role, parsed_company = _parse_headline(headline)

    return {
        "provider_id": data.get("id") or data.get("provider_id"),
        "current_company": current_exp.get("company") or data.get("company") or parsed_company,
        "current_designation": current_exp.get("position") or parsed_role,
        "current_location": data.get("location"),
        "is_connected": specifics.get("network_distance") == "FIRST_DEGREE"
        or data.get("network_distance") == "FIRST_DEGREE"
        or bool(data.get("is_relationship")),
    }

def send_message_unipile(
    account_id: str,
    provider_id: str,
    message_text: str,
    is_connected: bool = False,
) -> str:
    base = settings.UNIPILE_BASE_URL.rstrip("/")
    json_headers = {**_headers(), "content-type": "application/json"}

    with httpx.Client(timeout=30.0) as client:
        if is_connected:
            resp = client.post(
                f"{base}/{account_id}/chats/send",
                headers=json_headers,
                json={
                    "users_ids": provider_id,
                    "text": message_text,
                },
            )
            _check_response(resp)
            return "SENT_DM"

        resp = client.post(
            f"{base}/{account_id}/users/me/relation-requests",
            headers=json_headers,
            json={
                "user_id": provider_id,
                "message": message_text[:300],
            },
        )
        _check_response(resp)
        return "SENT_CONNECT_NOTE"

    with httpx.Client(timeout=30.0) as client:
        if is_connected:
            resp = client.post(
                f"{base}/{account_id}/chats",
                headers=_headers(),
                data={
                    "attendees_ids": provider_id,
                    "text": message_text,
                },
            )
            _check_response(resp)
            return "SENT_DM"

        resp = client.post(
            f"{base}/{account_id}/users/invite",
            headers={**_headers(), "content-type": "application/json"},
            json={
                "provider_id": provider_id,
                "message": message_text[:300],
            },
        )
        _check_response(resp)
        return "SENT_CONNECT_NOTE"