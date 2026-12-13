"""DemoCallWorker: replays one shop's scripted timeline (ARCHITECTURE.md section 5.4).

The worker emits exactly what a live call would emit, at the scenario's `at_ms`. If the
orchestrator stops the call while it is talking (early stop or cancel), the scenario's `on_stop`
steps run instead of the remaining steps, offsets measured from the moment of the stop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

from app.core.clock import Clock
from app.core.states import CALL_STOPPED, END_EARLY_STOP
from app.workers.base import CallHooks

# Used when a scenario call has no `on_stop` block.
_GENERIC_STOP_DELAY_MS = 1500.0


class DemoCallWorker:
    """Plays one scripted call."""

    def __init__(
        self,
        *,
        call_id: str,
        seq: int,
        steps: Sequence[Mapping[str, Any]],
        on_stop: Sequence[Mapping[str, Any]] | None,
        verifier: Mapping[str, Any] | None,
        hooks: CallHooks,
        clock: Clock,
        interrupt: asyncio.Event,
        stop_line: tuple[str, str | None] | None = None,
    ) -> None:
        self.call_id = call_id
        self._seq = seq
        self._steps = sorted(steps, key=lambda step: step["at_ms"])
        self._on_stop = list(on_stop) if on_stop is not None else None
        self._verifier = dict(verifier) if verifier is not None else None
        self._hooks = hooks
        self._clock = clock
        self._interrupt = interrupt
        self._stop_line = stop_line

    async def run(self) -> None:
        for index, step in enumerate(self._steps):
            interrupted = await self._clock.sleep_until(
                float(step["at_ms"]), key=(self._seq, index), interrupt=self._interrupt
            )
            if interrupted:
                await self._handle_stop()
                return
            await self._apply(step)
            if step["type"] == "end":
                return

    async def _apply(self, step: Mapping[str, Any]) -> None:
        kind = step["type"]
        if kind == "status":
            await self._hooks.status(self.call_id, str(step["status"]))
        elif kind == "caption":
            await self._hooks.caption(
                self.call_id, str(step["speaker"]), str(step["text"]), step.get("text_en")
            )
        elif kind == "line_wait":
            await self._hooks.line_wait(self.call_id, bool(step["value"]))
        elif kind == "record":
            await self._hooks.record(self.call_id, dict(step["record"]))
        elif kind == "end":
            await self._hooks.end(
                self.call_id,
                str(step["end_reason"]),
                status=step.get("status"),
                verifier=self._verifier,
                placement_failed=step.get("placement_failed") is True,
            )
        else:
            raise ValueError(f"unknown demo step type: {kind}")

    async def _handle_stop(self) -> None:
        """The orchestrator interrupted us. Quiet if it already closed the call itself."""
        if self._hooks.is_terminal(self.call_id):
            return
        base = self._clock.elapsed_ms()
        if self._on_stop is not None:
            for index, step in enumerate(self._on_stop):
                await self._clock.sleep_until(
                    base + float(step.get("after_ms", 0)), key=(self._seq, 1000 + index)
                )
                await self._apply(step)
            return
        if self._stop_line is not None:
            await self._hooks.caption(self.call_id, "agent", *self._stop_line)
        await self._clock.sleep_until(base + _GENERIC_STOP_DELAY_MS, key=(self._seq, 1000))
        await self._hooks.end(
            self.call_id, END_EARLY_STOP, status=CALL_STOPPED, verifier=self._verifier
        )
