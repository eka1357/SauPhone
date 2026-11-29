"""Offline unit tests for M1.2 Pipecat + Sarvam voice pipeline, tools, lines, and privacy."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from loguru import logger
from pipecat.frames.frames import (
    EndWorkerFrame,
    Frame,
    InterimTranscriptionFrame,
    TextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_response_universal import (
    LLMAssistantAggregator,
    LLMUserAggregator,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import FunctionCallParams
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.workers.runner import WorkerRunner

from app.services.logging import _privacy_log_filter
from app.settings import REPO_ROOT, Settings
from app.voice.caption_tap import CaptionTap
from app.voice.context import (
    build_test_context,
    render_call_prompt,
    render_template_strict,
)
from app.voice.lines import goodbye_for, greeting_for, idle_check_for
from app.voice.pipeline import build_call_pipeline
from app.voice.tools import (
    CallState,
    map_yes_no_unknown,
    register_call_tools,
)


class _PassThroughProcessor(FrameProcessor):
    def __init__(self, label: str) -> None:
        super().__init__(name=label)
        self.seen: list[Frame] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        self.seen.append(frame)
        await self.push_frame(frame, direction)


class _FakeTransport:
    def __init__(self) -> None:
        self._in = _PassThroughProcessor("fake-transport-in")
        self._out = _PassThroughProcessor("fake-transport-out")

    def input(self) -> FrameProcessor:
        return self._in

    def output(self) -> FrameProcessor:
        return self._out


def _fake_live_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_mode": "live",
        "live_dial_enabled": False,
        "sarvam_api_key": "fake-sarvam-api-key",
        "sarvam_tts_voice": "simran_en_customer",
        "sarvam_tts_voice_hi": "aparna_hi_customer",
        "sarvam_tts_voice_te": "kavitha_te_conversation",
        "greeting_wait_ms": 1500,
        "stt_silence_duration_ms": 500,
        "call_max_duration_s": 90,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


class _FakeLLMProcessor(FrameProcessor):
    """Offline FrameProcessor stub that records registered tools and any LLMContextFrame."""

    def __init__(self) -> None:
        super().__init__(name="fake-llm")
        self.handlers: dict[str, tuple[Any, bool | None]] = {}
        self.seen: list[Frame] = []

    def register_function(
        self,
        name: str,
        handler: Any,
        *,
        cancel_on_interruption: bool | None = None,
    ) -> None:
        self.handlers[name] = (handler, cancel_on_interruption)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        self.seen.append(frame)
        await self.push_frame(frame, direction)


# ---------------------------------------------------------------------------
# 1. INV-2: First TTS frame is the uninterruptible fixed greeting containing "AI"
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("language", ["hi-IN", "te-IN", "en-IN"])
async def test_inv2_first_tts_frame_is_uninterruptible_greeting_all_languages(
    language: str,
) -> None:
    settings = _fake_live_settings(greeting_wait_ms=20)
    ctx = build_test_context(settings, language=language)
    expected_greeting = greeting_for(ctx)
    assert "AI" in expected_greeting

    tts_inbox: list[Frame] = []
    got_greeting = asyncio.Event()

    class _FakeTTSCapture(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, (TTSSpeakFrame, TextFrame)):
                tts_inbox.append(frame)
                if isinstance(frame, TTSSpeakFrame):
                    got_greeting.set()
            await self.push_frame(frame, direction)

    fake_stt = _PassThroughProcessor("fake-stt")
    fake_llm = _FakeLLMProcessor()
    fake_tts = _FakeTTSCapture()

    built = build_call_pipeline(
        transport=_FakeTransport(),
        settings=settings,
        ctx=ctx,
        call_id=f"01INV2-{language}",
        max_duration_s=5.0,
        stt_override=fake_stt,
        llm_override=fake_llm,
        tts_override=fake_tts,
    )

    async def _stop_after_greeting() -> None:
        await asyncio.wait_for(got_greeting.wait(), timeout=2.0)
        await built.worker.queue_frame(EndWorkerFrame(reason="done"))

    stopper = asyncio.create_task(_stop_after_greeting())
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    try:
        await asyncio.wait_for(runner.run(), timeout=3.0)
    finally:
        stopper.cancel()

    assert got_greeting.is_set()
    assert len(tts_inbox) >= 1
    first = tts_inbox[0]
    assert isinstance(first, TTSSpeakFrame)
    assert first.text == expected_greeting
    assert first.interruptible is False
    assert first.append_to_context is True
    assert "AI" in first.text


# ---------------------------------------------------------------------------
# 2. Pipeline build with fake keys: order, settings, no VAD, 4 tools, policy
# ---------------------------------------------------------------------------
def test_pipeline_build_matches_architecture_and_verified_facts() -> None:
    settings = _fake_live_settings()
    ctx = build_test_context(settings, language="hi-IN")
    transport = _FakeTransport()

    built = build_call_pipeline(
        transport=transport,
        settings=settings,
        ctx=ctx,
        call_id="01TESTBUILD",
    )

    # Exact 9-processor order
    assert len(built.processors) == 9
    assert built.processors[0] is transport.input()
    assert isinstance(built.processors[1], SarvamRealtimeSTTService)
    assert isinstance(built.processors[2], CaptionTap)
    assert built.processors[2].speaker == "user"
    assert isinstance(built.processors[3], LLMUserAggregator)
    assert isinstance(built.processors[4], SarvamLLMService)
    assert isinstance(built.processors[5], SarvamTTSService)
    assert isinstance(built.processors[6], CaptionTap)
    assert built.processors[6].speaker == "agent"
    assert built.processors[7] is transport.output()
    assert isinstance(built.processors[8], LLMAssistantAggregator)

    # No Pipecat VAD analyzer anywhere
    for proc in built.processors:
        assert getattr(proc, "_vad_analyzer", None) is None
        assert getattr(proc, "vad_analyzer", None) is None

    # STT configuration (8 kHz, saaras:v4, fast, silence_duration_ms=500, keyterms)
    assert built.stt._init_sample_rate == 8000
    assert built.stt._endpointing == "vad"
    assert built.stt._settings.model == "saaras:v4"
    assert built.stt._settings.stream_type == "fast"
    assert built.stt._settings.mode == "transcribe"
    assert built.stt._settings.silence_duration_ms == 500
    assert "Cisplatin" in built.stt._keyterms
    assert "50 mg" in built.stt._keyterms
    assert "vial" in built.stt._keyterms
    assert "वायल" in built.stt._keyterms
    assert "Ravi" in built.stt._keyterms

    # LLM configuration (sarvam-105b, reasoning_effort="none", max_tokens=150)
    assert built.llm._settings.model == "sarvam-105b"
    assert built.llm._settings.reasoning_effort == "none"
    assert built.llm._settings.max_tokens == 150
    assert "Cisplatin" in str(built.llm._settings.system_instruction)

    # TTS configuration (8 kHz, bulbul:v4-flash, voice via Settings, min_buffer_size=30)
    assert built.tts._init_sample_rate == 8000
    assert built.tts._settings.model == "bulbul:v4-flash"
    assert built.tts._settings.voice == "aparna_hi_customer"
    assert built.tts._settings.min_buffer_size == 30
    assert built.tts._settings.enable_preprocessing is True

    # Four tools declared and registered
    tool_names = [t.name for t in built.tools_schema.standard_tools]
    assert tool_names == ["record_answer", "wait_on_line", "switch_language", "end_call"]
    assert built.registered_tools == tool_names
    for name in tool_names:
        assert built.llm.has_function(name)

    # Worker policy and sample rates
    assert built.worker._processor_unusable_policy == ProcessorUnusablePolicy.END
    assert built.worker._params.audio_in_sample_rate == 8000
    assert built.worker._params.audio_out_sample_rate == 8000
    assert built.worker._params.enable_metrics is True
    assert built.worker._params.enable_usage_metrics is True


def test_empty_voice_for_language_raises_clear_error() -> None:
    settings = _fake_live_settings(sarvam_tts_voice_hi="")
    ctx = build_test_context(settings, language="hi-IN")
    with pytest.raises(ValueError, match="SARVAM_TTS_VOICE_HI"):
        build_call_pipeline(
            transport=_FakeTransport(),
            settings=settings,
            ctx=ctx,
            call_id="01NOVOICE",
        )


# ---------------------------------------------------------------------------
# 3. Prompt render: no unresolved placeholders, has medicine + name, no phone
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("language", ["hi-IN", "te-IN", "en-IN"])
def test_prompt_render_contains_facts_and_no_placeholders_or_phones(language: str) -> None:
    settings = _fake_live_settings()
    ctx = build_test_context(settings, language=language)
    rendered = render_call_prompt(ctx)

    assert "{" not in rendered
    assert "}" not in rendered
    assert "<!--" not in rendered
    assert "Cisplatin" in rendered
    assert "50 mg" in rendered
    assert "Ravi" in rendered
    assert "Sai Medicals" in rendered
    assert not re.search(r"\+\d{8,15}", rendered)
    assert not re.search(r"\b\d{10}\b", rendered)

    # Fixed lines render cleanly too
    assert "{" not in greeting_for(ctx)
    assert "{" not in goodbye_for(ctx)
    assert "{" not in idle_check_for(ctx)


def test_render_template_strict_rejects_unresolved_placeholder() -> None:
    with pytest.raises(ValueError, match="Unresolved placeholder"):
        render_template_strict("Hello {known} and {missing_key}", {"known": "world"})


# ---------------------------------------------------------------------------
# 4. CaptionTap: forwards frames unchanged, emits captions, never logs text
# ---------------------------------------------------------------------------
async def test_caption_tap_forwards_unchanged_and_never_logs_text() -> None:
    emitted: list[tuple[str, str]] = []
    captured_logs: list[str] = []

    async def _on_caption(speaker: str, text: str) -> None:
        emitted.append((speaker, text))

    user_tap = CaptionTap("user", on_caption=_on_caption)
    agent_tap = CaptionTap("agent", on_caption=_on_caption)
    sink = _PassThroughProcessor("sink")
    worker = PipelineWorker(
        Pipeline([user_tap, agent_tap, sink]),
        params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000),
    )

    secret_shop_line = "हाँ जी, चार सौ बीस रुपये का एक वायल है।"
    secret_agent_line = "धन्यवाद जी, कृपया रवि के नाम पर रख दीजिए।"
    interim_line = "हाँ..."
    t_frame = TranscriptionFrame(text=secret_shop_line, user_id="shop", timestamp="0")
    interim = InterimTranscriptionFrame(text=interim_line, user_id="shop", timestamp="1")
    tts_frame = TTSTextFrame(text=secret_agent_line, text_type="sentence")

    async def _push_frames(_worker: Any, _frame: Any) -> None:
        await worker.queue_frames([t_frame, interim, tts_frame, EndWorkerFrame(reason="done")])

    worker.event_handler("on_pipeline_started")(_push_frames)

    sink_id = logger.add(
        lambda msg: captured_logs.append(str(msg)),
        level="TRACE",
        filter=_privacy_log_filter,
    )
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(worker)
    try:
        await asyncio.wait_for(runner.run(), timeout=3.0)
    finally:
        logger.remove(sink_id)

    assert t_frame in sink.seen
    assert interim in sink.seen
    assert tts_frame in sink.seen
    assert emitted == [("user", secret_shop_line), ("agent", secret_agent_line)]
    joined_logs = "\n".join(captured_logs)
    assert secret_shop_line not in joined_logs
    assert secret_agent_line not in joined_logs
    assert interim_line not in joined_logs


def test_privacy_log_filter_blocks_pipecat_debug_but_allows_metrics_observer() -> None:
    debug_level = type("Lvl", (), {"no": 10})()
    info_level = type("Lvl", (), {"no": 20})()
    assert _privacy_log_filter({"name": "pipecat.services.sarvam.stt", "level": debug_level}) is (
        False
    )
    assert _privacy_log_filter({"name": "pipecat.services.sarvam.stt", "level": info_level}) is True
    assert (
        _privacy_log_filter(
            {
                "name": "pipecat.observers.loggers.metrics_log_observer",
                "level": debug_level,
            }
        )
        is True
    )


# ---------------------------------------------------------------------------
# 5. Watchdog (INV-4): tiny call_max_duration_s ends the call on time
# ---------------------------------------------------------------------------
async def test_watchdog_ends_call_on_time_inv4() -> None:
    settings = _fake_live_settings(greeting_wait_ms=10)
    ctx = build_test_context(settings, language="hi-IN")
    tts_frames: list[TTSSpeakFrame] = []

    class _RecordingTTS(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSSpeakFrame):
                tts_frames.append(frame)
            await self.push_frame(frame, direction)

    built = build_call_pipeline(
        transport=_FakeTransport(),
        settings=settings,
        ctx=ctx,
        call_id="01WATCHDOG",
        max_duration_s=0.15,
        stt_override=_PassThroughProcessor("fake-stt"),
        llm_override=_FakeLLMProcessor(),
        tts_override=_RecordingTTS(),
    )

    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    await asyncio.wait_for(runner.run(), timeout=2.5)

    assert built.state.end_reason == "timeout"
    assert built.state.ending is True
    assert len(tts_frames) >= 2
    assert tts_frames[0].text == built.greeting_text
    assert tts_frames[-1].text == built.goodbye_text
    assert tts_frames[-1].interruptible is False


async def test_idle_pauses_in_line_wait_and_ends_on_second_idle() -> None:
    settings = _fake_live_settings(greeting_wait_ms=10)
    ctx = build_test_context(settings, language="hi-IN")
    tts_frames: list[TTSSpeakFrame] = []
    got_greeting = asyncio.Event()

    class _RecordingTTS(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSSpeakFrame):
                tts_frames.append(frame)
                if frame.text == greeting_for(ctx):
                    got_greeting.set()
            await self.push_frame(frame, direction)

    built = build_call_pipeline(
        transport=_FakeTransport(),
        settings=settings,
        ctx=ctx,
        call_id="01IDLE",
        max_duration_s=5.0,
        stt_override=_PassThroughProcessor("fake-stt"),
        llm_override=_FakeLLMProcessor(),
        tts_override=_RecordingTTS(),
    )

    async def _drive_idles() -> None:
        await asyncio.wait_for(got_greeting.wait(), timeout=2.0)
        # While line_wait is True, idle must be ignored.
        built.state.line_wait = True
        await built.user_aggregator._call_event_handler("on_user_turn_idle")
        await asyncio.sleep(0.05)
        assert len(tts_frames) == 1

        # Clear line_wait, then trigger first idle -> idle_check_for(ctx).
        built.state.line_wait = False
        await built.user_aggregator._call_event_handler("on_user_turn_idle")
        await asyncio.sleep(0.05)
        assert tts_frames[-1].text == built.idle_check_text

        # Second idle -> goodbye + end_reason="unclear".
        await built.user_aggregator._call_event_handler("on_user_turn_idle")

    driver = asyncio.create_task(_drive_idles())
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    try:
        await asyncio.wait_for(runner.run(), timeout=3.0)
    finally:
        driver.cancel()

    assert built.state.end_reason == "unclear"
    assert [f.text for f in tts_frames] == [
        built.greeting_text,
        built.idle_check_text,
        built.goodbye_text,
    ]


# ---------------------------------------------------------------------------
# 6. Tool handlers: yes/no/unknown mapping, structured-only logging, end_call
# ---------------------------------------------------------------------------
class _StubLLM:
    def __init__(self) -> None:
        self.handlers: dict[str, tuple[Any, bool | None]] = {}

    def register_function(
        self,
        name: str,
        handler: Any,
        *,
        cancel_on_interruption: bool | None = None,
    ) -> None:
        self.handlers[name] = (handler, cancel_on_interruption)


def test_map_yes_no_unknown() -> None:
    assert map_yes_no_unknown("yes") is True
    assert map_yes_no_unknown("no") is False
    assert map_yes_no_unknown("unknown") is None
    assert map_yes_no_unknown(None) is None


async def test_tool_handlers_map_enums_and_log_structured_only() -> None:
    ctx = build_test_context(_fake_live_settings(), language="hi-IN")
    state = CallState(call_id="01TOOLS", language="hi-IN")
    stub_llm = _StubLLM()
    events: list[str] = []

    async def _speak_goodbye() -> None:
        events.append("goodbye")

    async def _end_worker(reason: str) -> None:
        events.append(f"end:{reason}")

    registered = register_call_tools(
        stub_llm,
        state=state,
        ctx=ctx,
        speak_goodbye=_speak_goodbye,
        end_worker=_end_worker,
    )
    assert registered == ["record_answer", "wait_on_line", "switch_language", "end_call"]
    assert all(cancel is False for _, cancel in stub_llm.handlers.values())

    captured_logs: list[str] = []
    sink_id = logger.add(lambda msg: captured_logs.append(str(msg)), level="DEBUG")
    callbacks: list[tuple[Any, Any]] = []

    async def _result_cb(result: Any, *, properties: Any = None) -> None:
        callbacks.append((result, properties))

    def _params(name: str, args: dict[str, Any]) -> FunctionCallParams:
        return FunctionCallParams(
            function_name=name,
            tool_call_id=f"tc-{name}",
            arguments=args,
            llm=stub_llm,  # type: ignore[arg-type]
            pipeline_worker=None,  # type: ignore[arg-type]
            context=None,  # type: ignore[arg-type]
            result_callback=_result_cb,
        )

    try:
        # record_answer with free-text values that MUST NOT appear in logs
        await stub_llm.handlers["record_answer"][0](
            _params(
                "record_answer",
                {
                    "in_stock": "yes",
                    "quantity_available": 2,
                    "unit": "vial",
                    "price_inr": 420,
                    "price_basis": "per_unit",
                    "hold_agreed": "yes",
                    "hold_quantity": 2,
                    "hold_until_text": "SECRET_HOLD_UNTIL_TEXT",
                    "readback_text": "SECRET_READBACK_SENTENCE",
                    "readback_confirmed": True,
                    "alternative_shop": "SECRET_ALT_SHOP",
                    "substitute_offered": "SECRET_SUBSTITUTE",
                    "restock_eta_text": "SECRET_RESTOCK_ETA",
                    "notes": "SECRET_FREE_TEXT_NOTE",
                },
            )
        )
        await stub_llm.handlers["wait_on_line"][0](
            _params("wait_on_line", {"reason": "SECRET_WAIT_REASON"})
        )
        await stub_llm.handlers["switch_language"][0](
            _params("switch_language", {"language": "te-IN"})
        )
        await stub_llm.handlers["end_call"][0](_params("end_call", {"reason": "done"}))
    finally:
        logger.remove(sink_id)

    assert state.answer is not None
    assert state.answer["in_stock"] is True
    assert state.answer["hold_agreed"] is True
    assert state.answer["price_inr"] == 420
    assert state.answer["hold_quantity"] == 2
    assert state.line_wait is True
    assert state.language == "te-IN"
    assert state.end_reason == "done"
    assert events == ["goodbye", "end:done"]

    # end_call disables follow-up LLM turn
    _, end_props = callbacks[-1]
    assert end_props is not None
    assert end_props.run_llm is False

    # Free-text arguments must NEVER appear in logs
    joined = "\n".join(captured_logs)
    for forbidden in (
        "SECRET_HOLD_UNTIL_TEXT",
        "SECRET_READBACK_SENTENCE",
        "SECRET_ALT_SHOP",
        "SECRET_SUBSTITUTE",
        "SECRET_RESTOCK_ETA",
        "SECRET_FREE_TEXT_NOTE",
        "SECRET_WAIT_REASON",
    ):
        assert forbidden not in joined
    assert "'price_inr': 420" in joined
    assert "'in_stock': True" in joined


# ---------------------------------------------------------------------------
# 7. Demo mode isolation: zero keys, no app.voice or pipecat.services.sarvam imports
# ---------------------------------------------------------------------------
def test_demo_mode_does_not_import_voice_or_sarvam(tmp_path: Path) -> None:
    code = (
        "import sys; "
        "from app.main import create_app; "
        "from app.settings import Settings; "
        f"cfg = Settings(_env_file=None, app_mode='demo', live_dial_enabled=False, "
        f"database_url='sqlite+aiosqlite:///{(tmp_path / 'iso.db').as_posix()}', "
        f"allowlist_path='{(tmp_path / 'missing.csv').as_posix()}'); "
        "app = create_app(cfg); "
        "loaded_voice = [m for m in sys.modules if m == 'app.voice' or m.startswith('app.voice.')];"
        "loaded_sarvam = [m for m in sys.modules if 'pipecat.services.sarvam' in m]; "
        "assert not loaded_voice, f'app.voice imported in demo mode: {loaded_voice}'; "
        "assert not loaded_sarvam, f'pipecat sarvam imported in demo mode: {loaded_sarvam}'; "
        "print('OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT / "apps" / "voice",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}"
    assert "OK" in proc.stdout
