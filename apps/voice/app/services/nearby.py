"""nearby-live hunts: real pharmacies near the user, called in parallel, consent first (ADR-020).

`NearbyDialer` is the one place nearby calls get permission to dial. Every worker awaits
`pre_dial()` before Vobiz is asked to ring a phone. It waits for a free slot (never more than
`min(MAX_CONCURRENT_CALLS, 8)` calls at once), spaces dials by DIAL_INTERVAL_MS, runs
`can_dial_nearby` (INV-1 for this mode) against the persistent limits, and writes the call to
those limits before returning. A shop that declines, or asks not to be called, goes on the
persistent do-not-call list.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from loguru import logger

from app.core.clock import Clock
from app.core.dial_guard import (
    NEARBY_MAX_CONCURRENT_CALLS,
    DialDecision,
    NearbyCounters,
    NearbyTarget,
    ShopRecord,
    can_dial_nearby,
)
from app.core.hunt import CallState, HuntRun
from app.core.india import mask_phone
from app.core.orchestrator import HuntOrchestrator
from app.core.playbook import Playbook
from app.services.nearby_store import NearbyStore
from app.services.shop_finder import NearbyShop, ResolvedLocation
from app.settings import Settings
from app.telephony.vobiz_provider import VobizProvider
from app.workers.base import CallWorker
from app.workers.sarvam import make_call_worker

# Outcomes that put a number on the do-not-call list: the shop said no, or asked us to stop.
DO_NOT_CALL_OUTCOMES = frozenset({"declined", "refused"})
_SLOT_POLL_S = 0.25


class NearbyDialer:
    """Shared by every nearby hunt in the process: slots, pacing, limits, do-not-call."""

    def __init__(
        self,
        settings: Settings,
        store: NearbyStore,
        *,
        now_fn: Callable[[], datetime],
        kill_switch: Callable[[], bool] = lambda: False,
    ) -> None:
        self._settings = settings
        self._store = store
        self._now_fn = now_fn
        self._kill_switch = kill_switch
        self._lock = asyncio.Lock()
        self._active = 0
        self._last_dial = 0.0

    @property
    def store(self) -> NearbyStore:
        return self._store

    @property
    def active_calls(self) -> int:
        return self._active

    @property
    def concurrency(self) -> int:
        return max(1, min(self._settings.max_concurrent_calls, NEARBY_MAX_CONCURRENT_CALLS))

    def check(self, phone_e164: str, *, active: int | None = None) -> DialDecision:
        counters = NearbyCounters(
            calls_today=self._store.calls_today(),
            number_calls_today=self._store.number_calls_today(phone_e164),
            active_calls=self._active if active is None else active,
            kill_switch_active=self._kill_switch(),
        )
        target = NearbyTarget(
            phone_e164=phone_e164, do_not_call=self._store.is_do_not_call(phone_e164)
        )
        return can_dial_nearby(target, self._now_fn(), counters, self._settings)

    def callable_now(self, phone_e164: str) -> bool:
        """Would this number pass the guard if a slot were free (used to pick the shops)?"""
        return self.check(phone_e164, active=0).allowed

    async def acquire(self, phone_e164: str, interrupt: asyncio.Event) -> DialDecision:
        """Wait for a slot and the dial interval, then check and record the call."""
        while True:
            if interrupt.is_set():
                return DialDecision(allowed=False, reason="stopped_before_dial")
            async with self._lock:
                if self._active < self.concurrency:
                    wait = self._settings.dial_interval_ms / 1000.0 - (
                        time.monotonic() - self._last_dial
                    )
                    if wait > 0:
                        await asyncio.sleep(wait)
                    if interrupt.is_set():
                        return DialDecision(allowed=False, reason="stopped_before_dial")
                    decision = self.check(phone_e164)
                    if decision.allowed:
                        self._store.record_call(phone_e164)  # on disk before the phone rings
                        self._active += 1
                        self._last_dial = time.monotonic()
                    return decision
            await asyncio.sleep(_SLOT_POLL_S)

    def release(self) -> None:
        self._active = max(0, self._active - 1)

    def outcome(self, phone_e164: str, reason: str) -> None:
        if reason in DO_NOT_CALL_OUTCOMES:
            self._store.add_do_not_call(phone_e164, reason)
        logger.info("nearby call outcome {} for {}", reason, mask_phone(phone_e164))


def pick_shops(
    shops: Sequence[NearbyShop], dialer: NearbyDialer, *, limit: int
) -> list[NearbyShop]:
    """Best-ranked shops that may be called today: not on the do-not-call list, not called yet."""
    picked: list[NearbyShop] = []
    for shop in shops:
        if len(picked) >= limit:
            break
        if dialer.callable_now(shop.phone.e164):
            picked.append(shop)
    return picked


# Reasons that stop every call, whatever the shop: one message for the whole list.
_GLOBAL_BLOCKS: Final[tuple[str, ...]] = (
    "app_mode_not_live",
    "live_dial_disabled",
    "live_nearby_disabled",
    "kill_switch_active",
    "outside_call_window",
    "daily_call_cap_reached",
)
# Reasons about one number: the shop itself cannot be called today.
_CALLED_OR_DECLINED: Final = frozenset({"shop_daily_cap_reached", "shop_do_not_call"})


def window_text(settings: Settings) -> str:
    zone = "IST" if settings.tz_name == "Asia/Kolkata" else settings.tz_name
    return f"Calls are allowed {settings.call_window_start} to {settings.call_window_end} {zone}."


def unavailable_reason(
    shops: Sequence[NearbyShop],
    dialer: NearbyDialer,
    settings: Settings,
    *,
    near: str,
) -> dict[str, str]:
    """Why no shop of this search can be called now, as {code, message}. Places no call.

    Each blocked state has its own message. Only a dial counts against a number's daily limit
    (`NearbyStore.record_call`); a search or an unconfirmed list counts against nothing.
    """
    if dialer.store.hunts_today() >= settings.nearby_max_hunts_per_day:
        n = settings.nearby_max_hunts_per_day
        return {
            "code": "daily_hunt_cap_reached",
            "message": f"Today's limit of {n} nearby hunts has been used. Try again tomorrow.",
        }
    if not shops:
        return {
            "code": "no_phone_numbers",
            "message": (
                f"No pharmacy with a phone number was found {near}. "
                "Try a wider area or another place."
            ),
        }
    reasons = [dialer.check(shop.phone.e164, active=0).reason for shop in shops]
    for blocked in _GLOBAL_BLOCKS:
        if blocked in reasons:
            return {"code": blocked, "message": _global_message(blocked, settings)}
    if all(reason in _CALLED_OR_DECLINED for reason in reasons):
        k = len(reasons)
        return {
            "code": "all_called_today",
            "message": (
                f"All {k} {'pharmacy' if k == 1 else 'pharmacies'} found {near} were already "
                "called today or asked not to be called. Try another area."
            ),
        }
    return {
        "code": "no_callable_numbers",
        "message": (
            f"None of the pharmacies found {near} has a number we may call. "
            "Try a wider area or another place."
        ),
    }


def _global_message(code: str, settings: Settings) -> str:
    if code == "outside_call_window":
        return window_text(settings)
    if code == "daily_call_cap_reached":
        return (
            f"Today's limit of {settings.max_live_calls_per_day} real calls has been used. "
            "Calls start again tomorrow."
        )
    if code == "kill_switch_active":
        return "Calling is paused by the operator."
    return "Real calls are turned off on this server."


def call_language(settings: Settings, preferred: str) -> str:
    """The state's language when its voice is configured, else English.

    The hosted Sarvam agent (CALL_BACKEND=sarvam) brings its own voices for every language.
    """
    if settings.uses_sarvam_agent:
        return preferred if preferred in ("hi-IN", "te-IN", "kn-IN", "en-IN") else "en-IN"
    for language in (preferred, "en-IN"):
        try:
            settings.tts_voice_for(language)
        except ValueError:
            continue
        return language
    return "en-IN"


def _shop_record(shop: NearbyShop, language: str) -> ShopRecord:
    return ShopRecord(
        shop_id=shop.id,
        name=shop.name,
        area=shop.area,
        address=shop.address,
        lat=shop.lat,
        lng=shop.lng,
        languages=(language,),
        phone_e164=shop.phone.e164,
        allowlisted=False,
        consent_by="asked at the start of the call",
        consent_at="",
        consent_note="nearby-live",
    )


def build_nearby_run(
    playbook: Playbook,
    *,
    shops: Sequence[NearbyShop],
    location: ResolvedLocation,
    request: Mapping[str, Any],
    settings: Settings,
    clock: Clock,
    dialer: NearbyDialer,
    now_fn: Callable[[], datetime],
    new_id: Callable[[], str],
    provider: VobizProvider | None = None,
    view_token_hash: str = "",
    share_id: str = "",
    client_ip_hash: str = "",
    can_call_more: bool = False,
) -> tuple[HuntRun, HuntOrchestrator, list[CallWorker]]:
    """One live call per shop, every one of them asking consent first."""
    language = call_language(settings, location.language)
    run = HuntRun(
        id=new_id(),
        view_token_hash=view_token_hash,
        share_id=share_id,
        playbook=playbook.id,
        mode="live",
        scenario=None,
        request=dict(request),
        requested_quantity=int(request.get("quantity") or 1),
        created_at=now_fn(),
        client_ip_hash=client_ip_hash,
    )
    holds = settings.allow_holds
    orchestrator = HuntOrchestrator(
        run,
        clock=clock,
        playbook=playbook,
        verifier_provider="none",
        hunt_max_duration_s=settings.hunt_max_duration_s,
        stop_on_available=not holds,
        use_transcript_evidence=True,
        reserve_summary=not holds,
        can_call_more=can_call_more,
    )
    workers: list[CallWorker] = []
    for index, shop in enumerate(shops, start=1):
        call = CallState(
            id=new_id(),
            seq=index,
            shop=shop.public_view(language),
            worker="live",
            language=language,
        )
        run.calls.append(call)
        phone = shop.phone.e164
        reserved = {"held": False}

        async def _pre_dial(
            phone: str = phone, interrupt: asyncio.Event = call.interrupt, reserved: Any = reserved
        ) -> DialDecision:
            decision = await dialer.acquire(phone, interrupt)
            reserved["held"] = decision.allowed
            return decision

        def _finished(reserved: Any = reserved) -> None:
            if reserved["held"]:
                reserved["held"] = False
                dialer.release()

        def _outcome(reason: str, phone: str = phone) -> None:
            dialer.outcome(phone, reason)

        workers.append(
            make_call_worker(
                settings,
                clock=clock,
                hunt_id=run.id,
                call_id=call.id,
                shop=_shop_record(shop, language),
                display_shop_name=shop.name,
                display_shop_area=shop.area,
                language=language,
                request=request,
                hooks=orchestrator,
                interrupt=call.interrupt,
                now_fn=now_fn,
                provider=provider,
                on_finished=_finished,
                playbook_id=playbook.id,
                consent_required=True,
                allow_holds=holds,
                pre_dial=_pre_dial,
                on_outcome=_outcome,
            )
        )
    return run, orchestrator, workers
