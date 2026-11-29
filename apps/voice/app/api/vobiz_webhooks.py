"""Vobiz HTTP callbacks (/vobiz/answer, /vobiz/ring, /vobiz/hangup) and media WebSocket.

Pipecat and app.voice are imported lazily inside the WebSocket handler so demo mode and CI
never pay for or load the live voice stack.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request, Response, WebSocket
from fastapi.responses import JSONResponse
from loguru import logger

from app.settings import Settings
from app.telephony.vobiz_provider import (
    build_answer_xml,
    build_public_base_url,
    verify_call_sig,
    verify_vobiz_callback_headers,
)
from app.workers.live import get_live_worker, is_finished_live_call

router = APIRouter(prefix="/vobiz", tags=["vobiz"])


def _get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _require_vobiz_signature(request: Request, settings: Settings) -> None:
    base_url = build_public_base_url(settings.public_base_url, request.url.path)
    valid, _ = verify_vobiz_callback_headers(
        settings.vobiz_auth_token,
        base_url,
        request.headers,
    )
    if not valid:
        raise HTTPException(status_code=403, detail="Invalid Vobiz callback signature")


@router.post("/answer")
async def vobiz_answer(
    request: Request,
    call_id: str = Query(default=""),
    sig: str = Query(default=""),
) -> Response:
    """Return Vobiz bidirectional Stream XML after verifying Vobiz signature and HMAC sig."""
    settings = _get_settings(request)
    _require_vobiz_signature(request, settings)

    if not verify_call_sig(settings.app_secret, call_id, sig):
        logger.warning("Vobiz answer rejected: invalid call sig (call_id={})", call_id)
        raise HTTPException(status_code=403, detail="Invalid call signature")

    form = await request.form()
    vobiz_call_uuid = str(form.get("CallUUID", ""))
    logger.info("Vobiz answer callback (call_id={}, call_uuid={})", call_id, vobiz_call_uuid)

    worker = get_live_worker(call_id)
    if worker is not None:
        await worker.on_answer(vobiz_call_uuid=vobiz_call_uuid)

    xml = build_answer_xml(settings.public_base_url, call_id, sig)
    return Response(content=xml, media_type="application/xml", status_code=200)


@router.post("/ring")
async def vobiz_ring(
    request: Request,
    call_id: str = Query(default=""),
) -> JSONResponse:
    """Handle signed Vobiz ring callback quickly (< 3 s)."""
    settings = _get_settings(request)
    _require_vobiz_signature(request, settings)
    form = await request.form()
    vobiz_call_uuid = str(form.get("CallUUID", ""))
    call_status = str(form.get("CallStatus", ""))
    logger.info(
        "Vobiz ring callback (call_id={}, call_uuid={}, event={}, status={})",
        call_id,
        vobiz_call_uuid,
        str(form.get("Event", "")),
        call_status,
    )
    worker = get_live_worker(call_id)
    if worker is not None:
        await worker.on_ring(vobiz_call_uuid=vobiz_call_uuid, call_status=call_status)
    return JSONResponse({"status": "ok"}, status_code=200)


@router.post("/hangup")
async def vobiz_hangup(
    request: Request,
    call_id: str = Query(default=""),
) -> JSONResponse:
    """Handle signed Vobiz hangup callback quickly (< 3 s)."""
    settings = _get_settings(request)
    _require_vobiz_signature(request, settings)
    form = await request.form()
    vobiz_call_uuid = str(form.get("CallUUID", ""))
    cause = str(form.get("HangupCause", ""))
    call_status = str(form.get("CallStatus", ""))
    duration = str(form.get("Duration", ""))
    logger.info(
        "Vobiz hangup callback (call_id={}, call_uuid={}, event={}, cause={}, duration={})",
        call_id,
        vobiz_call_uuid,
        str(form.get("Event", "")),
        cause,
        duration,
    )
    worker = get_live_worker(call_id)
    if worker is not None:
        await worker.on_hangup(
            vobiz_call_uuid=vobiz_call_uuid,
            cause=cause,
            call_status=call_status,
            duration=duration,
        )
    return JSONResponse({"status": "ok"}, status_code=200)


@router.websocket("/media")
async def vobiz_media(
    websocket: WebSocket,
    call_id: str = Query(default=""),
    sig: str = Query(default=""),
) -> None:
    """Accept Vobiz bidirectional audio stream and run the live Pipecat + Sarvam pipeline."""
    settings: Settings = websocket.app.state.settings
    if not verify_call_sig(settings.app_secret, call_id, sig):
        logger.warning("Vobiz media WS rejected: invalid sig (call_id={})", call_id)
        await websocket.accept()
        await websocket.close(code=1008, reason="Invalid signature")
        return

    await websocket.accept()
    from pipecat_vobiz import parse_vobiz_start

    try:
        start = await parse_vobiz_start(websocket)
    except ValueError as exc:
        logger.warning("Vobiz media WS invalid start frame (call_id={}): {}", call_id, exc)
        await websocket.close(code=1008, reason="Invalid start event")
        return

    logger.info(
        "Vobiz media WS started (call_id={}, vobiz_call_id={}, encoding={}, sample_rate={})",
        call_id,
        start.get("call_id"),
        start.get("encoding"),
        start.get("sample_rate"),
    )

    if settings.app_mode != "live":
        logger.warning(
            "Vobiz media WS closing: live voice pipeline disabled in APP_MODE={} (call_id={})",
            settings.app_mode,
            call_id,
        )
        await websocket.close(code=1011, reason="Live mode is disabled")
        return

    if not settings.has_sarvam_key:
        logger.error("Vobiz media WS closing: SARVAM_API_KEY is missing (call_id={})", call_id)
        await websocket.close(code=1011, reason="SARVAM_API_KEY is missing")
        return

    worker = get_live_worker(call_id)
    if worker is None and is_finished_live_call(call_id):
        logger.info("Vobiz media WS arrived after call already ended (call_id={})", call_id)
        await websocket.close(code=1000, reason="Call already ended")
        return

    from app.voice.context import build_test_context, get_call_context, pop_call_context
    from app.voice.pipeline import run_live_call

    if worker is not None:
        ctx = worker.context or get_call_context(call_id)
        if ctx is None:
            logger.error(
                "Vobiz media WS closing: live worker missing context (call_id={})", call_id
            )
            await websocket.close(code=1011, reason="Missing call context")
            return
        try:
            settings.tts_voice_for(ctx.language)
        except ValueError as exc:
            logger.error("Vobiz media WS closing: {} (call_id={})", exc, call_id)
            await websocket.close(code=1011, reason="TTS voice not configured")
            return
        await worker.on_media_start(websocket, start, run_live_call_fn=run_live_call)
        return

    context = get_call_context(call_id)
    registered_standalone = context is not None
    if context is None:
        context = build_test_context(settings)
        logger.info("Using fallback test call context (call_context=test, call_id={})", call_id)

    try:
        settings.tts_voice_for(context.language)
    except ValueError as exc:
        logger.error("Vobiz media WS closing: {} (call_id={})", exc, call_id)
        await websocket.close(code=1011, reason="TTS voice not configured")
        return

    try:
        await run_live_call(
            websocket,
            call_id=call_id,
            start=start,
            settings=settings,
            context=context,
        )
    finally:
        if registered_standalone:
            pop_call_context(call_id)
