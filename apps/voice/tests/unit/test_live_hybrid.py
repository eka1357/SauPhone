"""Offline unit tests for M1.2b: LiveCallWorker, webhooks, hybrid hunts, stop, hangup, read-back."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import jsonschema
import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pipecat.frames.frames import (
    EndWorkerFrame,
    Frame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    TTSSpeakFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import FunctionCallParams
from pipecat.workers.runner import WorkerRunner
from starlette.websockets import WebSocketDisconnect

from app.core.clock import RealClock, VirtualClock
from app.core.dial_guard import DialCounters, ShopRecord
from app.core.hunt import CallState as HuntCallState
from app.core.hunt import HuntRun
from app.core.orchestrator import HuntOrchestrator
from app.core.playbook import load_playbook
from app.core.states import (
    CALL_CONFIRMED,
    CALL_FAILED,
    CALL_NEEDS_CHECK,
    CALL_NO_ANSWER,
    CALL_STOPPED,
    HUNT_EXHAUSTED,
    HUNT_FOUND,
)
from app.core.transcript_evidence import transcript_evidence
from app.core.verify_rules import decide
from app.main import STATIC_DIR, create_app
from app.services.hunts import HuntManager, build_hybrid_run
from app.settings import REPO_ROOT, Settings
from app.telephony.vobiz_provider import sign_call_id
from app.voice import context as voice_context
from app.voice import pipeline as voice_pipeline
from app.voice.caption_tap import CaptionTap
from app.voice.lines import early_stop_for
from app.voice.pipeline import CallMetricsReport, build_call_pipeline
from app.voice.tools import (
    CallState as VoiceCallState,
)
from app.voice.tools import (
    build_tools_schema,
    normalize_raw_record_answer,
    register_call_tools,
)
from app.workers import live as live_workers
from app.workers.live import (
    LiveCallWorker,
    clear_live_workers,
    get_live_worker,
    map_pipeline_end_reason,
    map_unanswered_hangup_cause,
)

IST = ZoneInfo("Asia/Kolkata")
OPEN_WINDOW_IST = datetime(2026, 11, 29, 14, 0, tzinfo=IST)
CLOSED_WINDOW_IST = datetime(2026, 11, 29, 23, 0, tzinfo=IST)

PUBLIC_BASE = "https://hybrid-test.trycloudflare.com"
AUTH_TOKEN = "vobiz-test-auth-token"
APP_SECRET = "sau-phone-test-secret"

_START_EVENT = {
    "event": "start",
    "start": {
        "streamId": "stream-hybrid-1",
        "callId": "vobiz-uuid-777",
        "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000},
    },
}


class _FakeProvider:
    """In-memory stand-in for VobizProvider (zero network)."""

    def __init__(self, *, fail_place: Exception | None = None) -> None:
        self.placed: list[tuple[str, str]] = []
        self.cancelled: list[str] = []
        self.hung_up: list[str] = []
        self._fail_place = fail_place

    async def place_call(self, call_id: str, to_e164: str) -> str:
        if self._fail_place is not None:
            raise self._fail_place
        self.placed.append((call_id, to_e164))
        return f"vobiz-uuid-{call_id}"

    async def cancel_call(self, call_uuid: str) -> None:
        self.cancelled.append(call_uuid)

    async def hangup_call(self, call_uuid: str) -> None:
        self.hung_up.append(call_uuid)


class _FakeWebsocket:
    def __init__(self) -> None:
        self.closed: list[tuple[int, str]] = []

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed.append((code, reason))


class _PassThroughProcessor(FrameProcessor):
    def __init__(self, label: str) -> None:
        super().__init__(name=label)
        self.seen: list[Frame] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        self.seen.append(frame)
        await self.push_frame(frame, direction)


class _EventFakeTransport:
    """Fake transport supporting event_handler('on_client_disconnected') for pipeline tests."""

    def __init__(self) -> None:
        self._in = _PassThroughProcessor("fake-in")
        self._out = _PassThroughProcessor("fake-out")
        self._handlers: dict[str, list[Any]] = {}

    def input(self) -> FrameProcessor:
        return self._in

    def output(self) -> FrameProcessor:
        return self._out

    def event_handler(self, name: str) -> Any:
        def _register(fn: Any) -> Any:
            self._handlers.setdefault(name, []).append(fn)
            return fn

        return _register

    async def emit(self, name: str, *args: Any) -> None:
        for fn in self._handlers.get(name, []):
            await fn(self, *args)


class _FakeLLMProcessor(FrameProcessor):
    def __init__(self) -> None:
        super().__init__(name="fake-llm")
        self.handlers: dict[str, Any] = {}

    def register_function(
        self,
        name: str,
        handler: Any,
        *,
        cancel_on_interruption: bool | None = None,
    ) -> None:
        del cancel_on_interruption
        self.handlers[name] = handler

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


def _write_allowlist(tmp_path: Path, *, do_not_call: bool = False) -> Path:
    path = tmp_path / "allowlist.csv"
    header = (
        "shop_id,name,area,address,lat,lng,languages,"
        "phone_e164,consent_by,consent_at,consent_note,do_not_call\n"
    )
    row = (
        "vol-01,Volunteer One,Ameerpet,Team desk,17.43,78.44,hi-IN|en-IN,"
        f"+919876543210,Volunteer,2026-11-26T10:00:00+05:30,ok,{str(do_not_call).lower()}\n"
    )
    path.write_text(header + row, encoding="utf-8")
    return path


def _live_shop(*, do_not_call: bool = False, languages: tuple[str, ...] = ("hi-IN",)) -> ShopRecord:
    return ShopRecord(
        shop_id="vol-01",
        name="Volunteer One",
        area="Ameerpet",
        address="Team desk",
        lat=17.43,
        lng=78.44,
        languages=languages,
        phone_e164="+919876543210",
        allowlisted=True,
        consent_by="Volunteer",
        consent_at="2026-11-26T10:00:00+05:30",
        consent_note="Agreed for supervised demo",
        do_not_call=do_not_call,
    )


def _live_settings(tmp_path: Path, **overrides: Any) -> Settings:
    allowlist_file = _write_allowlist(tmp_path)
    base: dict[str, Any] = {
        "_env_file": None,
        "app_mode": "live",
        "live_dial_enabled": True,
        "live_shop_id": "vol-01",
        "app_secret": APP_SECRET,
        "public_base_url": PUBLIC_BASE,
        "vobiz_auth_id": "MA_TEST",
        "vobiz_auth_token": AUTH_TOKEN,
        "vobiz_from_number": "+918064264631",
        "sarvam_api_key": "fake-sarvam-key",
        "sarvam_tts_voice": "simran_en_customer",
        "sarvam_tts_voice_hi": "aparna_hi_customer",
        "sarvam_tts_voice_te": "kavitha_te_conversation",
        "allowlist_path": str(allowlist_file),
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'hybrid.db').as_posix()}",
        "demo_start_delay_s": 0.01,
        "greeting_wait_ms": 15,
        "call_ring_timeout_s": 5,
        "call_max_duration_s": 30,
    }
    base.update(overrides)
    return Settings(**base)


def _v3_headers(path: str, nonce: str = "nonce-live-1") -> dict[str, str]:
    base_url = f"{PUBLIC_BASE}{path}"
    digest = hmac.new(
        AUTH_TOKEN.encode(),
        f"{base_url}.{nonce}".encode(),
        hashlib.sha256,
    ).digest()
    return {
        "X-Vobiz-Signature-V3": base64.b64encode(digest).decode(),
        "X-Vobiz-Signature-V3-Nonce": nonce,
    }


def _sample_request() -> dict[str, Any]:
    return {
        "medicine": {
            "query": "cisplatin 50 mg injection",
            "medicine_id": "cisplatin",
            "display": "Cisplatin",
            "strength": "50 mg",
            "form": "injection",
        },
        "quantity": 2,
        "unit": "vial",
        "area": "Madhapur, Hyderabad",
        "needed_by": {"text": "kal subah 9 baje tak", "at": None},
        "requester_first_name": "Ananya",
        "language": "hi-IN",
    }


def _make_single_call_orchestrator(
    request: dict[str, Any],
) -> tuple[HuntRun, HuntOrchestrator, HuntCallState]:
    playbook = load_playbook(REPO_ROOT / "playbooks")
    clock = RealClock(speed=1.0)
    run = HuntRun(
        id="01JDR8Y6Q4T9V2M7K3N5P8W1ZC",
        view_token_hash="h",
        share_id="share1234567",
        playbook="medicine_hunt",
        mode="live",
        scenario="found",
        request=request,
        requested_quantity=int(request["quantity"]),
        created_at=OPEN_WINDOW_IST,
    )
    shop = playbook.public_shop("demo-sai-medicals")
    shop["is_demo"] = False
    call = HuntCallState(
        id="01JDR8Y6Q4T9V2M7K3N5P8W1ZD",
        seq=1,
        shop=shop,
        worker="live",
        language="hi-IN",
    )
    run.calls.append(call)
    orch = HuntOrchestrator(
        run,
        clock=clock,
        playbook=playbook,
        verifier_provider="sarvam",
        hunt_max_duration_s=120,
        use_transcript_evidence=True,  # as build_hybrid_run: proof is its own transcript
    )
    return run, orch, call


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    clear_live_workers()
    voice_context.clear_call_contexts()
    yield
    clear_live_workers()
    voice_context.clear_call_contexts()


# ---------------------------------------------------------------------------
# 1. LiveCallWorker lifecycle: context, hooks, INV-3 confirmed vs needs_check
# ---------------------------------------------------------------------------
async def test_live_worker_full_confirmed_flow_and_cleanup(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    request = _sample_request()
    run, orch, call = _make_single_call_orchestrator(request)
    provider = _FakeProvider()
    finished_flag = {"called": False}

    worker = LiveCallWorker(
        call_id=call.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=request,
        settings=settings,
        hooks=orch,
        interrupt=call.interrupt,
        dial_counters=DialCounters(),
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
        on_finished=lambda: finished_flag.__setitem__("called", True),
    )

    readback_line = (
        "तो Cisplatin 50 mg, दो वायल, 420 रुपये एक, Ananya के नाम पर, कल सुबह 9 बजे तक। सही है?"
    )

    async def _fake_run_live_call(
        websocket: Any,
        *,
        call_id: str,
        start: dict[str, object],
        settings: Settings,
        context: voice_context.CallContext,
        on_caption: Any = None,
        on_line_wait: Any = None,
        on_record: Any = None,
        stop_event: Any = None,
        remote_hangup_event: Any = None,
        provider: Any = None,
    ) -> CallMetricsReport:
        del websocket, start, settings, stop_event, remote_hangup_event, provider
        # Verify real request fields landed in CallContext
        assert context.medicine_display == "Cisplatin"
        assert context.strength == "50 mg"
        assert context.form == "injection"
        assert context.quantity == 2
        assert context.unit == "vial"
        assert context.first_name == "Ananya"
        assert context.shop_area == "Madhapur"
        assert context.language == "hi-IN"

        await on_caption("agent", "नमस्ते जी। मैं Sau Phone का AI असिस्टेंट हूँ।")
        await on_caption("user", "एक मिनट, देखता हूँ।")
        await on_line_wait(True)
        assert call.line_wait is True
        await on_line_wait(False)
        assert call.line_wait is False
        await on_caption("agent", readback_line)
        await on_caption("user", "हाँ जी, बिल्कुल सही।")
        await on_record(
            {
                "in_stock": "yes",
                "hold_agreed": "yes",
                "quantity_available": 2,
                "unit": "vial",
                "price_inr": 420,
                "price_basis": "per_unit",
                "hold_quantity": 2,
                "hold_until_text": "कल सुबह 9 बजे तक",
                "readback_text": readback_line,
                "readback_confirmed": True,
            }
        )
        return CallMetricsReport(call_id=call_id, end_reason="done")

    run_task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.03)

    # Context and worker must be registered while call is active
    assert get_live_worker(call.id) is worker
    assert voice_context.get_call_context(call.id) is not None
    assert provider.placed == [(call.id, "+919876543210")]

    await worker.on_ring(vobiz_call_uuid=f"vobiz-uuid-{call.id}")
    assert call.status == "ringing"

    await worker.on_answer(vobiz_call_uuid=f"vobiz-uuid-{call.id}")
    assert call.status == "ringing"  # talking begins only on media stream start

    await worker.on_media_start(
        _FakeWebsocket(),
        _START_EVENT["start"],  # type: ignore[arg-type]
        run_live_call_fn=_fake_run_live_call,
    )
    await asyncio.wait_for(run_task, timeout=2.0)

    assert call.status == CALL_CONFIRMED
    assert call.result is not None and call.result["readback_confirmed"] is True
    assert call.verification is not None
    assert call.verification["deterministic"]["readback_affirmed"] is True
    assert call.verification["deterministic"]["numbers_match"] is True
    assert run.status == HUNT_FOUND
    assert [c["speaker"] for c in call.captions] == ["agent", "shop", "agent", "shop"]
    assert all(c["text_en"] is None for c in call.captions)

    # Cleanup guarantees
    assert get_live_worker(call.id) is None
    assert voice_context.get_call_context(call.id) is None
    assert finished_flag["called"] is True


async def test_live_worker_unaffirmed_readback_never_turns_green_inv3(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    request = _sample_request()
    _, orch, call = _make_single_call_orchestrator(request)
    provider = _FakeProvider()
    worker = LiveCallWorker(
        call_id=call.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=request,
        settings=settings,
        hooks=orch,
        interrupt=call.interrupt,
        dial_counters=DialCounters(),
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
    )

    readback_line = (
        "तो Cisplatin 50 mg, दो वायल, 420 रुपये एक, Ananya के नाम पर, कल सुबह 9 बजे तक। सही है?"
    )

    async def _fake_run(**kwargs: Any) -> CallMetricsReport:
        await kwargs["on_caption"]("agent", readback_line)
        await kwargs["on_caption"]("user", "नहीं, चार सौ अस्सी का है।")
        await kwargs["on_record"](
            {
                "in_stock": "yes",
                "hold_agreed": "yes",
                "quantity_available": 2,
                "price_inr": 420,
                "price_basis": "per_unit",
                "hold_quantity": 2,
                "readback_text": readback_line,
                "readback_confirmed": False,
            }
        )
        return CallMetricsReport(call_id=kwargs["call_id"], end_reason="done")

    async def _runner(ws: Any, **kwargs: Any) -> CallMetricsReport:
        del ws
        return await _fake_run(**kwargs)

    run_task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.02)
    await worker.on_ring(vobiz_call_uuid="u-1")
    await worker.on_media_start(_FakeWebsocket(), _START_EVENT["start"], run_live_call_fn=_runner)  # type: ignore[arg-type]
    await asyncio.wait_for(run_task, timeout=2.0)

    assert call.status == CALL_NEEDS_CHECK
    assert call.verification is not None
    assert "readback_not_affirmed" in call.verification["reasons"]
    assert get_live_worker(call.id) is None
    assert voice_context.get_call_context(call.id) is None


# ---------------------------------------------------------------------------
# 2. Ring timeout, unanswered hangup, place_call error, dial_guard refusal
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cause", "expected_reason", "expected_status"),
    [
        ("NO_ANSWER", "no_answer", CALL_NO_ANSWER),
        ("USER_BUSY", "busy", CALL_NO_ANSWER),
        ("CALL_REJECTED", "rejected", CALL_NO_ANSWER),
        ("UNALLOCATED_NUMBER", "error", CALL_FAILED),
    ],
)
async def test_live_worker_unanswered_hangup_causes(
    tmp_path: Path,
    cause: str,
    expected_reason: str,
    expected_status: str,
) -> None:
    settings = _live_settings(tmp_path)
    _, orch, call = _make_single_call_orchestrator(_sample_request())
    provider = _FakeProvider()
    worker = LiveCallWorker(
        call_id=call.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=_sample_request(),
        settings=settings,
        hooks=orch,
        interrupt=call.interrupt,
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
    )

    run_task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.02)
    await worker.on_ring(vobiz_call_uuid="u-ring")
    await worker.on_hangup(vobiz_call_uuid="u-ring", cause=cause)
    await asyncio.wait_for(run_task, timeout=2.0)

    assert call.status == expected_status
    assert call.end_reason == expected_reason
    assert get_live_worker(call.id) is None
    assert voice_context.get_call_context(call.id) is None


async def test_live_worker_ring_timeout_and_errors_cleanup(tmp_path: Path) -> None:
    # A. Ring timeout with no callbacks
    settings = _live_settings(tmp_path, call_ring_timeout_s=5)
    _, orch, call = _make_single_call_orchestrator(_sample_request())
    provider = _FakeProvider()
    worker = LiveCallWorker(
        call_id=call.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=_sample_request(),
        settings=settings,
        hooks=orch,
        interrupt=call.interrupt,
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
        ring_wait_grace_s=-4.95,  # total wait = 0.05 s
    )
    await asyncio.wait_for(worker.run(), timeout=2.0)
    assert call.status == CALL_NO_ANSWER
    assert call.end_reason == "no_answer"
    assert len(provider.cancelled) == 1
    assert get_live_worker(call.id) is None

    # B. place_call failure -> failed
    failed_run, orch2, call2 = _make_single_call_orchestrator(_sample_request())
    failing_provider = _FakeProvider(fail_place=RuntimeError("boom"))
    worker2 = LiveCallWorker(
        call_id=call2.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=_sample_request(),
        settings=settings,
        hooks=orch2,
        interrupt=call2.interrupt,
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=failing_provider,  # type: ignore[arg-type]
    )
    await asyncio.wait_for(worker2.run(), timeout=2.0)
    assert call2.status == CALL_FAILED
    assert call2.end_reason == "error"
    assert failed_run.status == "failed"
    assert failed_run.summary and failed_run.summary["spoken"]["text"]
    assert get_live_worker(call2.id) is None

    # C. dial_guard refusal (do_not_call) -> never dials
    _, orch3, call3 = _make_single_call_orchestrator(_sample_request())
    provider3 = _FakeProvider()
    worker3 = LiveCallWorker(
        call_id=call3.id,
        shop=_live_shop(do_not_call=True),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=_sample_request(),
        settings=settings,
        hooks=orch3,
        interrupt=call3.interrupt,
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider3,  # type: ignore[arg-type]
    )
    await asyncio.wait_for(worker3.run(), timeout=2.0)
    assert provider3.placed == []
    assert call3.status == CALL_FAILED


# ---------------------------------------------------------------------------
# 3. Early stop & Stop all calls (ringing + talking via real Pipecat pipeline)
# ---------------------------------------------------------------------------
async def test_live_worker_early_stop_while_ringing_cancels_vobiz_call(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    _, orch, call = _make_single_call_orchestrator(_sample_request())
    provider = _FakeProvider()
    worker = LiveCallWorker(
        call_id=call.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=_sample_request(),
        settings=settings,
        hooks=orch,
        interrupt=call.interrupt,
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
    )

    run_task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.02)
    await worker.on_ring(vobiz_call_uuid=f"vobiz-uuid-{call.id}")
    await orch.cancel()
    await asyncio.wait_for(run_task, timeout=2.0)

    assert provider.cancelled == [f"vobiz-uuid-{call.id}"]
    assert call.status == CALL_STOPPED
    assert get_live_worker(call.id) is None
    assert voice_context.get_call_context(call.id) is None


async def test_pipeline_early_stop_speaks_courtesy_line_and_ends_promptly(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path, greeting_wait_ms=10)
    ctx = voice_context.build_test_context(settings, language="hi-IN")
    expected_stop = early_stop_for(ctx)
    stop_event = asyncio.Event()
    tts_frames: list[TTSSpeakFrame] = []
    got_greeting = asyncio.Event()

    class _CaptureTTS(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSSpeakFrame):
                tts_frames.append(frame)
                if frame.text == built.greeting_text:
                    got_greeting.set()
            await self.push_frame(frame, direction)

    built = build_call_pipeline(
        transport=_EventFakeTransport(),
        settings=settings,
        ctx=ctx,
        call_id="01EARLYSTOP",
        stop_event=stop_event,
        early_stop_grace_s=1.0,
        max_duration_s=10.0,
        stt_override=_PassThroughProcessor("fake-stt"),
        llm_override=_FakeLLMProcessor(),
        tts_override=_CaptureTTS(),
    )

    async def _trigger_stop() -> None:
        await asyncio.wait_for(got_greeting.wait(), timeout=2.0)
        stop_event.set()

    trigger = asyncio.create_task(_trigger_stop())
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    try:
        await asyncio.wait_for(runner.run(), timeout=3.0)
    finally:
        trigger.cancel()

    assert built.state.end_reason == "early_stop"
    assert built.state.ending is True
    assert [f.text for f in tts_frames] == [built.greeting_text, expected_stop]
    assert tts_frames[-1].interruptible is False


# ---------------------------------------------------------------------------
# 4. Remote hang-up: client-disconnected and /vobiz/hangup end pipeline at once
# ---------------------------------------------------------------------------
async def test_pipeline_ends_immediately_on_client_disconnected(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path, greeting_wait_ms=10)
    ctx = voice_context.build_test_context(settings, language="hi-IN")
    transport = _EventFakeTransport()
    got_greeting = asyncio.Event()

    class _CaptureTTS(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSSpeakFrame):
                got_greeting.set()
            await self.push_frame(frame, direction)

    built = build_call_pipeline(
        transport=transport,
        settings=settings,
        ctx=ctx,
        call_id="01REMOTEHANGUP",
        max_duration_s=30.0,
        stt_override=_PassThroughProcessor("fake-stt"),
        llm_override=_FakeLLMProcessor(),
        tts_override=_CaptureTTS(),
    )

    async def _disconnect_soon() -> None:
        await asyncio.wait_for(got_greeting.wait(), timeout=2.0)
        await transport.emit("on_client_disconnected", None)

    trigger = asyncio.create_task(_disconnect_soon())
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    try:
        # Must terminate well under the 8 s idle timeout and 30 s watchdog.
        await asyncio.wait_for(runner.run(), timeout=2.0)
    finally:
        trigger.cancel()

    assert built.state.end_reason == "hung_up"
    assert built.state.ending is True


async def test_pipeline_ends_immediately_on_remote_hangup_event(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path, greeting_wait_ms=10)
    ctx = voice_context.build_test_context(settings, language="en-IN")
    hangup_event = asyncio.Event()
    got_greeting = asyncio.Event()

    class _CaptureTTS(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSSpeakFrame):
                got_greeting.set()
            await self.push_frame(frame, direction)

    built = build_call_pipeline(
        transport=_EventFakeTransport(),
        settings=settings,
        ctx=ctx,
        call_id="01VOBIZHANGUP",
        remote_hangup_event=hangup_event,
        max_duration_s=30.0,
        stt_override=_PassThroughProcessor("fake-stt"),
        llm_override=_FakeLLMProcessor(),
        tts_override=_CaptureTTS(),
    )

    async def _signal_hangup() -> None:
        await asyncio.wait_for(got_greeting.wait(), timeout=2.0)
        hangup_event.set()

    trigger = asyncio.create_task(_signal_hangup())
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    try:
        await asyncio.wait_for(runner.run(), timeout=2.0)
    finally:
        trigger.cancel()

    assert built.state.end_reason == "hung_up"
    assert built.state.ending is True


# ---------------------------------------------------------------------------
# 5. Webhook callback routing (/vobiz/ring, /answer, /hangup, WS /media)
# ---------------------------------------------------------------------------
def test_vobiz_callbacks_route_to_registered_live_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _live_settings(tmp_path)
    app = create_app(settings)
    client = TestClient(app)

    call_id = "01ROUTETEST"
    sig = sign_call_id(APP_SECRET, call_id)
    events_seen: list[tuple[str, Any]] = []

    class _SpyWorker:
        def __init__(self) -> None:
            self.context = voice_context.build_test_context(settings, language="hi-IN")

        async def on_ring(self, *, vobiz_call_uuid: str = "", call_status: str = "") -> None:
            events_seen.append(("ring", (vobiz_call_uuid, call_status)))

        async def on_answer(self, *, vobiz_call_uuid: str = "") -> None:
            events_seen.append(("answer", vobiz_call_uuid))

        async def on_hangup(
            self,
            *,
            vobiz_call_uuid: str = "",
            cause: str = "",
            call_status: str = "",
            duration: str = "",
        ) -> None:
            events_seen.append(("hangup", (vobiz_call_uuid, cause, call_status, duration)))

        async def on_media_start(
            self,
            websocket: Any,
            start: dict[str, object],
            *,
            run_live_call_fn: Any = None,
        ) -> None:
            events_seen.append(("media", (start.get("stream_id"), run_live_call_fn is not None)))
            await websocket.close(code=1000)

    spy = _SpyWorker()
    live_workers.register_live_worker(call_id, spy)  # type: ignore[arg-type]

    monkeypatch.setattr(voice_pipeline, "run_live_call", lambda *a, **kw: None)

    ring_resp = client.post(
        f"/vobiz/ring?call_id={call_id}",
        data={"CallUUID": "v-uuid-1", "Event": "Ring", "CallStatus": "ringing"},
        headers=_v3_headers("/vobiz/ring"),
    )
    assert ring_resp.status_code == 200

    ans_resp = client.post(
        f"/vobiz/answer?call_id={call_id}&sig={sig}",
        data={"CallUUID": "v-uuid-1", "Event": "StartApp"},
        headers=_v3_headers("/vobiz/answer"),
    )
    assert ans_resp.status_code == 200
    assert 'keepCallAlive="true"' in ans_resp.text

    with (
        client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
        pytest.raises(WebSocketDisconnect) as exc_info,
    ):
        ws.send_text(json.dumps(_START_EVENT))
        ws.receive_text()
    assert exc_info.value.code == 1000

    hangup_resp = client.post(
        f"/vobiz/hangup?call_id={call_id}",
        data={
            "CallUUID": "v-uuid-1",
            "Event": "Hangup",
            "HangupCause": "NORMAL_CLEARING",
            "CallStatus": "completed",
            "Duration": "42",
        },
        headers=_v3_headers("/vobiz/hangup"),
    )
    assert hangup_resp.status_code == 200

    assert events_seen == [
        ("ring", ("v-uuid-1", "ringing")),
        ("answer", "v-uuid-1"),
        ("media", ("stream-hybrid-1", True)),
        ("hangup", ("v-uuid-1", "NORMAL_CLEARING", "completed", "42")),
    ]

    # Once unregistered, a late stale media WS must close with 1000 (not fall back to test context)
    live_workers.unregister_live_worker(call_id)
    with (
        client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
        pytest.raises(WebSocketDisconnect) as stale_exc,
    ):
        ws.send_text(json.dumps(_START_EVENT))
        ws.receive_text()
    assert stale_exc.value.code == 1000


# ---------------------------------------------------------------------------
# 6. Hybrid scenario selection, INV-1 guards, and schema validation via API
# ---------------------------------------------------------------------------
async def test_hybrid_hunt_replaces_sai_medicals_and_validates_schema(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    app = create_app(settings)
    provider = _FakeProvider()
    playbook = app.state.playbook
    app.state.hunts = HuntManager(
        settings,
        playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: OPEN_WINDOW_IST,
    )

    schema = json.loads((REPO_ROOT / "packages" / "contracts" / "events.schema.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        cfg = (await http.get("/api/config")).json()
        assert cfg["mode"] == "live"
        assert cfg["hybrid_live"] is True

        created_resp = await http.post(
            "/api/hunts",
            json={
                "playbook": "medicine_hunt",
                "mode": "live",
                "scenario": "found",
                "request": _sample_request(),
                "include_simulated": True,
            },
        )
        assert created_resp.status_code == 201, created_resp.text
        created = created_resp.json()

        # Wait briefly for launch + dial
        await asyncio.sleep(0.08)
        snap_resp = await http.get(
            f"/api/hunts/{created['hunt_id']}",
            params={"token": created["view_token"]},
        )
        assert snap_resp.status_code == 200
        snap = snap_resp.json()

        assert snap["hunt"]["mode"] == "live"
        assert snap["hunt"]["request"]["requester_first_name"] == "Ananya"
        assert len(snap["calls"]) == 8

        live_tiles = [c for c in snap["calls"] if c["worker"] == "live"]
        demo_tiles = [c for c in snap["calls"] if c["worker"] == "demo"]
        assert len(live_tiles) == 1
        assert len(demo_tiles) == 7

        live_call = live_tiles[0]
        assert live_call["shop"]["name"] == "Sai Medicals"
        assert live_call["shop"]["area"] == "Ameerpet"
        assert live_call["shop"]["is_demo"] is False
        assert all(
            "phone" not in c["shop"] and "phone_e164" not in c["shop"] for c in snap["calls"]
        )

        # Drive the live worker to confirmed -> triggers early stop on the other 7 demo tiles
        live_worker = get_live_worker(live_call["id"])
        assert live_worker is not None
        assert provider.placed == [(live_call["id"], "+919876543210")]

        readback_line = (
            "तो Cisplatin 50 mg, दो वायल, 420 रुपये एक, Ananya के नाम पर, कल सुबह 9 बजे तक। सही है?"
        )

        async def _confirming_call(ws: Any, **kwargs: Any) -> CallMetricsReport:
            del ws
            await kwargs["on_caption"]("agent", readback_line)
            await kwargs["on_caption"]("user", "हाँ जी, सही है।")
            await kwargs["on_record"](
                {
                    "in_stock": "yes",
                    "hold_agreed": "yes",
                    "quantity_available": 2,
                    "unit": "vial",
                    "price_inr": 420,
                    "price_basis": "per_unit",
                    "hold_quantity": 2,
                    "hold_until_text": "कल सुबह 9 बजे तक",
                    "readback_text": readback_line,
                    "readback_confirmed": True,
                }
            )
            return CallMetricsReport(call_id=kwargs["call_id"], end_reason="done")

        await live_worker.on_ring(vobiz_call_uuid="v-1")
        await live_worker.on_media_start(
            _FakeWebsocket(),
            _START_EVENT["start"],  # type: ignore[arg-type]
            run_live_call_fn=_confirming_call,
        )

        # Wait for the hunt to finish and validate every emitted event against events.schema.json
        run = app.state.hunts.get(created["hunt_id"], created["view_token"])
        for _ in range(80):
            if run.finished:
                break
            await asyncio.sleep(0.05)

        assert run.finished is True
        assert run.status == HUNT_FOUND
        assert run.winner_call_id == live_call["id"]
        assert run.call_by_id(live_call["id"]).status == CALL_CONFIRMED

        validator.validate(run.snapshot_event(OPEN_WINDOW_IST))
        for event in run.events:
            validator.validate(event)

    await app.state.hunts.shutdown()


@pytest.mark.parametrize(
    ("overrides", "now_dt", "expected_status", "expected_code"),
    [
        ({"app_mode": "demo"}, OPEN_WINDOW_IST, 503, "live_unavailable"),
        ({"live_dial_enabled": False}, OPEN_WINDOW_IST, 503, "live_unavailable"),
        ({"live_shop_id": ""}, OPEN_WINDOW_IST, 503, "live_unavailable"),
        ({"live_shop_id": "unknown-shop"}, OPEN_WINDOW_IST, 503, "live_unavailable"),
        ({}, CLOSED_WINDOW_IST, 423, "outside_call_window"),
    ],
)
async def test_hybrid_live_guards_refuse_when_any_condition_fails(
    tmp_path: Path,
    overrides: dict[str, Any],
    now_dt: datetime,
    expected_status: int,
    expected_code: str,
) -> None:
    settings = _live_settings(tmp_path, **overrides)
    app = create_app(settings)
    provider = _FakeProvider()
    app.state.hunts = HuntManager(
        settings,
        app.state.playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: now_dt,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        cfg = (await http.get("/api/config")).json()
        assert cfg["hybrid_live"] is False

        resp = await http.post("/api/hunts", json={"mode": "live", "scenario": "found"})
        assert resp.status_code == expected_status
        assert resp.json()["code"] == expected_code
        assert provider.placed == []

        # Demo mode must still work identically
        demo_resp = await http.post(
            "/api/hunts",
            json={"mode": "demo", "scenario": "found", "speed": 8.0},
        )
        assert demo_resp.status_code == 201

    await app.state.hunts.shutdown()


async def test_hybrid_live_access_code_and_restricted_medicine_guards(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path, live_access_code="secret-stage-code")
    app = create_app(settings)
    provider = _FakeProvider()
    app.state.hunts = HuntManager(
        settings,
        app.state.playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: OPEN_WINDOW_IST,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        # Missing X-Live-Code -> 403
        bad = await http.post("/api/hunts", json={"mode": "live", "scenario": "found"})
        assert bad.status_code == 403
        assert bad.json()["code"] == "live_code_invalid"

        # Wrong X-Live-Code -> 403
        wrong = await http.post(
            "/api/hunts",
            headers={"X-Live-Code": "wrong-code"},
            json={"mode": "live", "scenario": "found"},
        )
        assert wrong.status_code == 403
        assert wrong.json()["code"] == "live_code_invalid"

        # Restricted medicine -> 422 (INV-7)
        restricted = await http.post(
            "/api/hunts",
            headers={"X-Live-Code": "secret-stage-code"},
            json={
                "mode": "live",
                "scenario": "found",
                "request": {
                    "medicine": {"medicine_id": "morphine", "display": "Morphine"},
                    "quantity": 1,
                },
            },
        )
        assert restricted.status_code == 422
        assert restricted.json()["code"] == "restricted_medicine"
        assert provider.placed == []

        # Matching X-Live-Code -> 201
        ok = await http.post(
            "/api/hunts",
            headers={"X-Live-Code": "secret-stage-code"},
            json={"mode": "live", "scenario": "found", "request": _sample_request()},
        )
        assert ok.status_code == 201, ok.text

    await app.state.hunts.shutdown()


async def test_hybrid_simulated_shops_cannot_confirm_or_early_stop_live_call(
    tmp_path: Path,
) -> None:
    """In hybrid mode, no simulated shop may confirm or early-stop the real call."""
    settings = _live_settings(tmp_path, call_ring_timeout_s=60, call_max_duration_s=90)
    playbook = load_playbook(REPO_ROOT / "playbooks")
    # Even with quantity=1, Gupta Medical must NOT confirm or early-stop the live call.
    req = _sample_request()
    req["quantity"] = 1

    # Case 1: all 7 simulated calls finish while the live call is still active, then live says no.
    clock = VirtualClock(start_wall=OPEN_WINDOW_IST)
    provider = _FakeProvider()
    run, orch, workers = build_hybrid_run(
        playbook,
        live_shop=_live_shop(),
        settings=settings,
        request=req,
        clock=clock,
        dial_counters=DialCounters(),
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
    )

    live_call = next(c for c in run.calls if c.worker == "live")
    demo_calls = [c for c in run.calls if c.worker == "demo"]
    gupta_call = next(c for c in demo_calls if c.shop["id"] == "demo-gupta-medical")

    await orch.start(workers)
    await asyncio.sleep(0.03)
    live_worker = get_live_worker(live_call.id)
    assert live_worker is not None

    # Move live call into talking and keep it open past every simulated call's end (> 40 s).
    release_live = asyncio.Event()

    async def _slow_no_stock(ws: Any, **kwargs: Any) -> CallMetricsReport:
        del ws
        await release_live.wait()
        await kwargs["on_caption"]("user", "नहीं है।")
        await kwargs["on_record"](
            {"in_stock": "no", "hold_agreed": "unknown", "readback_confirmed": False}
        )
        return CallMetricsReport(call_id=kwargs["call_id"], end_reason="no_stock")

    await live_worker.on_ring(vobiz_call_uuid="v-live")
    media_task = asyncio.create_task(
        live_worker.on_media_start(
            _FakeWebsocket(),
            _START_EVENT["start"],  # type: ignore[arg-type]
            run_live_call_fn=_slow_no_stock,
        )
    )
    await asyncio.sleep(0.02)

    # Advance the VirtualClock through every simulated call (past Gupta's old 33.5 s confirm time).
    await clock.run_until_idle(limit_ms=60_000.0)
    await asyncio.sleep(0.02)

    # Every simulated shop finished without confirming, Gupta ended no_answer, live was NOT stopped.
    assert all(c.terminal for c in demo_calls)
    assert gupta_call.status == CALL_NO_ANSWER
    assert gupta_call.end_reason == "no_answer"
    assert not any(c.status in (CALL_CONFIRMED, "available") for c in demo_calls)
    assert run.held_quantity == 0
    assert run.status == "dialing"
    assert live_call.status == "talking"
    assert live_call.interrupt.is_set() is False

    # Now let the live call finish with no stock -> hunt must be exhausted (not found).
    release_live.set()
    await asyncio.wait_for(media_task, timeout=2.0)
    await clock.run_until_idle(limit_ms=65_000.0)
    await asyncio.sleep(0.02)
    assert run.status == HUNT_EXHAUSTED
    assert run.held_quantity == 0
    assert run.winner_call_id is None

    for task in run.tasks:
        task.cancel()
    await asyncio.gather(*run.tasks, return_exceptions=True)

    # Case 2: only the live call affirming read-back turns the hybrid hunt into found.
    clear_live_workers()
    voice_context.clear_call_contexts()
    clock2 = VirtualClock(start_wall=OPEN_WINDOW_IST)
    run2, orch2, workers2 = build_hybrid_run(
        playbook,
        live_shop=_live_shop(),
        settings=settings,
        request=req,
        clock=clock2,
        dial_counters=DialCounters(),
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=_FakeProvider(),  # type: ignore[arg-type]
    )
    live_call2 = next(c for c in run2.calls if c.worker == "live")
    await orch2.start(workers2)
    await asyncio.sleep(0.03)
    live_worker2 = get_live_worker(live_call2.id)
    assert live_worker2 is not None

    readback_line = (
        "तो Cisplatin 50 mg, एक वायल, 420 रुपये एक, Ananya के नाम पर, कल सुबह 9 बजे तक। सही है?"
    )
    release_live2 = asyncio.Event()

    async def _slow_confirm(ws: Any, **kwargs: Any) -> CallMetricsReport:
        del ws
        await release_live2.wait()
        await kwargs["on_caption"]("agent", readback_line)
        await kwargs["on_caption"]("user", "हाँ जी, सही है।")
        await kwargs["on_record"](
            {
                "in_stock": "yes",
                "hold_agreed": "yes",
                "quantity_available": 1,
                "unit": "vial",
                "price_inr": 420,
                "price_basis": "per_unit",
                "hold_quantity": 1,
                "hold_until_text": "कल सुबह 9 बजे तक",
                "readback_text": readback_line,
                "readback_confirmed": True,
            }
        )
        return CallMetricsReport(call_id=kwargs["call_id"], end_reason="done")

    await live_worker2.on_ring(vobiz_call_uuid="v-live-2")
    media_task2 = asyncio.create_task(
        live_worker2.on_media_start(
            _FakeWebsocket(),
            _START_EVENT["start"],  # type: ignore[arg-type]
            run_live_call_fn=_slow_confirm,
        )
    )
    await clock2.run_until_idle(limit_ms=60_000.0)
    assert run2.status == "dialing" and live_call2.interrupt.is_set() is False

    release_live2.set()
    await asyncio.wait_for(media_task2, timeout=2.0)
    await clock2.run_until_idle(limit_ms=65_000.0)
    await asyncio.sleep(0.02)

    assert run2.status == HUNT_FOUND
    assert run2.winner_call_id == live_call2.id
    assert live_call2.status == CALL_CONFIRMED

    for task in run2.tasks:
        task.cancel()
    await asyncio.gather(*run2.tasks, return_exceptions=True)


# ---------------------------------------------------------------------------
# 7. Read-back prompt, tool schema, CaptionTap turn grouping, & static UI copy
# ---------------------------------------------------------------------------
def test_readback_prompt_and_tools_schema_enforce_wait_and_truthful_flag(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    ctx = voice_context.build_test_context(settings, language="hi-IN")
    rendered = voice_context.render_call_prompt(ctx)

    assert "—" not in rendered
    assert "wait for the shop's reply" in rendered.lower()
    assert "readback_confirmed" in rendered
    assert "sahi hai" in rendered.lower()
    assert "theek hai" in rendered.lower()

    tools_schema = build_tools_schema("medicine_hunt")
    rec_tool = next(t for t in tools_schema.standard_tools if t.name == "record_answer")
    assert "same turn" in rec_tool.description.lower()
    rb_desc = str(rec_tool.properties["readback_confirmed"]["description"]).lower()
    assert "haan" in rb_desc and "sahi hai" in rb_desc and "theek hai" in rb_desc
    assert "correct" in rb_desc


async def test_record_answer_string_booleans_and_callbacks() -> None:
    normalized_false = normalize_raw_record_answer(
        {"in_stock": "yes", "hold_agreed": "yes", "readback_confirmed": "false"}
    )
    assert normalized_false["readback_confirmed"] is False
    assert normalized_false["in_stock"] == "yes"
    assert normalized_false["hold_agreed"] == "yes"

    normalized_true = normalize_raw_record_answer(
        {"in_stock": "yes", "hold_agreed": "yes", "readback_confirmed": "true"}
    )
    assert normalized_true["readback_confirmed"] is True

    # Verify register_call_tools invokes on_record and on_line_wait
    state = VoiceCallState(call_id="01CB", language="hi-IN")
    llm = _FakeLLMProcessor()
    recorded: list[dict[str, Any]] = []
    waits: list[bool] = []

    async def _noop() -> None:
        return None

    async def _noop_reason(_r: str) -> None:
        return None

    register_call_tools(
        llm,
        state=state,
        ctx=voice_context.build_test_context(),
        speak_goodbye=_noop,
        end_worker=_noop_reason,
        on_record=lambda rec: recorded.append(rec),
        on_line_wait=lambda v: waits.append(v),
    )

    async def _cb(_res: Any, *, properties: Any = None) -> None:
        del properties

    def _p(name: str, args: dict[str, Any]) -> FunctionCallParams:
        return FunctionCallParams(
            function_name=name,
            tool_call_id=f"tc-{name}",
            arguments=args,
            llm=llm,  # type: ignore[arg-type]
            pipeline_worker=None,  # type: ignore[arg-type]
            context=None,  # type: ignore[arg-type]
            result_callback=_cb,
        )

    await llm.handlers["wait_on_line"](_p("wait_on_line", {}))
    await llm.handlers["record_answer"](
        _p(
            "record_answer",
            {
                "in_stock": "yes",
                "hold_agreed": "yes",
                "hold_quantity": 2,
                "price_inr": 420,
                "readback_text": "Cisplatin 50 mg, दो वायल, 420 रुपये एक। सही है?",
                "readback_confirmed": True,
            },
        )
    )
    assert waits == [True]
    assert len(recorded) == 1
    assert recorded[0]["in_stock"] == "yes"
    assert recorded[0]["readback_confirmed"] is True
    assert state.raw_record == recorded[0]


async def test_caption_tap_groups_multi_sentence_llm_readback_for_inv3_match() -> None:
    emitted: list[tuple[str, str]] = []
    agent_tap = CaptionTap("agent", on_caption=lambda s, t: emitted.append((s, t)))
    worker = PipelineWorker(
        Pipeline([agent_tap]),
        params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000),
    )

    part1 = "तो Cisplatin 50 mg, दो वायल, 420 रुपये एक, रवि के नाम पर, कल सुबह 9 बजे तक।"
    part2 = "सही है?"

    async def _push(_worker: Any, _frame: Any) -> None:
        await worker.queue_frames(
            [
                LLMFullResponseStartFrame(),
                TTSTextFrame(text=part1, text_type="sentence"),
                TTSTextFrame(text=part2, text_type="sentence"),
                LLMFullResponseEndFrame(),
                EndWorkerFrame(reason="done"),
            ]
        )

    worker.event_handler("on_pipeline_started")(_push)
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(worker)
    await asyncio.wait_for(runner.run(), timeout=3.0)

    expected_combined = f"{part1} {part2}"
    assert emitted == [("agent", expected_combined)]

    # Verify INV-3 deterministic rules confirm when shop replies yes to the grouped caption
    captions = [
        {"speaker": "agent", "text": expected_combined},
        {"speaker": "shop", "text": "हाँ जी, सही है।"},
    ]
    record = {
        "in_stock": "yes",
        "hold_agreed": "yes",
        "hold_quantity": 2,
        "price_inr": 420,
        "readback_text": expected_combined,
        "readback_confirmed": True,
    }
    decision = decide(
        record, captions, transcript_evidence(record, captions), verifier_provider="sarvam"
    )
    assert decision["decision"] == CALL_CONFIRMED
    assert decision["deterministic"]["readback_affirmed"] is True
    assert decision["deterministic"]["numbers_match"] is True


def test_reason_mappers_cover_contract_values() -> None:
    assert map_pipeline_end_reason("done") == "completed"
    assert map_pipeline_end_reason("refused") == "rejected"
    assert map_pipeline_end_reason("unclear") == "silent"
    assert map_pipeline_end_reason("hung_up") == "hung_up"
    assert map_pipeline_end_reason("early_stop") == "early_stop"
    assert map_unanswered_hangup_cause("USER_BUSY") == ("busy", CALL_NO_ANSWER)
    assert map_unanswered_hangup_cause("NO_ANSWER") == ("no_answer", CALL_NO_ANSWER)


def test_static_ui_includes_real_call_and_hybrid_honesty_copy() -> None:
    app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    styles_css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "REAL CALL" in app_js
    assert (
        "7 shops are simulated and 1 is a real call to a volunteer who agreed to test calls"
        in app_js
    )
    assert 'params.get("code")' in app_js
    assert 'headers["X-Live-Code"]' in app_js
    assert ".real {" in styles_css
    assert ".honesty.honesty-live" in styles_css
    assert "—" not in app_js
    assert "LIVE_ACCESS_CODE" in readme and "tunnel" in readme

    # INV-5: ?code= query param and X-Live-Code header values must be redacted in logs
    from app.services.logging import redact_text

    assert "my-super-secret-code" not in redact_text("GET /?code=my-super-secret-code HTTP/1.1")
    assert "my-super-secret-code" not in redact_text("X-Live-Code: my-super-secret-code")


async def test_live_worker_remote_hangup_while_talking_reports_hung_up(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    _, orch, call = _make_single_call_orchestrator(_sample_request())
    provider = _FakeProvider()
    worker = LiveCallWorker(
        call_id=call.id,
        shop=_live_shop(),
        display_shop_name="Sai Medicals",
        display_shop_area="Ameerpet",
        language="hi-IN",
        request=_sample_request(),
        settings=settings,
        hooks=orch,
        interrupt=call.interrupt,
        now_fn=lambda: OPEN_WINDOW_IST,
        provider=provider,  # type: ignore[arg-type]
    )

    async def _hung_up_runner(ws: Any, **kwargs: Any) -> CallMetricsReport:
        del ws
        await kwargs["remote_hangup_event"].wait()
        return CallMetricsReport(call_id=kwargs["call_id"], end_reason="hung_up")

    run_task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.02)
    await worker.on_ring(vobiz_call_uuid="u-h")
    media_task = asyncio.create_task(
        worker.on_media_start(
            _FakeWebsocket(),
            _START_EVENT["start"],  # type: ignore[arg-type]
            run_live_call_fn=_hung_up_runner,
        )
    )
    await asyncio.sleep(0.02)
    await worker.on_hangup(vobiz_call_uuid="u-h", cause="NORMAL_CLEARING")
    await asyncio.wait_for(asyncio.gather(run_task, media_task), timeout=2.0)

    assert call.status == CALL_NEEDS_CHECK
    assert call.end_reason == "hung_up"
    assert get_live_worker(call.id) is None
    assert voice_context.get_call_context(call.id) is None


async def test_hybrid_live_per_shop_daily_cap_returns_429(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path, max_calls_per_shop_per_day=1)
    app = create_app(settings)
    provider = _FakeProvider()
    app.state.hunts = HuntManager(
        settings,
        app.state.playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: OPEN_WINDOW_IST,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        # A live hunt always carries the user's own request (never the demo scenario's).
        body = {"mode": "live", "scenario": "found", "request": _sample_request()}
        first = await http.post("/api/hunts", json=body)
        assert first.status_code == 201
        second = await http.post("/api/hunts", json=body)
        assert second.status_code == 429
        assert second.json()["code"] == "rate_limited"

    await app.state.hunts.shutdown()


async def test_hybrid_app_demo_fallback_creates_demo_hunt_without_dialing(tmp_path: Path) -> None:
    """P0-1: on a hybrid-configured app, ?demo=found posts mode='demo' and never dials."""
    settings = _live_settings(tmp_path, live_access_code="stage-secret")
    app = create_app(settings)
    provider = _FakeProvider()
    app.state.hunts = HuntManager(
        settings,
        app.state.playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: OPEN_WINDOW_IST,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        cfg = (await http.get("/api/config")).json()
        assert cfg["hybrid_live"] is True
        assert cfg["live_mode"] == "hybrid"

        # Demo shortcut sends mode='demo' with no X-Live-Code header.
        created = await http.post(
            "/api/hunts",
            json={
                "playbook": "medicine_hunt",
                "mode": "demo",
                "scenario": "found",
                "request": _sample_request(),
                "speed": 4,
            },
        )
        assert created.status_code == 201
        payload = created.json()
        snapshot = (
            await http.get(
                f"/api/hunts/{payload['hunt_id']}",
                params={"token": payload["view_token"]},
            )
        ).json()
        assert snapshot["hunt"]["mode"] == "demo"
        assert all(call["worker"] == "demo" for call in snapshot["calls"])
        assert provider.placed == []

    await app.state.hunts.shutdown()
