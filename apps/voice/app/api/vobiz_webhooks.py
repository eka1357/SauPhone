"""Vobiz HTTP callbacks (/vobiz/answer, /vobiz/ring, /vobiz/hangup) and media WebSocket."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, HTTPException, Query, Request, Response, WebSocket
from fastapi.responses import JSONResponse
from loguru import logger
from pipecat.frames.frames import EndFrame, Frame, InputAudioRawFrame, OutputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat_vobiz import VobizFrameSerializer, parse_vobiz_start

from app.settings import Settings
from app.telephony.vobiz_provider import (
    VobizProvider,
    build_answer_xml,
    build_public_base_url,
    verify_call_sig,
    verify_vobiz_callback_headers,
)

router = APIRouter(prefix="/vobiz", tags=["vobiz"])

ECHO_SPIKE_DURATION_S = 15.0


class _EchoAudioProcessor(FrameProcessor):
    """Temporary M1.1 processor: convert inbound PCM frames to outbound audio frames."""

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            await self.push_frame(
                OutputAudioRawFrame(
                    audio=frame.audio,
                    sample_rate=frame.sample_rate,
                    num_channels=frame.num_channels,
                ),
                direction,
            )
        else:
            await self.push_frame(frame, direction)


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


async def run_echo_media_session(
    websocket: WebSocket,
    *,
    call_id: str,
    start: dict[str, object],
    settings: Settings,
    duration_s: float = ECHO_SPIKE_DURATION_S,
) -> None:
    """Temporary M1.1 echo pipeline (15 s), then hang up via Vobiz DELETE endpoint.

    Removed in M1.2 when replaced by the Pipecat + Sarvam voice pipeline.
    """
    stream_id = str(start["stream_id"])
    vobiz_call_id = str(start.get("call_id") or "")
    encoding = str(start.get("encoding") or "audio/x-mulaw")
    sample_rate = int(str(start.get("sample_rate") or 8000))

    serializer = VobizFrameSerializer(
        stream_id=stream_id,
        call_id=vobiz_call_id or None,
        auth_id=settings.vobiz_auth_id or None,
        auth_token=settings.vobiz_auth_token or None,
        params=VobizFrameSerializer.InputParams(
            encoding=encoding,
            vobiz_sample_rate=sample_rate,
            auto_hang_up=False,
        ),
    )
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=serializer,
        ),
    )

    pipeline = Pipeline([transport.input(), _EchoAudioProcessor(), transport.output()])
    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=sample_rate,
            audio_out_sample_rate=sample_rate,
        ),
    )
    runner = PipelineRunner(handle_sigint=False, handle_sigterm=False)

    async def _stop_after_delay() -> None:
        await asyncio.sleep(duration_s)
        logger.info("M1.1 echo window elapsed (call_id={}, duration_s={})", call_id, duration_s)
        await task.queue_frame(EndFrame())

    stop_task = asyncio.create_task(_stop_after_delay())
    try:
        await runner.run(task)
    finally:
        stop_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await stop_task
        if vobiz_call_id:
            try:
                await VobizProvider(settings).hangup_call(vobiz_call_id)
            except Exception as exc:
                logger.error("Failed to hang up call after echo (call_id={}): {}", call_id, exc)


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
    logger.info(
        "Vobiz ring callback (call_id={}, call_uuid={}, event={}, status={})",
        call_id,
        str(form.get("CallUUID", "")),
        str(form.get("Event", "")),
        str(form.get("CallStatus", "")),
    )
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
    logger.info(
        "Vobiz hangup callback (call_id={}, call_uuid={}, event={}, cause={}, duration={})",
        call_id,
        str(form.get("CallUUID", "")),
        str(form.get("Event", "")),
        str(form.get("HangupCause", "")),
        str(form.get("Duration", "")),
    )
    return JSONResponse({"status": "ok"}, status_code=200)


@router.websocket("/media")
async def vobiz_media(
    websocket: WebSocket,
    call_id: str = Query(default=""),
    sig: str = Query(default=""),
) -> None:
    """Accept Vobiz bidirectional audio stream after verifying HMAC sig."""
    settings: Settings = websocket.app.state.settings
    if not verify_call_sig(settings.app_secret, call_id, sig):
        logger.warning("Vobiz media WS rejected: invalid sig (call_id={})", call_id)
        await websocket.accept()
        await websocket.close(code=1008, reason="Invalid signature")
        return

    await websocket.accept()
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
    await run_echo_media_session(websocket, call_id=call_id, start=start, settings=settings)
