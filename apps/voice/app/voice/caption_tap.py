"""Pass-through FrameProcessor emitting user and agent captions without logging text."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Literal

from pipecat.frames.frames import Frame, TranscriptionFrame, TTSTextFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

Speaker = Literal["user", "agent"]
CaptionCallback = Callable[[Speaker, str], Awaitable[None] | None]


class CaptionTap(FrameProcessor):
    """Forwards every frame unchanged and invokes on_caption for final speech text (INV-5 safe)."""

    def __init__(
        self,
        speaker: Speaker,
        on_caption: CaptionCallback | None = None,
    ) -> None:
        super().__init__()
        self._speaker: Speaker = speaker
        self._on_caption = on_caption

    @property
    def speaker(self) -> Speaker:
        return self._speaker

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if self._on_caption is not None:
            is_user_final = self._speaker == "user" and isinstance(frame, TranscriptionFrame)
            is_agent_spoken = self._speaker == "agent" and isinstance(frame, TTSTextFrame)
            if (is_user_final or is_agent_spoken) and isinstance(
                frame, (TranscriptionFrame, TTSTextFrame)
            ):
                text = frame.text
                if text and text.strip():
                    result = self._on_caption(self._speaker, text)
                    if inspect.isawaitable(result):
                        await result

        await self.push_frame(frame, direction)
