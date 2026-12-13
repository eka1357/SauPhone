"""SarvamCallWorker: one live call placed by the hosted Sarvam Voice Agent (ADR-021).

Same `CallWorker` contract as `LiveCallWorker`, but the conversation runs inside Sarvam, so the
hunt learns what happened only when `POST /sarvam/webhook` lands after the call:

1. Dial guard (`pre_dial`, or `can_dial` for hybrid), then `SarvamVAProvider.place_call`.
2. The tile shows ringing ("Dialing"), then talking after a few seconds (Sarvam sends no live
   events, so "Talking" is an estimate; the page says the transcript appears when the call ends).
3. The webhook brings the English transcript and the agent's final variables. They become
   captions and a record, and the orchestrator decides with the unchanged `verify_rules.decide`.

Sarvam has no API to end a call. Early stop therefore only stops new calls: a call that is already
ringing keeps going on the phone, its worker keeps waiting for the webhook (so a refusal still
reaches the do-not-call list and the concurrency slot is held until the call really ends).

The hosted agent paraphrases its read-back, so `readback_text` often does not match a caption
word for word. `align_readback` then picks the last agent turn that says the record's quantity
and price. Affirmation, matching numbers and verbatim evidence are still required (INV-3).
"""

from __future__ import annotations

import asyncio
import math
import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from loguru import logger

from app.core.clock import Clock, RealClock
from app.core.dial_guard import DialCounters, DialDecision, ShopRecord, can_dial
from app.core.numbers import parse_numbers
from app.core.states import (
    CALL_FAILED,
    CALL_NO_ANSWER,
    CALL_NO_RESULT,
    CALL_RINGING,
    CALL_TALKING,
    END_COMPLETED,
    END_ERROR,
    END_NO_ANSWER,
    END_TIMEOUT,
    SPEAKER_AGENT,
    SPEAKER_SHOP,
)
from app.services.logging import mask_phone
from app.settings import Settings
from app.telephony.sarvam_va_provider import (
    OutboundCall,
    SarvamVAProvider,
    agent_variables,
)
from app.workers.base import CallHooks, CallWorker

TALKING_AFTER_S = 6.0
WEBHOOK_GRACE_S = 180.0
_LATE_RESULT_TTL_S = 24 * 3600  # at most the in-memory live hunt retention window
_MAX_SEEN_ATTEMPTS = 500

_SARVAM_WORKERS: dict[str, SarvamCallWorker] = {}
# Cancelled workers and expired result waits can still receive a signed webhook.
# A late refusal must reach the do-not-call list even when the hunt is over.
_ORPHANS: dict[str, SarvamCallWorker] = {}
_SEEN_ATTEMPTS: OrderedDict[str, None] = OrderedDict()

_TRUE = frozenset({"true", "yes", "y", "1", "haan", "han", "ha"})
_FALSE = frozenset({"false", "no", "n", "0", "nahi", "nahin"})
_INT_TEXT = re.compile(r"[0-9]+(?:[.][0-9]+)?")


def get_sarvam_worker(call_id: str) -> SarvamCallWorker | None:
    return _SARVAM_WORKERS.get(call_id) or _ORPHANS.get(call_id)


def clear_sarvam_workers() -> None:
    _SARVAM_WORKERS.clear()
    for worker in list(_ORPHANS.values()):
        worker._release_orphan()
    _ORPHANS.clear()
    _SEEN_ATTEMPTS.clear()


def first_delivery(attempt_id: str) -> bool:
    """True the first time an attempt_id is seen (webhooks are processed once)."""
    if attempt_id in _SEEN_ATTEMPTS:
        return False
    _SEEN_ATTEMPTS[attempt_id] = None
    while len(_SEEN_ATTEMPTS) > _MAX_SEEN_ATTEMPTS:
        _SEEN_ATTEMPTS.popitem(last=False)
    return True


# -- coercion of the agent's final variables (strings like "true", "4", "450", "Rs 450") ---------


def coerce_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value != 0
    if isinstance(value, str):
        text = value.strip().strip(".!").lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
    return None


def coerce_int(value: Any) -> int | None:
    """A non-negative whole number, or None. "Rs 450", "₹1,200", "4.0" and 4 all work."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value >= 0 and value.is_integer() else None
    if isinstance(value, str):
        text = value.strip().lower().replace(",", "").replace("₹", "")
        text = text.removeprefix("rs.").removeprefix("rs").removeprefix("inr").strip()
        if _INT_TEXT.fullmatch(text):
            number = float(text)
            return int(number) if number.is_integer() else None
    return None


def coerce_tri(value: Any) -> str:
    if isinstance(value, str) and value.strip().lower() == "unknown":
        return "unknown"
    parsed = coerce_bool(value)
    if parsed is None:
        return "unknown"
    return "yes" if parsed else "no"


def record_from_variables(
    variables: Mapping[str, Any], *, unit: str, allow_holds: bool
) -> dict[str, Any]:
    """The `record_answer` shape `verify_rules.decide` expects, from final_agent_variables."""
    record: dict[str, Any] = {
        "in_stock": coerce_tri(variables.get("in_stock")),
        "hold_agreed": coerce_tri(variables.get("hold_agreed")) if allow_holds else "no",
        "readback_confirmed": bool(coerce_bool(variables.get("readback_confirmed"))),
    }
    for key in ("quantity_available", "price_inr", "hold_quantity"):
        number = coerce_int(variables.get(key))
        if number is not None:
            record[key] = number
    if not allow_holds:
        record["hold_quantity"] = 0  # never asked: a hold can't be recorded with holds off
    hold_until = variables.get("hold_until_text")  # optional: only if the agent sets it
    if allow_holds and isinstance(hold_until, str) and hold_until.strip():
        record["hold_until_text"] = hold_until.strip()
    readback = variables.get("readback_text")
    if isinstance(readback, str) and readback.strip():
        record["readback_text"] = readback.strip()
    if unit:
        record["unit"] = unit
    if variables.get("price_basis") in ("per_unit", "total"):
        record["price_basis"] = variables["price_basis"]
    return record


# A shop sending us elsewhere ("At Punjagutta, madam", "Try Apollo on Tilak Road"). Only the
# shop's own turns, only capitalised names, and only when the shop did not say it has the medicine.
_PLACE = r"(?P<place>[A-Z0-9][\w&.'-]*(?:\s+[A-Z0-9][\w&.'-]*){0,3})"
_REFERRAL_PATTERNS = (
    re.compile(r"(?<![A-Za-z])(?i:try|check|go to|ask)\s+(?i:at\s+|in\s+|with\s+)?" + _PLACE),
    re.compile(
        r"(?<![A-Za-z])(?i:available|get it|you will get it|you'll get it|you can get it|"
        r"they have it|they will have it|it is there)\s+(?i:at|in|from)\s+" + _PLACE
    ),
    re.compile(r"(?:^|[.!?]\s+)(?i:at|in)\s+" + _PLACE),  # "No. At Punjagutta."
)
# Dropped from the end of a place ("Punjagutta madam").
_HONORIFICS = frozenset(["madam", "sir", "ji", "bhaiya", "amma", "anna", "please"])
# A "place" starting with one of these is not a place ("Try tomorrow", "At the moment").
_NOT_PLACE_START = frozenset(
    ["the", "a", "an", "this", "that", "it", "yes", "no", "okay", "ok", "sorry", "once",
     "again", "later", "tomorrow", "today", "evening", "morning", "night", "madam", "sir"]
)  # fmt: skip
_NONE_VALUES = frozenset({"", "none", "null", "no", "n/a", "na", "nil", "false"})
_ALTERNATIVE_MAX = 80


def _clean_place(raw: str) -> str | None:
    words = raw.split()
    while words and words[-1].casefold().strip(".") in _HONORIFICS:
        words.pop()
    if not words or words[0].casefold().strip(".") in _NOT_PLACE_START:
        return None
    place = " ".join(words).strip(".'-")
    return place[:_ALTERNATIVE_MAX] if len(place) >= 3 else None


def alternative_shop(
    variables: Mapping[str, Any], record: Mapping[str, Any], captions: Sequence[Mapping[str, Any]]
) -> str | None:
    """Where the shop suggested trying: the agent's `alternative_shop`, else the shop's words."""
    value = variables.get("alternative_shop")
    if isinstance(value, str) and value.strip().casefold() not in _NONE_VALUES:
        return " ".join(value.split())[:_ALTERNATIVE_MAX]
    if record.get("in_stock") == "yes":
        return None
    for caption in captions:
        if caption.get("speaker") != "shop":
            continue
        text = str(caption.get("text", ""))
        for pattern in _REFERRAL_PATTERNS:
            match = pattern.search(text)
            if match:
                place = _clean_place(match.group("place"))
                if place:
                    return place
    return None


def declined(variables: Mapping[str, Any]) -> bool:
    """The shop said no or asked not to be called again: the number goes on do-not-call."""
    return (
        coerce_bool(variables.get("consent_given")) is False
        or coerce_bool(variables.get("opted_out")) is True
    )


def consented(variables: Mapping[str, Any]) -> bool:
    """Only an explicit yes counts. Missing, blank or unclear consent is no consent."""
    return coerce_bool(variables.get("consent_given")) is True and not declined(variables)


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def align_readback(
    record: Mapping[str, Any], captions: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Point readback_text at the agent turn that read the numbers back.

    Exact match first. Otherwise the last agent turn that contains the record's quantity and
    price. With no such turn the record is returned unchanged and the call stays needs_check.
    """
    out = dict(record)
    agent_turns = [str(c.get("text", "")) for c in captions if c.get("speaker") == SPEAKER_AGENT]
    wanted_text = out.get("readback_text")
    if isinstance(wanted_text, str) and any(
        _norm(turn) == _norm(wanted_text) for turn in agent_turns
    ):
        return out
    price = out.get("price_inr")
    if not isinstance(price, int) or price <= 0:
        return out
    held = out.get("hold_quantity")
    if out.get("hold_agreed") == "yes" and isinstance(held, int) and held > 0:
        quantity: Any = held
    else:
        quantity = out.get("quantity_available")
    wanted = [price] + ([quantity] if isinstance(quantity, int) and quantity > 0 else [])
    for turn in reversed(agent_turns):
        numbers = parse_numbers(turn)
        if all(number in numbers for number in wanted):
            out["readback_text"] = turn
            return out
    return out


class SarvamCallWorker:
    """One call placed by Sarvam Voice Agents; results arrive on POST /sarvam/webhook."""

    def __init__(
        self,
        *,
        call_id: str,
        hunt_id: str,
        shop: ShopRecord,
        display_shop_name: str,
        language: str,
        request: Mapping[str, Any],
        settings: Settings,
        hooks: CallHooks,
        interrupt: asyncio.Event,
        dial_counters: DialCounters | None = None,
        now_fn: Callable[[], datetime] | None = None,
        provider: SarvamVAProvider | None = None,
        on_finished: Callable[[], None] | None = None,
        allow_holds: bool = True,
        pre_dial: Callable[[], Awaitable[DialDecision]] | None = None,
        on_outcome: Callable[[str], None] | None = None,
        talking_after_s: float = TALKING_AFTER_S,
        webhook_grace_s: float = WEBHOOK_GRACE_S,
        clock: Clock | None = None,
        **_: Any,
    ) -> None:
        self.call_id = call_id
        self._hunt_id = hunt_id
        self._shop = shop
        self._shop_name = display_shop_name
        self._language = language
        self._request = dict(request)
        self._settings = settings
        self._hooks = hooks
        self._interrupt = interrupt
        self._dial_counters = dial_counters or DialCounters()
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._provider = provider or SarvamVAProvider(settings)
        self._on_finished = on_finished
        self._allow_holds = allow_holds
        self._pre_dial = pre_dial
        self._on_outcome = on_outcome
        self._talking_after_s = talking_after_s
        self._webhook_grace_s = webhook_grace_s
        self._clock = clock or RealClock()
        self._attempt_id = ""
        self._webhook_done = asyncio.Event()
        self._delivery_started = False
        self._timed_out = False
        self._expiry: asyncio.TimerHandle | None = None
        self._slot_expiry: asyncio.TimerHandle | None = None
        self._talking_reported = False
        self._orphaned = False
        self._finished = False

    @property
    def hunt_id(self) -> str:
        return self._hunt_id

    @property
    def attempt_id(self) -> str:
        return self._attempt_id

    async def _dial_decision(self) -> DialDecision:
        if self._pre_dial is not None:
            return await self._pre_dial()
        now_ist = self._now_fn().astimezone(ZoneInfo(self._settings.tz_name))
        return can_dial(self._shop, now_ist, self._dial_counters, self._settings)

    async def run(self) -> None:
        _SARVAM_WORKERS[self.call_id] = self
        try:
            decision = await self._dial_decision()
            if not decision.allowed:
                logger.warning(
                    "Sarvam call refused by dial_guard (call_id={}, reason={})",
                    self.call_id,
                    decision.reason,
                )
                if not self._hooks.is_terminal(self.call_id):
                    await self._hooks.end(self.call_id, END_ERROR, status=CALL_FAILED)
                return
            if self._interrupt.is_set() or self._hooks.is_terminal(self.call_id):
                return
            call = OutboundCall(
                hunt_id=self._hunt_id,
                call_id=self.call_id,
                to_e164=self._shop.phone_e164,
                language=self._language,
                agent_variables=agent_variables(
                    self._request, shop_name=self._shop_name, allow_holds=self._allow_holds
                ),
            )
            try:
                self._attempt_id = await self._provider.place_call(call)
            except Exception as exc:
                logger.error(
                    "Sarvam call not placed (call_id={}, err={})", self.call_id, type(exc).__name__
                )
                await self._hooks.end(
                    self.call_id, END_ERROR, status=CALL_FAILED, placement_failed=True
                )
                return
            placed_ms = self._clock.elapsed_ms()
            await self._hooks.status(self.call_id, CALL_RINGING)
            await self._wait_for_webhook(placed_ms)
        except asyncio.CancelledError:
            if self._attempt_id and not self._webhook_done.is_set() and not self._orphaned:
                self._orphan()
            raise
        finally:
            _SARVAM_WORKERS.pop(self.call_id, None)
            if not self._orphaned:
                self._finish()

    def _call_budget_s(self) -> float:
        return (
            float(self._settings.call_ring_timeout_s)
            + float(self._settings.call_max_duration_s)
            + self._webhook_grace_s
        )

    def _orphan(self) -> None:
        self._orphaned = True
        _ORPHANS[self.call_id] = self
        ttl = self._call_budget_s()
        if self._timed_out:
            ttl = max(0.0, _LATE_RESULT_TTL_S - self._clock.elapsed_ms() / 1000)
        self._expiry = asyncio.get_running_loop().call_later(ttl, self._release_orphan)

    def _release_orphan(self) -> None:
        if self._expiry:
            self._expiry.cancel()
            self._expiry = None
        if _ORPHANS.pop(self.call_id, None) is not None:
            self._finish()

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        if self._slot_expiry:
            self._slot_expiry.cancel()
            self._slot_expiry = None
        if self._on_finished is not None:
            self._on_finished()

    async def _wait_for_webhook(self, placed_ms: float) -> None:
        deadline = placed_ms + self._settings.call_result_timeout_s * 1000
        talking_at = placed_ms + self._talking_after_s * 1000
        if talking_at < deadline:
            if await self._clock.sleep_until(talking_at, interrupt=self._webhook_done):
                return
            await self._report_talking()
        if await self._clock.sleep_until(deadline, interrupt=self._webhook_done):
            return
        if self._delivery_started or self._hooks.is_terminal(self.call_id):
            return
        self._timed_out = True
        self._orphan()
        await self._hooks.end(self.call_id, END_TIMEOUT, status=CALL_NO_RESULT)
        # A short notes deadline cannot hang up a hosted call. Keep the concurrency
        # slot until its callback or the ring + conversation budget, whichever is first.
        budget = self._settings.call_ring_timeout_s + self._settings.call_max_duration_s
        remaining = budget - (self._clock.elapsed_ms() - placed_ms) / 1000
        if remaining > 0 and not self._finished:
            self._slot_expiry = asyncio.get_running_loop().call_later(remaining, self._finish)
        else:
            self._finish()

    async def _report_talking(self) -> None:
        if not self._talking_reported and not self._hooks.is_terminal(self.call_id):
            self._talking_reported = True
            await self._hooks.status(self.call_id, CALL_TALKING)

    def _record_outcome(self, reason: str) -> None:
        if self._on_outcome is None:
            return
        try:
            self._on_outcome(reason)
        except Exception as exc:  # the do-not-call write must never break the hunt
            logger.error(
                "outcome callback failed (call_id={}, err={})", self.call_id, type(exc).__name__
            )

    async def on_webhook(self, payload: Mapping[str, Any]) -> None:
        """Apply one verified, first-time webhook delivery to this call."""
        if self._delivery_started:
            return
        self._delivery_started = True
        try:
            await self._apply(payload)
        finally:
            self._webhook_done.set()
            if self._orphaned:
                self._release_orphan()

    async def _apply(self, payload: Mapping[str, Any]) -> None:
        status = str(payload.get("status") or "").strip().lower()
        logger.info(
            "Sarvam webhook (call_id={}, status={}, to={})",
            self.call_id,
            status,
            mask_phone(self._shop.phone_e164),
        )
        if status != "connected":
            if self._timed_out and not await self._hooks.resume_result(
                self.call_id,
                outcome=status if status in ("no_answer", "busy") else "failed",
                record=None,
                captions=[],
            ):
                return
            if not self._hooks.is_terminal(self.call_id):
                if status in ("no_answer", "busy"):
                    reason = END_NO_ANSWER if status == "no_answer" else "busy"
                    await self._hooks.end(self.call_id, reason, status=CALL_NO_ANSWER)
                else:
                    await self._hooks.end(self.call_id, END_ERROR, status=CALL_FAILED)
            return

        raw_vars = payload.get("final_agent_variables")
        variables: Mapping[str, Any] = raw_vars if isinstance(raw_vars, Mapping) else {}
        refused = declined(variables)
        if refused:
            # do-not-call, even after an early stop and even when the opt-out came late
            self._record_outcome("declined")
        if not self._timed_out and self._hooks.is_terminal(self.call_id):
            return  # closed by early stop or the watchdog while the phone call went on

        captions: list[dict[str, str]] = []
        turns = payload.get("interaction_transcript")
        for turn in turns if isinstance(turns, list) else []:
            if not isinstance(turn, Mapping):
                continue
            text = str(turn.get("en_text") or "").strip()
            if not text:
                continue
            speaker = SPEAKER_AGENT if turn.get("role") == "agent" else SPEAKER_SHOP
            captions.append({"speaker": speaker, "text": text})
        reason = "declined" if refused else "no_consent"
        record = None
        if consented(variables):
            record = record_from_variables(
                variables,
                unit=str(self._request.get("unit") or ""),
                allow_holds=self._allow_holds,
            )
            suggested = alternative_shop(variables, record, captions)
            if suggested:
                record["alternative_shop"] = suggested
            record = align_readback(record, captions)
        if self._timed_out and not await self._hooks.resume_result(
            self.call_id,
            outcome=status if record else reason,
            record=record,
            captions=captions if record else [],
        ):
            return
        await self._report_talking()
        for caption in captions:
            await self._hooks.caption(self.call_id, caption["speaker"], caption["text"], None)
        if record is None:
            # Never use stock, price or hold fields without explicit consent.
            await self._hooks.end(self.call_id, reason, status=CALL_NO_ANSWER)
            return
        await self._hooks.record(self.call_id, record)
        await self._hooks.end(self.call_id, END_COMPLETED)


def make_call_worker(
    settings: Settings, *, hunt_id: str, clock: Clock | None = None, **kwargs: Any
) -> CallWorker:
    """The live worker for CALL_BACKEND: Vobiz + Pipecat (default) or a hosted Sarvam agent."""
    if settings.uses_sarvam_agent:
        kwargs.pop("provider", None)  # a Vobiz provider; the Sarvam worker builds its own
        return SarvamCallWorker(settings=settings, hunt_id=hunt_id, clock=clock, **kwargs)
    from app.workers.live import LiveCallWorker

    return LiveCallWorker(settings=settings, **kwargs)
