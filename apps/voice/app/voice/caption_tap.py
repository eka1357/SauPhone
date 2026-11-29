"""Pass-through FrameProcessor emitting user and agent captions without logging text."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Literal

from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    EndWorkerFrame,
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    TranscriptionFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

Speaker = Literal["user", "agent"]
CaptionCallback = Callable[[Speaker, str], Awaitable[None] | None]


class CaptionTap(FrameProcessor):
    """Forwards every frame unchanged and invokes on_caption for final speech text (INV-5 safe).

    For agent speech inside an LLM response (LLMFullResponseStartFrame to LLMFullResponseEndFrame),
    sentence chunks are joined into one turn caption so multi-sentence turns (including read-backs)
    appear as a single caption matching `readback_text`. Standalone `TTSTextFrame`s (fixed lines
    such as greeting/goodbye or direct unit tests) emit immediately.
    """

    def __init__(
        self,
        speaker: Speaker,
        on_caption: CaptionCallback | None = None,
    ) -> None:
        super().__init__()
        self._speaker: Speaker = speaker
        self._on_caption = on_caption
        self._in_llm_turn = False
        self._agent_parts: list[str] = []

    @property
    def speaker(self) -> Speaker:
        return self._speaker

    async def _emit(self, text: str) -> None:
        if self._on_caption is None:
            return
        cleaned = text.strip()
        if not cleaned:
            return
        result = self._on_caption(self._speaker, cleaned)
        if inspect.isawaitable(result):
            await result

    async def _flush_agent(self) -> None:
        if self._agent_parts:
            combined = " ".join(self._agent_parts)
            self._agent_parts.clear()
            await self._emit(combined)
        self._in_llm_turn = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if self._on_caption is not None:
            if self._speaker == "user":
                if isinstance(frame, TranscriptionFrame) and frame.text and frame.text.strip():
                    await self._emit(frame.text)
            else:
                if isinstance(frame, LLMFullResponseStartFrame):
                    await self._flush_agent()
                    self._in_llm_turn = True
                elif isinstance(frame, TTSTextFrame):
                    text = frame.text.strip() if frame.text else ""
                    if text:
                        if self._in_llm_turn:
                            self._agent_parts.append(text)
                        else:
                            await self._emit(text)
                elif isinstance(
                    frame,
                    (
                        LLMFullResponseEndFrame,
                        InterruptionFrame,
                        EndFrame,
                        EndWorkerFrame,
                        CancelFrame,
                    ),
                ):
                    await self._flush_agent()

        await self.push_frame(frame, direction)
