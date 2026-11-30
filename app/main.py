import hashlib
import hmac
import json
from fastapi import FastAPI, Request, HTTPException
from app.config import settings
from app.tasks import process_inbound_reply

app = FastAPI(title="Project Envoy")


def _verify_unipile_signature(raw_body: bytes, sig_header: str | None) -> bool:
    if not settings.UNIPILE_WEBHOOK_SECRET:
        return True
    if not sig_header:
        return False

    parts = dict(item.split("=", 1) for item in sig_header.split(",") if "=" in item)
    timestamp, received_sig = parts.get("t"), parts.get("v0")
    if not timestamp or not received_sig:
        return False

    signed_payload = f"{timestamp}.{raw_body.decode('utf-8')}".encode("utf-8")
    expected = hmac.new(
        settings.UNIPILE_WEBHOOK_SECRET.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, received_sig)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/webhooks/unipile/messages")
async def unipile_message_webhook(request: Request):
    raw_body = await request.body()
    if not _verify_unipile_signature(raw_body, request.headers.get("unipile-signature")):
        raise HTTPException(status_code=401, detail="Invalid Unipile signature")

    event = json.loads(raw_body)
    if event.get("type") != "message.new":
        return {"received": True}

    payload = event.get("payload") or {}
    if payload.get("is_sender") is True:
        return {"received": True}

    text = (payload.get("text") or "").strip()
    sender = payload.get("sender") or {}
    sender_id = sender.get("attendee_provider_id") or payload.get("sender_id") or ""

    if text and sender_id:
        process_inbound_reply.delay(sender_provider_id=sender_id, reply_text=text)

    return {"received": True}