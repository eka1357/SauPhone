"""Worker contract shared by the demo worker and the live Pipecat worker (ADR-003).

A worker reports what happens on one call by calling the hooks below; the orchestrator is the only
writer of hunt state. The live worker (Sarvam speech + Vobiz telephony) implements the same
`CallWorker` protocol as the demo worker, so the engine, verifier rules and early stop run
unchanged in both modes.
"""

from __future__ import annotations

from typing import Any, Protocol


class CallHooks(Protocol):
    """Callbacks a worker uses to report call progress to the orchestrator."""

    async def status(self, call_id: str, status: str) -> None:
        """The call is `ringing` or `talking`."""
        ...

    async def caption(self, call_id: str, speaker: str, text: str, text_en: str | None) -> None:
        """One final utterance by the `agent` or the `shop`."""
        ...

    async def line_wait(self, call_id: str, value: bool) -> None:
        """The shop asked the agent to hold (True) or came back (False)."""
        ...

    async def record(self, call_id: str, record: dict[str, Any]) -> None:
        """The agent's `record_answer` payload for this call."""
        ...

    async def end(
        self,
        call_id: str,
        end_reason: str,
        *,
        status: str | None = None,
        verifier: dict[str, Any] | None = None,
        placement_failed: bool = False,
    ) -> None:
        """The call is over. Explicit statuses bypass a normal stock decision."""
        ...

    async def resume_result(
        self,
        call_id: str,
        *,
        outcome: str,
        record: dict[str, Any] | None,
        captions: list[dict[str, str]],
    ) -> bool:
        """Reopen only a timed-out call in a still-running hunt, or retain private evidence."""
        ...

    def is_terminal(self, call_id: str) -> bool:
        """True once the orchestrator has already closed this call."""
        ...


class CallWorker(Protocol):
    """One call, from dial to hang-up."""

    call_id: str

    async def run(self) -> None:
        """Run the call to completion (or until the orchestrator interrupts it)."""
        ...
