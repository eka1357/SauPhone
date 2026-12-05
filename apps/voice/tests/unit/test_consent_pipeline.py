"""Consent in the real call pipeline (offline fakes): nothing reaches the LLM before a clear yes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest
from pipecat.frames.frames import (
    BotStoppedSpeakingFrame,
    Frame,
    STTUpdateSettingsFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.workers.runner import WorkerRunner

import app.voice.pipeline as pipeline_module
from app.settings import Settings
from app.voice.context import CallContext, build_test_context
from app.voice.lines import (
    consent_ask_for,
    consent_declined_for,
    consent_opening_for,
    consent_repeat_for,
    goodbye_for,
)
from app.voice.pipeline import BuiltCallPipeline, build_call_pipeline


class _Recorder(FrameProcessor):
    def __init__(self, label: str) -> None:
        super().__init__(name=label)
        self.seen: list[Frame] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        self.seen.append(frame)
        await self.push_frame(frame, direction)

    def register_function(self, name: str, handler: Any, **_: Any) -> None:
        del name, handler

    def spoken(self) -> list[str]:
        return [f.text for f in self.seen if isinstance(f, TTSSpeakFrame)]


class _Transport:
    def __init__(self) -> None:
        self._in = _Recorder("in")
        self._out = _Recorder("out")

    def input(self) -> FrameProcessor:
        return self._in

    def output(self) -> FrameProcessor:
        return self._out


def _settings() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_mode="live",
        sarvam_api_key="fake",
        sarvam_tts_voice="en_voice",
        sarvam_tts_voice_hi="hi_voice",
        sarvam_tts_voice_te="te_voice",
        sarvam_tts_voice_kn="kn_voice",
        greeting_wait_ms=10,
    )


def _nearby_ctx(language: str = "hi-IN") -> CallContext:
    return replace(build_test_context(language=language), consent_required=True, allow_holds=False)


async def _run(
    ctx: CallContext,
    script: Callable[[BuiltCallPipeline, _Recorder], Awaitable[None]],
) -> tuple[BuiltCallPipeline, _Recorder, _Recorder]:
    tts = _Recorder("tts")
    llm = _Recorder("llm")
    built = build_call_pipeline(
        transport=_Transport(),
        settings=_settings(),
        ctx=ctx,
        call_id="01CONSENT",
        max_duration_s=5.0,
        stt_override=_Recorder("stt"),
        llm_override=llm,
        tts_override=tts,
    )

    async def _drive() -> None:
        for _ in range(100):
            if tts.spoken():
                break
            await asyncio.sleep(0.01)
        await script(built, tts)

    driver = asyncio.create_task(_drive())
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(built.worker)
    try:
        await asyncio.wait_for(runner.run(), timeout=4.0)
    finally:
        driver.cancel()
    # A failed step of the script must fail the test with its own error, not be swallowed by
    # cancel() and surface later as a misleading end_reason after the 4 s timeout.
    if driver.done() and not driver.cancelled() and driver.exception() is not None:
        raise driver.exception()  # type: ignore[misc]
    return built, tts, llm


async def _opening_finished(built: BuiltCallPipeline) -> None:
    await built.worker.queue_frame(BotStoppedSpeakingFrame())
    await asyncio.sleep(0.05)


async def _spoken(tts: _Recorder, line: str, timeout: float = 2.0) -> None:
    """Wait until `line` reached the TTS: the pipeline's hop latency varies (Windows timers)."""
    for _ in range(int(timeout / 0.01)):
        if tts.spoken() and tts.spoken()[-1] == line:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"not spoken within {timeout}s; last: {tts.spoken()[-1:]}")


async def _shop_says(built: BuiltCallPipeline, text: str) -> None:
    await built.worker.queue_frame(TranscriptionFrame(text, "shop", "2026-12-05T10:00:00Z"))
    await asyncio.sleep(0.05)


async def _finish(built: BuiltCallPipeline) -> None:
    from pipecat.frames.frames import EndWorkerFrame

    await built.worker.queue_frame(EndWorkerFrame(reason="done"))


def _transcripts(rec: _Recorder) -> list[str]:
    return [f.text for f in rec.seen if isinstance(f, TranscriptionFrame)]


async def test_first_sentence_is_the_uninterruptible_consent_opening() -> None:
    ctx = _nearby_ctx()

    async def script(built: BuiltCallPipeline, _tts: _Recorder) -> None:
        await _finish(built)

    built, tts, _ = await _run(ctx, script)
    first = next(f for f in tts.seen if isinstance(f, TTSSpeakFrame))
    assert first.text == consent_opening_for(ctx)
    assert first.interruptible is False
    assert "AI" in first.text and "30" in first.text
    assert built.consent_gate is not None


async def test_yes_asks_the_medicine_question_and_opens_the_call() -> None:
    ctx = _nearby_ctx()

    async def script(built: BuiltCallPipeline, _tts: _Recorder) -> None:
        await _opening_finished(built)
        await _shop_says(built, "haan boliye")
        await _shop_says(built, "haan hai, do vial hai")
        await _finish(built)

    built, tts, llm = await _run(ctx, script)
    assert tts.spoken()[:2] == [consent_opening_for(ctx), consent_ask_for(ctx)]
    gate = built.consent_gate
    assert gate is not None and gate.open and gate.outcome == "granted"
    # After consent the shop's words go to the conversation, not to the gate.
    assert gate.misses == 0
    assert "haan boliye" not in _transcripts(llm)
    assert built.state.end_reason != "declined"


@pytest.mark.parametrize("reply", ["nahi", "busy hoon", "नो", "వద్దు", "ಬೇಡ", "call mat karo"])
async def test_decline_says_sorry_hangs_up_and_marks_declined(reply: str) -> None:
    ctx = _nearby_ctx()

    async def script(built: BuiltCallPipeline, _tts: _Recorder) -> None:
        await _opening_finished(built)
        await _shop_says(built, reply)

    built, tts, llm = await _run(ctx, script)
    assert built.state.end_reason == "declined"
    assert tts.spoken()[-1] in {
        consent_declined_for(replace(ctx, language=lang)) for lang in ("hi-IN", "te-IN", "kn-IN")
    }
    assert _transcripts(llm) == []


async def test_silence_twice_is_no_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline_module, "CONSENT_REPLY_WAIT_S", 0.05)
    ctx = _nearby_ctx()

    async def script(built: BuiltCallPipeline, tts: _Recorder) -> None:
        await _opening_finished(built)
        await _spoken(tts, consent_repeat_for(ctx))  # first silence: the question is asked again
        await _opening_finished(built)

    built, tts, llm = await _run(ctx, script)
    assert built.state.end_reason == "no_consent"
    assert tts.spoken() == [consent_opening_for(ctx), consent_repeat_for(ctx), goodbye_for(ctx)]
    assert llm.seen == [] or _transcripts(llm) == []


async def test_ivr_prompt_hangs_up_as_automated_line() -> None:
    ctx = _nearby_ctx()

    async def script(built: BuiltCallPipeline, _tts: _Recorder) -> None:
        await _shop_says(built, "Press 1 for English")

    built, tts, _ = await _run(ctx, script)
    assert built.state.end_reason == "automated_line"
    assert tts.spoken() == [consent_opening_for(ctx)]


async def test_kannada_reply_switches_voice_and_asks_in_kannada() -> None:
    ctx = _nearby_ctx("hi-IN")

    async def script(built: BuiltCallPipeline, _tts: _Recorder) -> None:
        await _opening_finished(built)
        await _shop_says(built, "ಹೌದು ಹೇಳಿ")
        await _finish(built)

    built, tts, _ = await _run(ctx, script)
    kn = replace(ctx, language="kn-IN")
    assert tts.spoken()[1] == consent_ask_for(kn)
    assert built.state.language == "kn-IN"
    stt = built.stt
    assert any(isinstance(f, STTUpdateSettingsFrame) for f in stt.seen)
    assert any(isinstance(f, TTSUpdateSettingsFrame) for f in tts.seen)


async def test_hybrid_calls_keep_the_old_greeting_and_no_consent_gate() -> None:
    ctx = build_test_context(language="hi-IN")

    async def script(built: BuiltCallPipeline, _tts: _Recorder) -> None:
        await _finish(built)

    built, tts, _ = await _run(ctx, script)
    assert built.consent_gate is None
    assert tts.spoken()[0] == built.greeting_text
    assert "30" not in tts.spoken()[0]


def test_no_hold_prompt_never_asks_for_a_hold_and_knows_the_opening() -> None:
    from app.voice.context import render_call_prompt

    ctx = _nearby_ctx("te-IN")
    prompt = render_call_prompt(ctx)
    assert "NEVER ASK FOR A HOLD" in prompt
    assert "keep it aside under the name" not in prompt
    assert consent_opening_for(ctx) in prompt
    assert consent_ask_for(ctx) in prompt
    with_holds = render_call_prompt(replace(ctx, allow_holds=True))
    assert "keep it aside under the name" in with_holds
