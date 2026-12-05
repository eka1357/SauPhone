"""Holds a nearby-live call at the consent question until the shop clearly says yes (ADR-021).

Sits between the user caption tap and the user aggregator. While consent is pending, the shop's
words and turn frames never reach the LLM: each final transcript goes to the ConsentGate instead,
and the pipeline acts on the answer (ask the medicine question, ask again, say sorry and hang up).
Once the gate opens, every frame passes through unchanged.

Logs carry the action and the call id only, never what the shop said (INV-5).
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable

from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.core.consent import ConsentAction, ConsentGate

ConsentActionCallback = Callable[[ConsentAction, str], Awaitable[None] | None]

_VOICE_START = (UserStartedSpeakingFrame, VADUserStartedSpeakingFrame)
_HELD_WHILE_PENDING = (
    InterimTranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)


class ConsentFilter(FrameProcessor):
    """Pass-through once consent is granted; until then, consent decides what happens."""

    def __init__(
        self,
        gate: ConsentGate,
        *,
        call_id: str,
        on_action: ConsentActionCallback,
        on_voice: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._gate = gate
        self._call_id = call_id
        self._on_action = on_action
        self._on_voice = on_voice

    @property
    def gate(self) -> ConsentGate:
        return self._gate

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if self._gate.open or direction != FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, TranscriptionFrame):
            text = frame.text or ""
            if text.strip():
                action = self._gate.on_transcript(text)
                if action is not ConsentAction.WAIT:
                    logger.info("Consent step (call_id={}, action={})", self._call_id, action)
                result = self._on_action(action, text)
                if inspect.isawaitable(result):
                    await result
            return  # the consent reply itself never reaches the LLM

        if isinstance(frame, _HELD_WHILE_PENDING):
            if isinstance(frame, _VOICE_START):
                self._gate.on_voice_activity()
                if self._on_voice is not None:
                    self._on_voice()
            return

        await self.push_frame(frame, direction)
