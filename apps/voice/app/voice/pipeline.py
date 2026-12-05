"""Pipecat + Sarvam live call pipeline (M1.2 / M1.2b, ARCHITECTURE.md section 11.3).

Pipecat service modules are imported lazily inside functions so demo mode and CI never load them.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from loguru import logger

from app.core.consent import CONSENT_REPLY_WAIT_S, ConsentAction, ConsentGate
from app.core.render import Renderer
from app.settings import Settings
from app.telephony.vobiz_provider import VobizProvider
from app.voice.context import (
    CallContext,
    build_stt_keyterms,
    load_voice_playbook,
    render_call_prompt,
)
from app.voice.lines import (
    consent_ask_for,
    consent_declined_for,
    consent_opening_for,
    consent_repeat_for,
    early_stop_for,
    goodbye_for,
    greeting_for,
    idle_check_for,
)

_SPEECH_START_CAP_S = 4.0
_WATCHDOG_FLUSH_GRACE_S = 5.0
_EARLY_STOP_FLUSH_GRACE_S = 4.0
_BG_TASK_KEYS = ("greeting", "watchdog", "stop_watch", "hangup_watch", "consent")
# After the consent wait, how long a voice that has not produced words yet may still be speaking.
_CONSENT_STT_GRACE_S = 4.0
_CONSENT_VOICE_RECENT_S = 2.5
_CONSENT_LANGUAGES = ("hi-IN", "te-IN", "kn-IN", "en-IN")


@dataclass
class CallMetricsReport:
    """Numeric-only call telemetry summary (zero transcript or text content, INV-5)."""

    call_id: str
    duration_s: float = 0.0
    end_reason: str = "completed"
    first_audio_after_hello_ms: float | None = None
    stt_ttfb_ms: list[float] = field(default_factory=list)
    llm_ttfb_ms: list[float] = field(default_factory=list)
    tts_ttfb_ms: list[float] = field(default_factory=list)
    reasoning_tokens: list[int] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class BuiltCallPipeline:
    """Constructed Pipecat pipeline components returned for runtime execution and offline tests."""

    worker: Any
    processors: list[Any]
    stt: Any
    llm: Any
    tts: Any
    user_aggregator: Any
    context: Any
    tools_schema: Any
    registered_tools: list[str]
    state: Any
    metrics_observer: Any
    greeting_text: str
    goodbye_text: str
    idle_check_text: str
    early_stop_text: str
    watchdog_task_holder: dict[str, asyncio.Task[None] | None]
    consent_gate: ConsentGate | None = None


def make_uninterruptible_speak_frame(text: str) -> Any:
    """Create a TTSSpeakFrame with interruptible=False (field has init=False in Pipecat 1.17)."""
    from pipecat.frames.frames import TTSSpeakFrame

    frame = TTSSpeakFrame(text=text)
    frame.interruptible = False
    return frame


def _language_enum(language: str) -> Any:
    from pipecat.transcriptions.language import Language

    mapping = {
        "hi-IN": Language.HI_IN,
        "te-IN": Language.TE_IN,
        "en-IN": Language.EN_IN,
        "kn-IN": Language.KN_IN,
    }
    if language not in mapping:
        raise ValueError(f"Unsupported language for Sarvam Pipecat services: {language!r}")
    return mapping[language]


async def _invoke_callback(callback: Any, *args: Any) -> None:
    if callback is None:
        return
    result = callback(*args)
    if inspect.isawaitable(result):
        await result


def build_call_pipeline(
    *,
    transport: Any,
    settings: Settings,
    ctx: CallContext,
    call_id: str,
    on_caption: Any = None,
    on_line_wait: Any = None,
    on_record: Any = None,
    stop_event: asyncio.Event | None = None,
    remote_hangup_event: asyncio.Event | None = None,
    early_stop_grace_s: float = _EARLY_STOP_FLUSH_GRACE_S,
    playbooks_dir: Path | None = None,
    max_duration_s: float | None = None,
    stt_override: Any = None,
    llm_override: Any = None,
    tts_override: Any = None,
) -> BuiltCallPipeline:
    """Construct the Pipecat + Sarvam pipeline and attach greeting, stop, disconnect & watchdog."""
    from pipecat.frames.frames import (
        BotStartedSpeakingFrame,
        BotStoppedSpeakingFrame,
        EndWorkerFrame,
        MetricsFrame,
        ProposedUserStartedSpeakingFrame,
        ProposedUserStoppedSpeakingFrame,
        STTUpdateSettingsFrame,
        TranscriptionFrame,
        TTSAudioRawFrame,
        TTSUpdateSettingsFrame,
        UserStartedSpeakingFrame,
        UserStoppedSpeakingFrame,
    )
    from pipecat.metrics.metrics import LLMUsageMetricsData, TTFBMetricsData
    from pipecat.observers.base_observer import BaseObserver, FramePushed
    from pipecat.observers.loggers.metrics_log_observer import MetricsLogObserver
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.aggregators.llm_response_universal import (
        LLMContextAggregatorPair,
        LLMUserAggregatorParams,
    )
    from pipecat.services.sarvam.llm import SarvamLLMService
    from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
    from pipecat.services.sarvam.tts import SarvamTTSService
    from pipecat.services.settings import STTSettings, TTSSettings
    from pipecat.turns.user_mute import MuteUntilFirstBotCompleteUserMuteStrategy
    from pipecat.turns.user_start import ExternalUserTurnStartStrategy
    from pipecat.turns.user_stop import ExternalUserTurnStopStrategy
    from pipecat.turns.user_turn_strategies import UserTurnStrategies

    from app.voice.caption_tap import CaptionTap
    from app.voice.consent_filter import ConsentFilter
    from app.voice.tools import CallState, build_tools_schema, register_call_tools

    pb_root = playbooks_dir if playbooks_dir is not None else settings.playbooks_dir
    playbook = load_voice_playbook(ctx.playbook_id, pb_root)
    renderer = Renderer(playbook.lines)

    voice_id = settings.tts_voice_for(ctx.language)
    lang_enum = _language_enum(ctx.language)
    prompt_text = render_call_prompt(ctx, playbooks_dir=pb_root)
    # nearby-live: the first sentence is the consent opening (AI disclosure + may I ask, INV-2).
    consent_gate = ConsentGate() if ctx.consent_required else None
    greeting_text = (
        consent_opening_for(ctx, playbooks_dir=pb_root)
        if consent_gate is not None
        else greeting_for(ctx, playbooks_dir=pb_root)
    )
    goodbye_text = goodbye_for(ctx, playbooks_dir=pb_root)
    idle_check_text = idle_check_for(ctx, playbooks_dir=pb_root)
    early_stop_text = early_stop_for(ctx, playbooks_dir=pb_root)
    keyterms = build_stt_keyterms(ctx, renderer)
    tools_schema = build_tools_schema(ctx.playbook_id, playbooks_dir=pb_root)

    stt = (
        stt_override
        if stt_override is not None
        else SarvamRealtimeSTTService(
            api_key=settings.sarvam_api_key,
            endpointing="vad",
            sample_rate=8000,
            keyterms=keyterms,
            settings=SarvamRealtimeSTTService.Settings(
                model=settings.sarvam_stt_model,
                language=lang_enum,
                mode="transcribe",
                stream_type="fast",
                silence_duration_ms=settings.stt_silence_duration_ms,
            ),
        )
    )

    llm = (
        llm_override
        if llm_override is not None
        else SarvamLLMService(
            api_key=settings.sarvam_api_key,
            settings=SarvamLLMService.Settings(
                model=settings.sarvam_llm_model,
                reasoning_effort=cast(Any, "none"),
                system_instruction=prompt_text,
                max_tokens=150,
            ),
        )
    )

    tts = (
        tts_override
        if tts_override is not None
        else SarvamTTSService(
            api_key=settings.sarvam_api_key,
            sample_rate=8000,
            settings=SarvamTTSService.Settings(
                model=settings.sarvam_tts_model,
                voice=voice_id,
                language=lang_enum,
                pace=settings.sarvam_tts_pace,
                min_buffer_size=30,
                enable_preprocessing=True,
            ),
        )
    )

    context = LLMContext(messages=[], tools=tools_schema)
    mute_strategy = cast(Any, MuteUntilFirstBotCompleteUserMuteStrategy)()
    context_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=UserTurnStrategies(
                start=[ExternalUserTurnStartStrategy()],
                stop=[ExternalUserTurnStopStrategy(timeout=0.2, wait_for_transcript=True)],
            ),
            user_mute_strategies=[mute_strategy],
            user_idle_timeout=8.0,
            user_turn_stop_timeout=3.0,
        ),
    )

    user_tap = CaptionTap("user", on_caption=on_caption)
    agent_tap = CaptionTap("agent", on_caption=on_caption)

    consent_state: dict[str, Any] = {"epoch": 0, "last_voice_at": 0.0, "lines_ctx": ctx}
    consent_handler: dict[str, Any] = {"action": None}

    async def _dispatch_consent(action: ConsentAction, text: str) -> None:
        handler = consent_handler["action"]
        if handler is not None:
            await handler(action, text)

    def _mark_voice() -> None:
        consent_state["last_voice_at"] = time.monotonic()

    consent_filter = (
        ConsentFilter(
            consent_gate, call_id=call_id, on_action=_dispatch_consent, on_voice=_mark_voice
        )
        if consent_gate is not None
        else None
    )

    processors: list[Any] = [
        transport.input(),
        stt,
        user_tap,
        *([consent_filter] if consent_filter is not None else []),
        context_aggregator.user(),
        llm,
        tts,
        agent_tap,
        transport.output(),
        context_aggregator.assistant(),
    ]
    pipeline = Pipeline(processors)

    state = CallState(call_id=call_id, language=ctx.language)
    speech_started_event = asyncio.Event()
    speech_ended_event = asyncio.Event()
    greeting_state = {"sent": False, "queued_at": 0.0, "hello_ended_at": 0.0}
    idle_state = {"count": 0}
    reasoning_logged = {"done": False}

    async def _clear_line_wait(source: str) -> None:
        if state.line_wait:
            state.line_wait = False
            logger.info("Line wait cleared by {} (call_id={})", source, call_id)
            await _invoke_callback(on_line_wait, False)

    class _CallMetricsObserver(BaseObserver):
        """Collects numeric metrics, hello-turn timing, and line_wait clearing (zero text logs)."""

        def __init__(self) -> None:
            super().__init__(observe_every_push=False)
            self.first_audio_after_hello_ms: float | None = None
            self.stt_ttfb_ms: list[float] = []
            self.llm_ttfb_ms: list[float] = []
            self.tts_ttfb_ms: list[float] = []
            self.reasoning_tokens: list[int] = []

        async def on_push_frame(self, data: FramePushed) -> None:
            frame = data.frame

            if isinstance(frame, (ProposedUserStartedSpeakingFrame, UserStartedSpeakingFrame)):
                if not greeting_state["sent"]:
                    speech_started_event.set()
                else:
                    await _clear_line_wait("shop speech")
                    idle_state["count"] = 0

            elif isinstance(frame, (ProposedUserStoppedSpeakingFrame, UserStoppedSpeakingFrame)):
                if not greeting_state["sent"]:
                    speech_started_event.set()
                    speech_ended_event.set()

            elif isinstance(frame, TranscriptionFrame):
                if not greeting_state["sent"] and frame.text.strip():
                    speech_started_event.set()
                    speech_ended_event.set()
                elif greeting_state["sent"] and frame.text.strip():
                    await _clear_line_wait("shop transcript")
                    idle_state["count"] = 0

            elif (
                isinstance(frame, (BotStartedSpeakingFrame, TTSAudioRawFrame))
                and greeting_state["sent"]
                and self.first_audio_after_hello_ms is None
                and greeting_state["hello_ended_at"] > 0.0
            ):
                elapsed_ms = (time.monotonic() - greeting_state["hello_ended_at"]) * 1000.0
                self.first_audio_after_hello_ms = round(max(0.0, elapsed_ms), 1)
                logger.info(
                    "First greeting audio ready (call_id={}, first_audio_after_hello_ms={})",
                    call_id,
                    self.first_audio_after_hello_ms,
                )

            elif (
                isinstance(frame, BotStoppedSpeakingFrame)
                and consent_gate is not None
                and greeting_state["sent"]
                and consent_gate.phase == "opening"
                and not state.ending
            ):
                consent_gate.opening_done()
                consent_state["epoch"] += 1
                old = bg_tasks.get("consent")
                if old is not None and not old.done():
                    old.cancel()
                bg_tasks["consent"] = asyncio.create_task(_consent_timer(consent_state["epoch"]))

            elif isinstance(frame, MetricsFrame):
                for item in frame.data:
                    if isinstance(item, TTFBMetricsData):
                        ms = round(item.value * 1000.0, 1)
                        proc_lower = item.processor.lower()
                        if "stt" in proc_lower:
                            self.stt_ttfb_ms.append(ms)
                        elif "llm" in proc_lower:
                            self.llm_ttfb_ms.append(ms)
                        elif "tts" in proc_lower:
                            self.tts_ttfb_ms.append(ms)
                    elif isinstance(item, LLMUsageMetricsData):
                        rt = item.value.reasoning_tokens
                        rt_val = int(rt) if rt is not None else 0
                        self.reasoning_tokens.append(rt_val)
                        if not reasoning_logged["done"]:
                            reasoning_logged["done"] = True
                            logger.info(
                                "LLM usage check (call_id={}, prompt_tokens={}, "
                                "completion_tokens={}, reasoning_tokens={})",
                                call_id,
                                item.value.prompt_tokens,
                                item.value.completion_tokens,
                                rt_val,
                            )

    metrics_observer = _CallMetricsObserver()

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=8000,
            audio_out_sample_rate=8000,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
        observers=[MetricsLogObserver(), metrics_observer],
        processor_unusable_policy=ProcessorUnusablePolicy.END,
    )

    async def _speak_goodbye() -> None:
        await worker.queue_frame(make_uninterruptible_speak_frame(goodbye_text))

    async def _speak_early_stop() -> None:
        await worker.queue_frame(make_uninterruptible_speak_frame(early_stop_text))

    async def _end_worker(reason: str) -> None:
        await worker.queue_frame(EndWorkerFrame(reason=reason))

    async def _switch_language(language: str) -> None:
        """nearby-live: move TTS voice and STT language to the shop's language."""
        current: CallContext = consent_state["lines_ctx"]
        if language == current.language or language not in _CONSENT_LANGUAGES:
            return
        try:
            voice = settings.tts_voice_for(language)
        except ValueError:
            logger.info("No voice for {}; language kept (call_id={})", language, call_id)
            return
        lang = _language_enum(language)
        await worker.queue_frame(STTUpdateSettingsFrame(delta=STTSettings(language=lang)))
        await worker.queue_frame(
            TTSUpdateSettingsFrame(delta=TTSSettings(voice=voice, language=lang))
        )
        consent_state["lines_ctx"] = replace(current, language=language)
        state.language = language
        logger.info("Call language switched to {} (call_id={})", language, call_id)

    async def _say(text: str) -> None:
        await worker.queue_frame(make_uninterruptible_speak_frame(text))

    async def _end_for_consent(reason: str, line: str | None) -> None:
        state.end_reason = reason
        state.ending = True
        if line:
            await _say(line)
        await _end_worker(reason)

    async def _on_consent_action(action: ConsentAction, text: str) -> None:
        if state.ending or action is ConsentAction.WAIT:
            return
        if action in (ConsentAction.PROCEED, ConsentAction.ASK_AGAIN) and text:
            from app.core.consent import detect_script_language

            detected = detect_script_language(text)
            if detected is not None:
                await _switch_language(detected)
        lines_ctx: CallContext = consent_state["lines_ctx"]
        if action is ConsentAction.PROCEED:
            idle_state["count"] = 0
            await _say(consent_ask_for(lines_ctx, playbooks_dir=pb_root))
        elif action is ConsentAction.ASK_AGAIN:
            await _say(consent_repeat_for(lines_ctx, playbooks_dir=pb_root))
        elif action is ConsentAction.DECLINE:
            await _end_for_consent(
                "declined", consent_declined_for(lines_ctx, playbooks_dir=pb_root)
            )
        elif action is ConsentAction.NO_CONSENT:
            await _end_for_consent("no_consent", goodbye_for(lines_ctx, playbooks_dir=pb_root))
        elif action is ConsentAction.AUTOMATED:
            await _end_for_consent("automated_line", None)

    consent_handler["action"] = _on_consent_action

    async def _consent_timer(epoch: int) -> None:
        """No words within CONSENT_REPLY_WAIT_S of the question: ask again, or give up."""
        assert consent_gate is not None
        await asyncio.sleep(CONSENT_REPLY_WAIT_S)
        grace_until = time.monotonic() + _CONSENT_STT_GRACE_S
        while (
            consent_gate.heard_voice
            and consent_state["epoch"] == epoch
            and consent_gate.phase == "listening"
            and time.monotonic() - consent_state["last_voice_at"] < _CONSENT_VOICE_RECENT_S
            and time.monotonic() < grace_until
        ):
            await asyncio.sleep(0.25)  # someone is talking: let speech-to-text finish
        if state.ending or consent_state["epoch"] != epoch:
            return
        action = consent_gate.on_timeout()
        if action is not ConsentAction.WAIT:
            logger.info("Consent step (call_id={}, action={}, timeout)", call_id, action)
        await _on_consent_action(action, "")

    registered_tools = register_call_tools(
        llm,
        state=state,
        ctx=ctx,
        speak_goodbye=_speak_goodbye,
        end_worker=_end_worker,
        on_switch_language=_switch_language if consent_gate is not None else None,
        on_record=on_record,
        on_line_wait=on_line_wait,
    )

    async def _on_user_turn_started(_aggregator: Any, _strategy: Any) -> None:
        await _clear_line_wait("user turn start")
        idle_state["count"] = 0

    async def _on_user_turn_idle(_aggregator: Any) -> None:
        if state.ending or not greeting_state["sent"]:
            return
        if consent_gate is not None and not consent_gate.open:
            return  # the consent timer owns silence until the shop says yes
        if state.line_wait:
            logger.info("Idle event ignored during line_wait (call_id={})", call_id)
            return
        idle_state["count"] += 1
        if idle_state["count"] == 1:
            logger.info("First idle check triggered (call_id={})", call_id)
            await worker.queue_frame(make_uninterruptible_speak_frame(idle_check_text))
        else:
            logger.info("Second idle triggered; ending call as unclear (call_id={})", call_id)
            state.end_reason = "unclear"
            state.ending = True
            await _speak_goodbye()
            await _end_worker("unclear")

    user_agg: Any = context_aggregator.user()
    user_agg.event_handler("on_user_turn_started")(_on_user_turn_started)
    user_agg.event_handler("on_user_turn_idle")(_on_user_turn_idle)

    for service_name, service in (("stt", stt), ("llm", llm), ("tts", tts)):
        _attach_unusable_handler(
            service=service,
            service_name=service_name,
            call_id=call_id,
            state=state,
            end_worker=_end_worker,
        )

    bg_tasks: dict[str, asyncio.Task[None] | None] = {key: None for key in _BG_TASK_KEYS}
    effective_max_s = (
        float(max_duration_s) if max_duration_s is not None else float(settings.call_max_duration_s)
    )

    async def _handle_remote_disconnect(source: str) -> None:
        if state.ending:
            logger.info(
                "Remote disconnect during shutdown (call_id={}, source={})", call_id, source
            )
            await worker.cancel(reason=state.end_reason or "hung_up")
            return
        logger.info(
            "Remote party hung up; ending pipeline at once (call_id={}, source={})",
            call_id,
            source,
        )
        state.end_reason = "hung_up"
        state.ending = True
        greeting_task = bg_tasks.get("greeting")
        if greeting_task is not None and not greeting_task.done():
            greeting_task.cancel()
        await worker.cancel(reason="hung_up")

    if hasattr(transport, "event_handler"):

        async def _on_client_disconnected(_transport: Any, _client: Any = None) -> None:
            await _handle_remote_disconnect("ws_disconnected")

        transport.event_handler("on_client_disconnected")(_on_client_disconnected)

    async def _greeting_gate() -> None:
        wait_s = settings.greeting_wait_ms / 1000.0
        started_at = time.monotonic()
        try:
            await asyncio.wait_for(speech_started_event.wait(), timeout=wait_s)
        except TimeoutError:
            pass
        else:
            if not speech_ended_event.is_set():
                remaining = max(0.0, _SPEECH_START_CAP_S - (time.monotonic() - started_at))
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(speech_ended_event.wait(), timeout=remaining)

        if state.ending:
            return
        greeting_state["hello_ended_at"] = time.monotonic()
        greeting_state["sent"] = True
        greeting_state["queued_at"] = greeting_state["hello_ended_at"]
        logger.info("Queuing fixed uninterruptible greeting (call_id={})", call_id)
        await worker.queue_frame(make_uninterruptible_speak_frame(greeting_text))

    async def _watchdog() -> None:
        await asyncio.sleep(effective_max_s)
        if state.ending:
            return
        logger.warning(
            "Call watchdog triggered (call_id={}, max_duration_s={})",
            call_id,
            effective_max_s,
        )
        state.end_reason = "timeout"
        state.ending = True
        await _speak_goodbye()
        await _end_worker("timeout")
        await asyncio.sleep(_WATCHDOG_FLUSH_GRACE_S)
        await worker.cancel(reason="timeout")

    async def _stop_watcher() -> None:
        assert stop_event is not None
        await stop_event.wait()
        if state.ending:
            return
        logger.info("Early stop triggered on live call (call_id={})", call_id)
        state.end_reason = "early_stop"
        state.ending = True
        greeting_task = bg_tasks.get("greeting")
        if greeting_task is not None and not greeting_task.done():
            greeting_task.cancel()
        await _speak_early_stop()
        await _end_worker("early_stop")
        await asyncio.sleep(early_stop_grace_s)
        await worker.cancel(reason="early_stop")

    async def _hangup_watcher() -> None:
        assert remote_hangup_event is not None
        await remote_hangup_event.wait()
        await _handle_remote_disconnect("vobiz_hangup")

    async def _on_pipeline_started(_worker: Any, _frame: Any) -> None:
        bg_tasks["greeting"] = asyncio.create_task(_greeting_gate())
        bg_tasks["watchdog"] = asyncio.create_task(_watchdog())
        if stop_event is not None:
            bg_tasks["stop_watch"] = asyncio.create_task(_stop_watcher())
        if remote_hangup_event is not None:
            bg_tasks["hangup_watch"] = asyncio.create_task(_hangup_watcher())

    async def _on_pipeline_error(_worker: Any, frame: Any) -> None:
        proc_name = getattr(getattr(frame, "processor", None), "name", "unknown")
        state.errors.append(f"pipeline_error:{proc_name}")
        if state.end_reason is None:
            state.end_reason = "failed"
        logger.error("Pipeline error (call_id={}, processor={})", call_id, proc_name)

    async def _on_pipeline_finished(_worker: Any, _frame: Any) -> None:
        for key in _BG_TASK_KEYS:
            task = bg_tasks.get(key)
            if task is not None and not task.done():
                task.cancel()

    worker_any: Any = worker
    worker_any.event_handler("on_pipeline_started")(_on_pipeline_started)
    worker_any.event_handler("on_pipeline_error")(_on_pipeline_error)
    worker_any.event_handler("on_pipeline_finished")(_on_pipeline_finished)

    return BuiltCallPipeline(
        worker=worker,
        processors=processors,
        stt=stt,
        llm=llm,
        tts=tts,
        user_aggregator=context_aggregator.user(),
        context=context,
        tools_schema=tools_schema,
        registered_tools=registered_tools,
        state=state,
        metrics_observer=metrics_observer,
        greeting_text=greeting_text,
        goodbye_text=goodbye_text,
        idle_check_text=idle_check_text,
        early_stop_text=early_stop_text,
        watchdog_task_holder=bg_tasks,
        consent_gate=consent_gate,
    )


def _attach_unusable_handler(
    *,
    service: Any,
    service_name: str,
    call_id: str,
    state: Any,
    end_worker: Any,
) -> None:
    async def _on_usable_changed(_processor: Any, is_usable: bool) -> None:
        if is_usable:
            return
        state.errors.append(f"service_unusable:{service_name}")
        state.end_reason = "failed"
        state.ending = True
        logger.error("Service became unusable (call_id={}, service={})", call_id, service_name)
        await end_worker("failed")

    service.event_handler("on_usable_changed")(_on_usable_changed)


async def run_live_call(
    websocket: Any,
    *,
    call_id: str,
    start: Mapping[str, object],
    settings: Settings,
    context: CallContext,
    on_caption: Any = None,
    on_line_wait: Any = None,
    on_record: Any = None,
    stop_event: asyncio.Event | None = None,
    remote_hangup_event: asyncio.Event | None = None,
    provider: VobizProvider | None = None,
) -> CallMetricsReport:
    """Run one live Vobiz + Pipecat + Sarvam conversation and always hang up via Vobiz DELETE."""
    from pipecat.transports.websocket.fastapi import (
        FastAPIWebsocketParams,
        FastAPIWebsocketTransport,
    )
    from pipecat.workers.runner import WorkerRunner
    from pipecat_vobiz import VobizFrameSerializer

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

    built = build_call_pipeline(
        transport=transport,
        settings=settings,
        ctx=context,
        call_id=call_id,
        on_caption=on_caption,
        on_line_wait=on_line_wait,
        on_record=on_record,
        stop_event=stop_event,
        remote_hangup_event=remote_hangup_event,
    )
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    started_at = time.monotonic()

    try:
        await runner.run()
    except Exception as exc:
        built.state.errors.append(f"runner_exception:{type(exc).__name__}")
        if built.state.end_reason is None:
            built.state.end_reason = "failed"
        logger.error("Live call runner failed (call_id={}, err={})", call_id, type(exc).__name__)
    finally:
        for key in _BG_TASK_KEYS:
            task = built.watchdog_task_holder.get(key)
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

        if vobiz_call_id:
            try:
                active_provider = provider if provider is not None else VobizProvider(settings)
                await active_provider.hangup_call(vobiz_call_id)
            except Exception as exc:
                built.state.errors.append(f"hangup_error:{type(exc).__name__}")
                logger.error(
                    "Failed to hang up Vobiz call (call_id={}, err={})",
                    call_id,
                    type(exc).__name__,
                )

    duration_s = round(time.monotonic() - started_at, 2)
    report = CallMetricsReport(
        call_id=call_id,
        duration_s=duration_s,
        end_reason=built.state.end_reason or "completed",
        first_audio_after_hello_ms=built.metrics_observer.first_audio_after_hello_ms,
        stt_ttfb_ms=list(built.metrics_observer.stt_ttfb_ms),
        llm_ttfb_ms=list(built.metrics_observer.llm_ttfb_ms),
        tts_ttfb_ms=list(built.metrics_observer.tts_ttfb_ms),
        reasoning_tokens=list(built.metrics_observer.reasoning_tokens),
        tool_calls=list(built.state.tool_calls),
        errors=list(built.state.errors),
    )
    logger.info(
        "Live call summary (call_id={}, duration_s={}, end_reason={}, "
        "first_audio_after_hello_ms={}, stt_ttfb_ms={}, llm_ttfb_ms={}, tts_ttfb_ms={}, "
        "reasoning_tokens={}, tool_calls={}, errors={})",
        report.call_id,
        report.duration_s,
        report.end_reason,
        report.first_audio_after_hello_ms,
        report.stt_ttfb_ms,
        report.llm_ttfb_ms,
        report.tts_ttfb_ms,
        report.reasoning_tokens,
        report.tool_calls,
        report.errors,
    )
    return report
