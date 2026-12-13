"""In-memory hunt state, event log and publish/subscribe (ARCHITECTURE.md sections 6 and 10).

`HuntRun` is the single source of truth for one hunt: every change is an event with a strictly
increasing `seq`, appended to the log before it is published. The orchestrator is the only writer.
Subscribers (SSE streams) get a bounded queue; if one falls behind it is dropped and the client
resumes from `Last-Event-ID`, so no event is ever silently lost.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.states import CALL_TERMINAL, HUNT_TERMINAL

QUEUE_SIZE = 256
SNAPSHOT_CAPTIONS = 20


def iso(moment: datetime | None) -> str | None:
    """RFC 3339 in UTC with a Z suffix; microseconds only when non-zero."""
    if moment is None:
        return None
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class CallState:
    """One shop call inside a hunt."""

    id: str
    seq: int
    shop: dict[str, Any]
    worker: str
    language: str
    status: str = "queued"
    end_reason: str | None = None
    line_wait: bool = False
    dialed_at: datetime | None = None
    answered_at: datetime | None = None
    ended_at: datetime | None = None
    captions: list[dict[str, Any]] = field(default_factory=list)
    record: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    stop_requested: bool = False
    placement_failed: bool = False  # provider refused to start, distinct from a later failure
    stop_reason: str | None = None
    interrupt: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def terminal(self) -> bool:
        return self.status in CALL_TERMINAL

    def updated_data(self) -> dict[str, Any]:
        """`call.updated` event payload."""
        return {
            "call_id": self.id,
            "status": self.status,
            "end_reason": self.end_reason,
            "line_wait": self.line_wait,
            "language": self.language,
            "dialed_at": iso(self.dialed_at),
            "answered_at": iso(self.answered_at),
            "ended_at": iso(self.ended_at),
        }

    def view(self) -> dict[str, Any]:
        """`CallView` for snapshots (last 20 captions only)."""
        return {
            "id": self.id,
            "seq": self.seq,
            "worker": self.worker,
            "shop": self.shop,
            "status": self.status,
            "end_reason": self.end_reason,
            "language": self.language,
            "line_wait": self.line_wait,
            "dialed_at": iso(self.dialed_at),
            "answered_at": iso(self.answered_at),
            "ended_at": iso(self.ended_at),
            "captions": [dict(c) for c in self.captions[-SNAPSHOT_CAPTIONS:]],
            "result": self.result,
            "verification": self.verification,
        }


class Subscription:
    """A bounded event queue for one SSE client."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.dropped = False

    def offer(self, event: dict[str, Any] | None) -> None:
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            # Too slow: close this stream; the client reconnects with Last-Event-ID.
            self.dropped = True
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(None)


@dataclass
class HuntRun:
    """State and event log of one hunt."""

    id: str
    view_token_hash: str
    share_id: str
    playbook: str
    mode: str
    scenario: str | None
    request: dict[str, Any]
    requested_quantity: int
    created_at: datetime
    client_ip_hash: str = ""
    status: str = "dialing"
    held_quantity: int = 0
    winner_call_id: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    summary: dict[str, Any] | None = None
    calls: list[CallState] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    # Private, in-memory evidence only. Never included in snapshots, SSE or public replays.
    late_evidence: dict[str, dict[str, Any]] = field(default_factory=dict, repr=False)
    initial_snapshot: dict[str, Any] | None = None
    finished: bool = False
    tasks: list[asyncio.Task[None]] = field(default_factory=list)
    _subscribers: set[Subscription] = field(default_factory=set)
    _caption_counter: int = 0

    # -- queries ---------------------------------------------------------------------------

    @property
    def last_seq(self) -> int:
        return len(self.events)

    @property
    def terminal(self) -> bool:
        return self.status in HUNT_TERMINAL

    def call_by_id(self, call_id: str) -> CallState:
        for call in self.calls:
            if call.id == call_id:
                return call
        raise KeyError(call_id)

    def hunt_view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "playbook": self.playbook,
            "mode": self.mode,
            "scenario": self.scenario,
            "status": self.status,
            "request": self.request,
            "requested_quantity": self.requested_quantity,
            "held_quantity": self.held_quantity,
            "winner_call_id": self.winner_call_id,
            "created_at": iso(self.created_at),
            "started_at": iso(self.started_at),
            "ended_at": iso(self.ended_at),
            "summary": self.summary,
        }

    def snapshot(self) -> dict[str, Any]:
        """`HuntSnapshot`: the full current state, with `last_seq`."""
        return {
            "hunt": self.hunt_view(),
            "calls": [call.view() for call in self.calls],
            "last_seq": self.last_seq,
        }

    def snapshot_event(self, at: datetime) -> dict[str, Any]:
        """First event on connect: a `hunt.snapshot` whose seq equals the current last seq."""
        return {
            "v": 1,
            "seq": self.last_seq,
            "type": "hunt.snapshot",
            "hunt_id": self.id,
            "at": iso(at),
            "data": self.snapshot(),
        }

    def events_after(self, seq: int) -> list[dict[str, Any]]:
        return [event for event in self.events if event["seq"] > seq]

    # -- writing (orchestrator only) -------------------------------------------------------

    def next_caption_id(self) -> str:
        self._caption_counter += 1
        return f"cap-{self._caption_counter:03d}"

    def emit(self, event_type: str, data: dict[str, Any], at: datetime) -> dict[str, Any]:
        """Append an event to the log, then publish it. `seq` is assigned here."""
        event = {
            "v": 1,
            "seq": self.last_seq + 1,
            "type": event_type,
            "hunt_id": self.id,
            "at": iso(at),
            "data": data,
        }
        self.events.append(event)
        for subscription in list(self._subscribers):
            subscription.offer(event)
        return event

    # -- subscribers -----------------------------------------------------------------------

    def subscribe(self) -> Subscription:
        subscription = Subscription()
        self._subscribers.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        self._subscribers.discard(subscription)

    def close_streams(self) -> None:
        """Tell every subscriber the hunt is over (the stream then ends after draining)."""
        self.finished = True
        for subscription in list(self._subscribers):
            subscription.offer(None)
