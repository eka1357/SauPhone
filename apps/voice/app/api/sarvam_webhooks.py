"""POST /sarvam/webhook: the result of one Sarvam Voice Agent call (ADR-021).

Sarvam does not sign webhooks, so the call carries our own HMAC in `webhook_config.metadata`
(`sig = HMAC-SHA256(APP_SECRET, hunt_id + ":" + call_id)`), checked in constant time. Deliveries
are processed once per `attempt_id`. The payload (transcript, variables, numbers) is never logged.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from loguru import logger

from app.settings import Settings
from app.telephony.sarvam_va_provider import verify_webhook_sig
from app.workers.sarvam import first_delivery, get_sarvam_worker

router = APIRouter(prefix="/sarvam", tags=["sarvam"])


def _metadata(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Sarvam echoes metadata inside webhook_config; accept a top-level copy as well."""
    config = payload.get("webhook_config")
    if isinstance(config, Mapping) and isinstance(config.get("metadata"), Mapping):
        nested: Mapping[str, Any] = config["metadata"]
        return nested
    top = payload.get("metadata")
    return top if isinstance(top, Mapping) else {}


@router.post("/webhook")
async def sarvam_webhook(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Body must be JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object")

    meta = _metadata(payload)
    hunt_id = str(meta.get("hunt_id") or "")
    call_id = str(meta.get("call_id") or "")
    sig = str(meta.get("sig") or "")
    if not verify_webhook_sig(settings.app_secret, hunt_id, call_id, sig):
        logger.warning("Sarvam webhook rejected: bad signature (call_id={})", call_id[:40])
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    attempt_id = str(payload.get("attempt_id") or "")
    worker = get_sarvam_worker(call_id)
    if worker is None or worker.hunt_id != hunt_id:
        logger.warning("Sarvam webhook for an unknown or finished call (call_id={})", call_id)
        return JSONResponse({"status": "unknown_call"})
    if worker.attempt_id and attempt_id and attempt_id != worker.attempt_id:
        logger.warning("Sarvam webhook for another attempt (call_id={})", call_id)
        return JSONResponse({"status": "attempt_mismatch"})
    if not first_delivery(attempt_id or f"call:{call_id}"):
        return JSONResponse({"status": "duplicate"})

    await worker.on_webhook(payload)
    return JSONResponse({"status": "ok"})
