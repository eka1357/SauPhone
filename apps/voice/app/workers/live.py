"""LiveCallWorker: one real phone call via Vobiz + Pipecat + Sarvam implementing CallWorker.

Pipecat and app.voice modules are imported lazily inside runtime methods so demo mode and CI
never import the live voice stack.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from loguru import logger

from app.core.dial_guard import DialCounters, DialDecision, ShopRecord, can_dial
from app.core.render import localize_needed_by
from app.core.states import (
    CALL_FAILED,
    CALL_NO_ANSWER,
    CALL_RINGING,
    CALL_STOPPED,
    CALL_TALKING,
    END_COMPLETED,
    END_EARLY_STOP,
    END_ERROR,
    END_NO_ANSWER,
    END_TIMEOUT,
    SPEAKER_AGENT,
    SPEAKER_SHOP,
)
from app.settings import Settings
from app.telephony.vobiz_provider import VobizProvider
from app.workers.base import CallHooks

if TYPE_CHECKING:
    from app.voice.context import CallContext
    from app.voice.pipeline import CallMetricsReport

_MAX_FINISHED_IDS = 200
_RING_WAIT_GRACE_S = 15.0
_MEDIA_WAIT_GRACE_S = 30.0

_LIVE_WORKERS: dict[str, LiveCallWorker] = {}
_FINISHED_ORDER: list[str] = []
_FINISHED_SET: set[str] = set()

_PIPELINE_REASON_TO_CONTRACT: dict[str, str] = {
    "done": END_COMPLETED,
    "no_stock": END_COMPLETED,
    "completed": END_COMPLETED,
    "refused": "rejected",
    "rejected": "rejected",
    "wrong_number": "wrong_number",
    "unclear": "silent",
    "silent": "silent",
    "timeout": END_TIMEOUT,
    "hung_up": "hung_up",
    "early_stop": END_EARLY_STOP,
    "cancelled": "cancelled",
    "no_answer": END_NO_ANSWER,
    "busy": "busy",
    "failed": END_ERROR,
    "error": END_ERROR,
    # nearby-live consent outcomes (app/core/consent.py)
    "declined": "declined",
    "no_consent": "no_consent",
    "automated_line": "automated_line",
}
CONSENT_END_REASONS = frozenset({"declined", "no_consent", "automated_line"})

_ERROR_CAUSE_TOKENS = (
    "UNALLOCATED",
    "OUT_OF_ORDER",
    "CONGESTION",
    "FAILED",
    "ERROR",
    "INCOMPATIBLE",
    "NO_ROUTE",
    "FACILITY",
)


def register_live_worker(call_id: str, worker: LiveCallWorker) -> None:
    """Register an active LiveCallWorker by call_id for Vobiz webhook and WS routing."""
    _FINISHED_SET.discard(call_id)
    _LIVE_WORKERS[call_id] = worker


def get_live_worker(call_id: str) -> LiveCallWorker | None:
    """Look up the active LiveCallWorker for call_id, or None when unregistered."""
    return _LIVE_WORKERS.get(call_id)


def unregister_live_worker(call_id: str) -> LiveCallWorker | None:
    """Remove call_id from the active registry and remember it briefly to ignore stale streams."""
    removed = _LIVE_WORKERS.pop(call_id, None)
    if removed is not None and call_id not in _FINISHED_SET:
        _FINISHED_SET.add(call_id)
        _FINISHED_ORDER.append(call_id)
        while len(_FINISHED_ORDER) > _MAX_FINISHED_IDS:
            oldest = _FINISHED_ORDER.pop(0)
            _FINISHED_SET.discard(oldest)
    return removed


def is_finished_live_call(call_id: str) -> bool:
    """True when call_id belonged to a LiveCallWorker that already ended and cleaned up."""
    return call_id in _FINISHED_SET


def clear_live_workers() -> None:
    """Clear the in-memory live worker registry (for tests)."""
    _LIVE_WORKERS.clear()
    _FINISHED_ORDER.clear()
    _FINISHED_SET.clear()


def map_pipeline_end_reason(reason: str | None) -> str:
    """Map an internal pipeline end_reason onto the events.schema.json EndReason enum."""
    key = (reason or "completed").strip().lower()
    return _PIPELINE_REASON_TO_CONTRACT.get(key, END_COMPLETED)


def map_unanswered_hangup_cause(cause: str) -> tuple[str, str]:
    """Map a Vobiz HangupCause on an unanswered call to (end_reason, call_status)."""
    upper = cause.strip().upper()
    if "BUSY" in upper:
        return "busy", CALL_NO_ANSWER
    if "REJECTED" in upper:
        return "rejected", CALL_NO_ANSWER
    if any(token in upper for token in _ERROR_CAUSE_TOKENS):
        return END_ERROR, CALL_FAILED
    return END_NO_ANSWER, CALL_NO_ANSWER


def build_call_context_from_request(
    *,
    request: Mapping[str, Any],
    shop_name: str,
    shop_area: str,
    language: str,
    seconds_left: int,
    playbook_id: str = "medicine_hunt",
) -> CallContext:
    """Construct a privacy-safe CallContext from a hunt request and allowlist language."""
    from app.voice.context import CallContext

    raw_med = request.get("medicine")
    medicine: Mapping[str, Any] = raw_med if isinstance(raw_med, Mapping) else {}
    med_display = str(medicine.get("display") or medicine.get("query") or "Medicine").strip()
    raw_strength = medicine.get("strength")
    strength = (
        str(raw_strength).strip()
        if isinstance(raw_strength, str) and raw_strength.strip()
        else None
    )
    raw_form = medicine.get("form")
    form = str(raw_form).strip() if isinstance(raw_form, str) and raw_form.strip() else None

    raw_qty = request.get("quantity")
    quantity = (
        int(raw_qty)
        if isinstance(raw_qty, int) and not isinstance(raw_qty, bool) and raw_qty >= 1
        else 1
    )
    raw_unit = request.get("unit")
    unit = str(raw_unit).strip() if isinstance(raw_unit, str) and raw_unit.strip() else "vial"

    raw_first_name = request.get("requester_first_name")
    first_name = (
        str(raw_first_name).strip()
        if isinstance(raw_first_name, str) and raw_first_name.strip()
        else "Caller"
    )

    raw_area = request.get("area")
    req_area = (
        str(raw_area).split(",")[0].strip()
        if isinstance(raw_area, str) and raw_area.strip()
        else ""
    )
    resolved_area = req_area or shop_area

    needed_by = request.get("needed_by")
    needed_text = str(needed_by.get("text") or "").strip() if isinstance(needed_by, Mapping) else ""
    needed_by_spoken = (
        localize_needed_by(
            needed_text or "aaj",
            language,
            keep_tak=(language == "hi-IN"),
        )
        or "aaj"
    )

    return CallContext(
        shop_name=shop_name,
        shop_area=resolved_area,
        language=language,
        medicine_display=med_display,
        strength=strength,
        form=form,
        quantity=quantity,
        unit=unit,
        first_name=first_name,
        needed_by_spoken=needed_by_spoken,
        seconds_left=seconds_left,
        playbook_id=playbook_id,
    )


class LiveCallWorker:
    """Runs one live Vobiz + Pipecat + Sarvam call and reports progress through CallHooks."""

    def __init__(
        self,
        *,
        call_id: str,
        shop: ShopRecord,
        display_shop_name: str,
        display_shop_area: str,
        language: str,
        request: Mapping[str, Any],
        settings: Settings,
        hooks: CallHooks,
        interrupt: asyncio.Event,
        dial_counters: DialCounters | None = None,
        now_fn: Callable[[], datetime] | None = None,
        provider: VobizProvider | None = None,
        on_finished: Callable[[], None] | None = None,
        ring_wait_grace_s: float = _RING_WAIT_GRACE_S,
        media_wait_grace_s: float = _MEDIA_WAIT_GRACE_S,
        playbook_id: str = "medicine_hunt",
        consent_required: bool = False,
        allow_holds: bool = True,
        pre_dial: Callable[[], Awaitable[DialDecision]] | None = None,
        on_outcome: Callable[[str], None] | None = None,
    ) -> None:
        self.call_id = call_id
        self._shop = shop
        self._display_shop_name = display_shop_name
        self._display_shop_area = display_shop_area
        self._language = language
        self._request = dict(request)
        self._settings = settings
        self._hooks = hooks
        self._interrupt = interrupt
        self._dial_counters = dial_counters or DialCounters()
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._provider = provider
        self._on_finished = on_finished
        self._ring_wait_grace_s = ring_wait_grace_s
        self._media_wait_grace_s = media_wait_grace_s
        self._playbook_id = playbook_id
        # nearby-live: consent first, holds per ALLOW_HOLDS, and the nearby dial guard in pre_dial
        # (it also paces dials and records the call in the persistent limits before dialing).
        self._consent_required = consent_required
        self._allow_holds = allow_holds
        self._pre_dial = pre_dial
        self._on_outcome = on_outcome

        self._ctx: CallContext | None = None
        self._vobiz_call_uuid: str = ""
        self._ringing_reported = False
        self._talking_reported = False
        self._answered = False
        self._hangup_cause = ""
        self._hangup_status = ""
        self._report: CallMetricsReport | None = None
        self._media_error: str | None = None

        self._media_started = asyncio.Event()
        self._media_done = asyncio.Event()
        self._hangup_received = asyncio.Event()
        self._remote_hangup = asyncio.Event()

    @property
    def context(self) -> CallContext | None:
        return self._ctx

    @property
    def vobiz_call_uuid(self) -> str:
        return self._vobiz_call_uuid

    def _active_provider(self) -> VobizProvider:
        if self._provider is None:
            self._provider = VobizProvider(self._settings)
        return self._provider

    async def _safe_hangup(self) -> None:
        if not self._vobiz_call_uuid:
            return
        try:
            await self._active_provider().cancel_call(self._vobiz_call_uuid)
        except Exception as exc:
            logger.warning(
                "LiveCallWorker hangup failed (call_id={}, err={})",
                self.call_id,
                type(exc).__name__,
            )

    # -- Callbacks invoked by Vobiz webhooks and WS /vobiz/media ---------------------------

    async def on_ring(self, *, vobiz_call_uuid: str = "", call_status: str = "") -> None:
        """Handle signed /vobiz/ring callback."""
        del call_status
        if vobiz_call_uuid and not self._vobiz_call_uuid:
            self._vobiz_call_uuid = vobiz_call_uuid
        if (
            self._ringing_reported
            or self._talking_reported
            or self._hooks.is_terminal(self.call_id)
        ):
            return
        self._ringing_reported = True
        await self._hooks.status(self.call_id, CALL_RINGING)

    async def on_answer(self, *, vobiz_call_uuid: str = "") -> None:
        """Handle signed /vobiz/answer callback."""
        if vobiz_call_uuid and not self._vobiz_call_uuid:
            self._vobiz_call_uuid = vobiz_call_uuid
        self._answered = True

    async def on_hangup(
        self,
        *,
        vobiz_call_uuid: str = "",
        cause: str = "",
        call_status: str = "",
        duration: str = "",
    ) -> None:
        """Handle signed /vobiz/hangup callback."""
        del duration
        if vobiz_call_uuid and not self._vobiz_call_uuid:
            self._vobiz_call_uuid = vobiz_call_uuid
        self._hangup_cause = cause.strip().upper()
        self._hangup_status = call_status.strip().lower()
        self._remote_hangup.set()
        self._hangup_received.set()

    async def _handle_caption(self, speaker: str, text: str) -> None:
        mapped = SPEAKER_SHOP if speaker == "user" else SPEAKER_AGENT
        await self._hooks.caption(self.call_id, mapped, text, None)

    async def _handle_line_wait(self, value: bool) -> None:
        await self._hooks.line_wait(self.call_id, bool(value))

    async def _handle_record(self, raw_record: dict[str, Any]) -> None:
        await self._hooks.record(self.call_id, dict(raw_record))

    async def on_media_start(
        self,
        websocket: Any,
        start: Mapping[str, object],
        *,
        run_live_call_fn: Any = None,
    ) -> None:
        """Run the Pipecat + Sarvam pipeline for this worker when WS /vobiz/media starts."""
        vobiz_id = str(start.get("call_id") or "")
        if vobiz_id and not self._vobiz_call_uuid:
            self._vobiz_call_uuid = vobiz_id

        if self._interrupt.is_set() or self._hooks.is_terminal(self.call_id):
            self._media_done.set()
            with contextlib.suppress(Exception):
                await websocket.close(code=1000, reason="Call already stopped")
            return

        self._answered = True
        self._media_started.set()

        if not self._ringing_reported:
            self._ringing_reported = True
            await self._hooks.status(self.call_id, CALL_RINGING)
        if not self._talking_reported:
            self._talking_reported = True
            await self._hooks.status(self.call_id, CALL_TALKING)

        runner = run_live_call_fn
        if runner is None:
            from app.voice.pipeline import run_live_call

            runner = run_live_call

        assert self._ctx is not None
        try:
            self._report = await runner(
                websocket,
                call_id=self.call_id,
                start=start,
                settings=self._settings,
                context=self._ctx,
                on_caption=self._handle_caption,
                on_line_wait=self._handle_line_wait,
                on_record=self._handle_record,
                stop_event=self._interrupt,
                remote_hangup_event=self._remote_hangup,
                provider=self._active_provider(),
            )
        except Exception as exc:
            self._media_error = type(exc).__name__
            logger.error(
                "LiveCallWorker media pipeline failed (call_id={}, err={})",
                self.call_id,
                self._media_error,
            )
        finally:
            self._media_done.set()

    # -- CallWorker.run --------------------------------------------------------------------

    async def run(self) -> None:
        """Dial the allowlisted volunteer, bridge callbacks to CallHooks, and always clean up."""
        from app.voice.context import pop_call_context, register_call_context

        self._ctx = build_call_context_from_request(
            request=self._request,
            shop_name=self._display_shop_name,
            shop_area=self._display_shop_area,
            language=self._language,
            seconds_left=self._settings.call_max_duration_s,
            playbook_id=self._playbook_id,
        )
        if self._consent_required or not self._allow_holds:
            self._ctx = replace(
                self._ctx,
                consent_required=self._consent_required,
                allow_holds=self._allow_holds,
            )
        register_call_context(self.call_id, self._ctx)
        register_live_worker(self.call_id, self)

        try:
            if self._pre_dial is not None:
                decision = await self._pre_dial()
            else:
                now_ist = self._now_fn().astimezone(ZoneInfo(self._settings.tz_name))
                decision = can_dial(self._shop, now_ist, self._dial_counters, self._settings)
            if not decision.allowed:
                logger.warning(
                    "LiveCallWorker refused by dial_guard (call_id={}, reason={})",
                    self.call_id,
                    decision.reason,
                )
                await self._hooks.end(self.call_id, END_ERROR, status=CALL_FAILED)
                return

            if self._interrupt.is_set() or self._hooks.is_terminal(self.call_id):
                return

            try:
                self._vobiz_call_uuid = await self._active_provider().place_call(
                    self.call_id,
                    self._shop.phone_e164,
                )
            except Exception as exc:
                logger.error(
                    "LiveCallWorker place_call failed (call_id={}, err={})",
                    self.call_id,
                    type(exc).__name__,
                )
                await self._hooks.end(
                    self.call_id, END_ERROR, status=CALL_FAILED, placement_failed=True
                )
                return

            if self._interrupt.is_set() or self._hooks.is_terminal(self.call_id):
                await self._safe_hangup()
                if not self._hooks.is_terminal(self.call_id):
                    await self._hooks.end(self.call_id, END_EARLY_STOP, status=CALL_STOPPED)
                return

            # Phase A: wait for media stream start, pre-answer hangup, interrupt, or ring timeout.
            media_task = asyncio.create_task(self._media_started.wait())
            hangup_task = asyncio.create_task(self._hangup_received.wait())
            interrupt_task = asyncio.create_task(self._interrupt.wait())
            ring_budget = float(self._settings.call_ring_timeout_s) + self._ring_wait_grace_s
            try:
                done, pending = await asyncio.wait(
                    {media_task, hangup_task, interrupt_task},
                    timeout=ring_budget,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            except asyncio.CancelledError:
                for task in (media_task, hangup_task, interrupt_task):
                    if not task.done():
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await task
                await self._safe_hangup()
                raise

            if not self._media_started.is_set():
                if self._interrupt.is_set() or self._hooks.is_terminal(self.call_id):
                    await self._safe_hangup()
                    if not self._hooks.is_terminal(self.call_id):
                        await self._hooks.end(self.call_id, END_EARLY_STOP, status=CALL_STOPPED)
                    return
                if self._hangup_received.is_set():
                    end_reason, status = map_unanswered_hangup_cause(self._hangup_cause)
                    await self._hooks.end(self.call_id, end_reason, status=status)
                    return
                # Ring timeout with no callback
                await self._safe_hangup()
                await self._hooks.end(self.call_id, END_NO_ANSWER, status=CALL_NO_ANSWER)
                return

            # Phase B: media stream is running; wait for run_live_call to finish.
            media_budget = float(self._settings.call_max_duration_s) + self._media_wait_grace_s
            try:
                await asyncio.wait_for(self._media_done.wait(), timeout=media_budget)
            except TimeoutError:
                self._remote_hangup.set()
                await self._safe_hangup()
                await self._hooks.end(self.call_id, END_TIMEOUT, status=None, verifier=None)
                return
            except asyncio.CancelledError:
                self._remote_hangup.set()
                await self._safe_hangup()
                raise

            await self._report_media_outcome()
        finally:
            pop_call_context(self.call_id)
            unregister_live_worker(self.call_id)
            if self._on_finished is not None:
                self._on_finished()

    async def _report_media_outcome(self) -> None:
        if self._hooks.is_terminal(self.call_id):
            return
        if self._media_error is not None:
            await self._hooks.end(self.call_id, END_ERROR, status=CALL_FAILED)
            return

        report = self._report
        raw_reason = report.end_reason if report is not None else "completed"
        if self._on_outcome is not None:
            try:
                self._on_outcome(raw_reason)
            except Exception as exc:  # the do-not-call write must never break the hunt
                logger.error(
                    "outcome callback failed (call_id={}, err={})", self.call_id, type(exc).__name__
                )
        if raw_reason in CONSENT_END_REASONS:
            await self._hooks.end(self.call_id, raw_reason, status=CALL_NO_ANSWER)
            return
        if raw_reason in ("early_stop", "cancelled") or (
            self._interrupt.is_set() and raw_reason not in ("done", "no_stock", "completed")
        ):
            await self._hooks.end(self.call_id, END_EARLY_STOP, status=CALL_STOPPED)
            return
        if raw_reason == "failed":
            await self._hooks.end(self.call_id, END_ERROR, status=CALL_FAILED)
            return

        mapped_reason = map_pipeline_end_reason(raw_reason)
        await self._hooks.end(self.call_id, mapped_reason, status=None, verifier=None)
