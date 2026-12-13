"""HuntOrchestrator: the single writer of a hunt (ARCHITECTURE.md sections 5.2, 5.3, 7, 8).

Workers (demo or live) report call progress through the `CallHooks` methods below. The orchestrator
turns that into events, runs the verification rules before a call may become `confirmed`, and
stops every other call the moment the requested quantity is held (early stop).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from loguru import logger

from app.core.clock import Clock
from app.core.hunt import CallState, HuntRun, iso
from app.core.needed_by import resolve_needed_by
from app.core.playbook import Playbook
from app.core.render import Renderer
from app.core.request_binding import bind_to_request
from app.core.states import (
    CALL_AVAILABLE,
    CALL_CONFIRMED,
    CALL_FAILED,
    CALL_NEEDS_CHECK,
    CALL_NO_ANSWER,
    CALL_NO_RESULT,
    CALL_NO_STOCK,
    CALL_QUEUED,
    CALL_RINGING,
    CALL_STOPPED,
    CALL_TALKING,
    END_CANCELLED,
    END_EARLY_STOP,
    END_ERROR,
    END_TIMEOUT,
    HUNT_CANCELLED,
    HUNT_EXHAUSTED,
    HUNT_FAILED,
    HUNT_FOUND,
)
from app.core.transcript_evidence import transcript_evidence
from app.core.verify_rules import build_call_result, decide, last_readback_reply
from app.workers.base import CallWorker

# AC-08: every call reaches a terminal state within 5 s of a stop.
STOP_DEADLINE_MS = 5000.0
NOTIFY_DELAY_MS = 200.0
_NOTIFY_KEY = (9999,)
_WATCHDOG_KEY = (9000,)


def reported_quantity(result: Mapping[str, Any] | None) -> int:
    """Units a shop said it has. In stock with no number said counts as one."""
    value = (result or {}).get("quantity_available")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return 1


def _not_found_counts(calls: Sequence[CallState]) -> dict[str, int]:
    counts: dict[str, int] = {
        "no_stock": 0,
        "no_answer": 0,
        "needs_check": 0,
        "declined": 0,
        "no_consent": 0,
        "automated": 0,
        "failed": 0,
    }
    for call in calls:
        if call.status == CALL_NO_STOCK:
            counts["no_stock"] += 1
        elif call.status == CALL_NEEDS_CHECK:
            counts["needs_check"] += 1
        elif call.status == CALL_FAILED:
            counts["failed"] += 1
        elif call.status in (CALL_NO_ANSWER, CALL_NO_RESULT):
            if call.end_reason == "declined":
                counts["declined"] += 1
            elif call.end_reason == "no_consent":
                counts["no_consent"] += 1
            elif call.end_reason == "automated_line":
                counts["automated"] += 1
            else:
                counts["no_answer"] += 1
    return counts


class HuntOrchestrator:
    """Runs one hunt: dial plan, call events, verification, early stop, summary."""

    def __init__(
        self,
        run: HuntRun,
        *,
        clock: Clock,
        playbook: Playbook,
        verifier_provider: str,
        hunt_max_duration_s: int,
        stop_on_available: bool = False,
        use_transcript_evidence: bool = False,
        reserve_summary: bool = False,
        can_call_more: bool = False,
    ) -> None:
        self._run = run
        self._clock = clock
        self._playbook = playbook
        self._renderer = Renderer(playbook.lines)
        self._verifier_provider = verifier_provider
        self._max_ms = float(hunt_max_duration_s) * 1000.0
        self._lock = asyncio.Lock()
        self._finalized = False
        # nearby-live (ADR-020). All three are off for demo and hybrid hunts.
        self._stop_on_available = stop_on_available
        self._use_transcript_evidence = use_transcript_evidence
        self._reserve_summary = reserve_summary
        self._can_call_more = can_call_more

    # -- lifecycle -------------------------------------------------------------------------

    async def start(self, workers: Sequence[CallWorker]) -> None:
        """Mark the hunt started and launch every worker."""
        self._run.started_at = self._clock.wall_now()
        for worker in workers:
            self._run.tasks.append(asyncio.create_task(self._run_worker(worker)))
        self._run.tasks.append(asyncio.create_task(self._watch_duration()))

    async def cancel(self) -> None:
        """Cancel the hunt. Hosted calls already placed can still finish."""
        async with self._lock:
            run = self._run
            if run.terminal:
                return
            now = self._clock.wall_now()
            run.status = HUNT_CANCELLED
            self._emit_hunt_updated(now)
            self._stop_remaining(END_CANCELLED, now)
            if all(call.terminal for call in run.calls):
                self._finish(now)

    async def _run_worker(self, worker: CallWorker) -> None:
        try:
            await worker.run()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("worker for call {} crashed", worker.call_id)
            await self.end(worker.call_id, END_ERROR, status=CALL_FAILED)

    async def _watch_duration(self) -> None:
        """HUNT_MAX_DURATION_S: stop whatever is still running, then evaluate normally."""
        await self._clock.sleep_until(self._max_ms, key=_WATCHDOG_KEY)
        async with self._lock:
            if self._finalized:
                return
            now = self._clock.wall_now()
            self._stop_remaining(END_TIMEOUT, now)
            # With only queued/ringing calls left, no worker will call end() again.
            if all(call.terminal for call in self._run.calls):
                self._finish(now)

    async def _watch_stop_deadline(self, deadline_ms: float) -> None:
        """Force-close any call that has not reached a terminal state after a stop."""
        await self._clock.sleep_until(deadline_ms, key=_WATCHDOG_KEY)
        async with self._lock:
            now = self._clock.wall_now()
            forced = False
            for call in self._run.calls:
                if not call.terminal:
                    forced = True
                    self._close_call(call, CALL_STOPPED, call.stop_reason or END_TIMEOUT, now)
            if forced and not self._finalized and all(c.terminal for c in self._run.calls):
                self._finish(now)

    # -- CallHooks -------------------------------------------------------------------------

    def is_terminal(self, call_id: str) -> bool:
        return self._run.call_by_id(call_id).terminal

    async def status(self, call_id: str, status: str) -> None:
        async with self._lock:
            call = self._run.call_by_id(call_id)
            now = self._clock.wall_now()
            if call.terminal:
                return
            if status == CALL_RINGING and call.status == CALL_QUEUED:
                call.status = CALL_RINGING
                call.dialed_at = now
            elif status == CALL_TALKING and call.status == CALL_RINGING:
                call.status = CALL_TALKING
                call.answered_at = now
            else:
                return
            self._run.emit("call.updated", call.updated_data(), now)

    async def caption(self, call_id: str, speaker: str, text: str, text_en: str | None) -> None:
        async with self._lock:
            call = self._run.call_by_id(call_id)
            if call.terminal:
                return
            now = self._clock.wall_now()
            caption = {
                "caption_id": self._run.next_caption_id(),
                "speaker": speaker,
                "text": text,
                "text_en": text_en,
                "language": call.language,
                "at": iso(now),
            }
            call.captions.append(caption)
            self._run.emit("call.caption", {"call_id": call.id, **caption}, now)

    async def line_wait(self, call_id: str, value: bool) -> None:
        async with self._lock:
            call = self._run.call_by_id(call_id)
            if call.terminal or call.line_wait == value:
                return
            call.line_wait = value
            self._run.emit("call.updated", call.updated_data(), self._clock.wall_now())

    async def record(self, call_id: str, record: dict[str, Any]) -> None:
        async with self._lock:
            call = self._run.call_by_id(call_id)
            if not call.terminal:
                call.record = dict(record)

    async def resume_result(
        self,
        call_id: str,
        *,
        outcome: str,
        record: dict[str, Any] | None,
        captions: list[dict[str, str]],
    ) -> bool:
        """Only a result timeout can be superseded. Never reopen a decided hunt."""
        async with self._lock:
            call = self._run.call_by_id(call_id)
            if call.status != CALL_NO_RESULT:
                return False
            now = self._clock.wall_now()
            if self._run.terminal or self._finalized:
                self._run.late_evidence.setdefault(
                    call_id,
                    {
                        "at": iso(now),
                        "outcome": outcome,
                        "record": record,
                        "captions": captions,
                    },
                )
                return False
            call.status = CALL_TALKING if call.answered_at else CALL_RINGING
            call.ended_at = None
            call.end_reason = None
            self._run.emit("call.updated", call.updated_data(), now)
            return True

    async def end(
        self,
        call_id: str,
        end_reason: str,
        *,
        status: str | None = None,
        verifier: dict[str, Any] | None = None,
        placement_failed: bool = False,
    ) -> None:
        async with self._lock:
            call = self._run.call_by_id(call_id)
            if call.terminal:
                return
            now = self._clock.wall_now()
            call.ended_at = now
            call.line_wait = False
            if status == CALL_STOPPED and call.stop_reason:
                call.end_reason = call.stop_reason
            else:
                call.end_reason = end_reason
            if status in (CALL_NO_ANSWER, CALL_NO_RESULT, CALL_FAILED):
                call.status = status
                call.placement_failed = status == CALL_FAILED and placement_failed
            else:
                stopped = status == CALL_STOPPED
                if verifier is None and self._use_transcript_evidence and not stopped:
                    verifier = transcript_evidence(call.record, call.captions)
                verification = decide(
                    call.record,
                    call.captions,
                    verifier,
                    verifier_provider=self._verifier_provider,
                    stopped=stopped,
                )
                result = build_call_result(
                    call.record,
                    language=call.language,
                    hold_until_iso=self._hold_until_iso(call.record, now),
                    readback_affirmed_ok=bool(verification["deterministic"]["readback_affirmed"]),
                )
                if not stopped and result["in_stock"]:
                    self._bind_stock(call, verification, result)
                call.result = result
                call.verification = verification
                call.status = CALL_STOPPED if stopped else str(verification["decision"])
                self._run.emit(
                    "call.result",
                    {
                        "call_id": call.id,
                        "status": call.status,
                        "result": result,
                        "verification": verification,
                    },
                    now,
                )
            self._run.emit("call.updated", call.updated_data(), now)
            self._after_call_end(call, now)

    # -- decisions -------------------------------------------------------------------------

    def _bind_stock(
        self, call: CallState, verification: dict[str, Any], result: dict[str, Any]
    ) -> None:
        record = call.record or {}
        readback, reply = last_readback_reply(call.captions, record.get("readback_text"))
        binding = bind_to_request(
            self._run.request,
            readback or "",
            reply or "",
            record,
            self._playbook.medicines,
            shop_turns=[c["text"] for c in call.captions if c["speaker"] == "shop"],
        )
        result["binding"] = verification["binding"] = {
            "checks": binding.checks,
            "reasons": binding.reasons,
        }
        verification["reasons"].extend(binding.reasons)
        if binding.downgrade_to and verification["decision"] in (CALL_CONFIRMED, CALL_AVAILABLE):
            verification["decision"] = binding.downgrade_to
        if binding.checks["Price"] != "matched":
            result["price_basis"] = None
        if verification["decision"] != CALL_CONFIRMED or binding.checks["Hold"] != "matched":
            if result["hold_agreed"]:
                result["hold_agreed"] = None
            if result["hold_quantity"]:
                # Never report more stock than the quantity actually read back.
                available = result["quantity_available"] or result["hold_quantity"]
                result["quantity_available"] = min(available, result["hold_quantity"])
                result["hold_quantity"] = 0
            result.update(hold_until=None, hold_until_text=None)

    def _hold_until_iso(self, record: Mapping[str, Any] | None, now: datetime) -> str | None:
        if not record or record.get("hold_agreed") != "yes":
            return None
        text = record.get("hold_until_text")
        if not isinstance(text, str):
            return None
        resolved = resolve_needed_by(text, now, self._playbook.needed_by_rules or None)
        return resolved.isoformat(timespec="seconds") if resolved else None

    def _after_call_end(self, call: CallState, now: datetime) -> None:
        run = self._run
        if call.status == CALL_CONFIRMED and call.result is not None:
            quantity = int(call.result.get("hold_quantity") or 0)
            run.held_quantity += quantity
            if not run.terminal:
                if run.winner_call_id is None:
                    run.winner_call_id = call.id
                if run.held_quantity >= run.requested_quantity:
                    run.status = HUNT_FOUND
                    run.winner_call_id = call.id
                    self._emit_hunt_updated(now)
                    self._stop_remaining(END_EARLY_STOP, now)
                else:
                    self._emit_hunt_updated(now)
        elif (
            call.status == CALL_AVAILABLE
            and call.result is not None
            and self._stop_on_available
            and not run.terminal
            and reported_quantity(call.result) >= run.requested_quantity
        ):
            # Holds are off: one shop with enough in stock covers the need. Stop the others.
            # A shop with fewer units than asked is a partial lead: the other calls go on.
            run.status = HUNT_FOUND
            run.winner_call_id = call.id
            self._emit_hunt_updated(now)
            self._stop_remaining(END_EARLY_STOP, now)
        if all(item.terminal for item in run.calls):
            self._finish(now)

    def _stop_remaining(self, reason: str, now: datetime) -> None:
        """Early stop (section 5.3): queued and ringing calls are closed at once, talking calls
        get the courtesy line from their worker and end within a few seconds."""
        pending = False
        for call in self._run.calls:
            if call.terminal:
                continue
            call.stop_reason = reason
            if call.status in (CALL_QUEUED, CALL_RINGING):
                self._close_call(call, CALL_STOPPED, reason, now)
            else:
                call.stop_requested = True
                call.interrupt.set()
                pending = True
        if pending:
            deadline = self._clock.elapsed_ms() + STOP_DEADLINE_MS
            self._run.tasks.append(asyncio.create_task(self._watch_stop_deadline(deadline)))

    def _close_call(self, call: CallState, status: str, end_reason: str, now: datetime) -> None:
        """Terminal state without a result (never dialed, or hung up while ringing)."""
        call.status = status
        call.end_reason = end_reason
        call.ended_at = now
        call.line_wait = False
        call.interrupt.set()
        self._run.emit("call.updated", call.updated_data(), now)

    def _emit_hunt_updated(self, now: datetime) -> None:
        run = self._run
        run.emit(
            "hunt.updated",
            {
                "status": run.status,
                "held_quantity": run.held_quantity,
                "winner_call_id": run.winner_call_id,
                "summary": run.summary,
            },
            now,
        )

    def _best_call(self) -> CallState | None:
        confirmed = [c for c in self._run.calls if c.status == CALL_CONFIRMED and c.result]
        if confirmed:
            by_id = {c.id: c for c in confirmed}
            if self._run.winner_call_id in by_id:
                return by_id[self._run.winner_call_id]
            return min(
                confirmed,
                key=lambda c: (
                    -int((c.result or {}).get("hold_quantity") or 0),
                    int((c.result or {}).get("price_inr") or 10**9),
                ),
            )
        available = [c for c in self._run.calls if c.status == CALL_AVAILABLE and c.result]
        if available:
            wanted = self._run.requested_quantity
            by_id = {c.id: c for c in available}
            if self._run.winner_call_id in by_id:
                return by_id[self._run.winner_call_id]
            # A shop that covers the whole need first, then the cheapest.
            return min(
                available,
                key=lambda c: (
                    reported_quantity(c.result) < wanted,
                    int((c.result or {}).get("price_inr") or 10**9),
                ),
            )
        return None

    def _build_summary(self) -> dict[str, Any]:
        run = self._run
        request = run.request
        language = str(request["language"])
        holds = [
            c.id
            for c in run.calls
            if c.status == CALL_CONFIRMED and c.result and c.result["hold_agreed"]
        ]
        available = [c.id for c in run.calls if c.status == CALL_AVAILABLE]
        needs_check = [c.id for c in run.calls if c.status == CALL_NEEDS_CHECK]

        referrals: list[dict[str, str]] = []
        seen: set[str] = set()
        for call in run.calls:
            name = (call.result or {}).get("alternative_shop")
            if isinstance(name, str) and name and name.lower() not in seen:
                seen.add(name.lower())
                referrals.append({"name": name, "from_call_id": call.id})

        best = self._best_call()
        spoken: dict[str, Any] | None
        if run.status == HUNT_CANCELLED:
            spoken = None
        elif run.status == HUNT_FAILED:
            spoken = self._renderer.spoken("user", "provider_down", language, lambda _: {})
        elif run.calls and all(
            c.status == CALL_NO_ANSWER and c.end_reason in ("busy", "no_answer") for c in run.calls
        ):
            spoken = self._renderer.spoken("user", "unanswered", language, lambda _: {})
        elif best is not None and best.id in holds and best.result is not None:
            shop = self._playbook.shops.get(str(best.shop["id"]), best.shop)
            spoken = self._renderer.found(request, shop, best.result, language)
            if run.held_quantity < run.requested_quantity:
                remaining = run.requested_quantity - run.held_quantity
                suffix = self._renderer.partial_suffix(remaining, language)
                spoken["text"] = f"{spoken['text']} {suffix}"
                spoken["display"] = None
        elif best is not None and best.result is not None:
            shop = self._playbook.shops.get(str(best.shop["id"]), best.shop)
            if best.status == CALL_CONFIRMED:
                spoken = self._renderer.spoken(
                    "user", "stock_only", language, lambda _: {"shop": shop["name"]}
                )
            elif self._reserve_summary:
                spoken = self._renderer.available_reserve(shop, best.result, language)
            else:
                spoken = self._renderer.available_no_hold(shop, language)
            have = reported_quantity(best.result)
            if have < run.requested_quantity:
                suffix = self._renderer.available_partial_suffix(
                    have, run.requested_quantity, language
                )
                spoken["text"] = f"{spoken['text']} {suffix}"
                spoken["display"] = None
        else:
            referral = referrals[0]["name"] if referrals else None
            spoken = self._renderer.not_found(
                len(run.calls),
                referral,
                language,
                counts=_not_found_counts(run.calls),
                can_call_more=self._can_call_more,
            )

        return {
            "best_call_id": best.id if best else None,
            "holds": holds,
            "available": available,
            "referrals": referrals,
            "needs_check": needs_check,
            "spoken": spoken,
        }

    def _finish(self, now: datetime) -> None:
        """Every call is terminal: settle the hunt status, send the summary, then notify."""
        run = self._run
        if self._finalized:
            return
        self._finalized = True
        if not run.terminal:
            # Simulated tiles cannot hide a placement outage on the real side of a hybrid hunt.
            attempts = [c for c in run.calls if c.worker == "live"] or run.calls
            if any(c.status in (CALL_CONFIRMED, CALL_AVAILABLE) for c in run.calls):
                run.status = HUNT_FOUND
            elif attempts and all(c.placement_failed for c in attempts):
                run.status = HUNT_FAILED
            else:
                run.status = HUNT_EXHAUSTED
        best = self._best_call()
        if run.status == HUNT_FOUND and run.winner_call_id is None and best is not None:
            run.winner_call_id = best.id
        run.ended_at = now
        run.summary = self._build_summary()
        self._emit_hunt_updated(now)
        run.tasks.append(asyncio.create_task(self._notify()))

    async def _notify(self) -> None:
        """Browser notification 200 ms after the summary, then close the SSE streams."""
        run = self._run
        await self._clock.sleep_until(self._clock.elapsed_ms() + NOTIFY_DELAY_MS, key=_NOTIFY_KEY)
        message = (run.summary or {}).get("spoken")
        status = "sent" if message else "skipped"
        run.emit(
            "notify.updated",
            {"channel": "browser", "status": status, "message": message},
            self._clock.wall_now(),
        )
        run.close_streams()
        # Nothing else can happen in this hunt: stop watchdogs and idle workers.
        current = asyncio.current_task()
        for task in run.tasks:
            if task is not current and not task.done():
                task.cancel()
