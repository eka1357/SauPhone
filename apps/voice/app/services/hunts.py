"""Hunt manager: creates hunts, keeps them in memory, enforces limits (API_CONTRACT.md section 3).

Demo hunts replay a scripted scenario through the same orchestrator, verification rules and early
stop a live hunt uses (ARCHITECTURE.md section 5.4), so demo mode is also the main integration test.
Hybrid live hunts (M1.2b) replace the simulated winner in the `found` scenario with one real call to
the allowlisted shop named by `LIVE_SHOP_ID` when all INV-1 dial guard checks pass.
nearby-live hunts (ADR-020, `LIVE_NEARBY=true`, takes precedence over `LIVE_SHOP_ID`) find real
pharmacies near the user and call up to 8 of them, each asked for consent first.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from loguru import logger
from pydantic import BaseModel, Field
from ulid import ULID

from app.api.errors import ApiError
from app.core.clock import Clock, RealClock
from app.core.dial_guard import DialCounters, ShopRecord, can_dial
from app.core.hunt import CallState, HuntRun, iso
from app.core.intake_rules import IntakeParser
from app.core.orchestrator import HuntOrchestrator
from app.core.playbook import Playbook
from app.core.render import Renderer
from app.services.allowlist import load_allowlist_file
from app.services.live_request import resolve_live_request
from app.services.nearby import (
    NearbyDialer,
    build_nearby_run,
    call_language,
    pick_shops,
    unavailable_reason,
    window_text,
)
from app.services.nearby_store import NearbyStore
from app.services.shop_finder import (
    LocationNotFound,
    NearbySearch,
    NearbyShop,
    ResolvedLocation,
    ShopFinder,
    ShopSearchFailed,
    haversine_m,
    near_phrase,
    place_name,
)
from app.settings import Settings
from app.telephony.vobiz_provider import VobizProvider
from app.workers.base import CallWorker
from app.workers.demo import DemoCallWorker
from app.workers.sarvam import make_call_worker

MAX_STORED_HUNTS = 200
MAX_ACTIVE_HUNTS = 30
DAY_SECONDS = 24 * 3600

HYBRID_SCENARIO_ID = "found"
HYBRID_REPLACED_SHOP_ID = "demo-sai-medicals"
HYBRID_NO_ANSWER_AT_MS = 22000
_VALID_LANGUAGES = frozenset({"hi-IN", "te-IN", "en-IN"})
NEARBY_MAX_SHOPS = 8
# A shop list shown to the user stays valid this long; the hunt dials only from a confirmed list.
NEARBY_PLAN_TTL_S = 15 * 60
NEARBY_MAX_PLANS = 100
# GPS and a named area further apart than this are "different places": the page asks which one.
NEARBY_CONFLICT_MIN_M = 5_000


@dataclass(frozen=True, slots=True)
class _NearbyPlan:
    """The shops the user saw and confirmed with "Call these N shops" (one use)."""

    location: ResolvedLocation
    shops: tuple[NearbyShop, ...]
    basis: Literal["gps", "area"]
    created: float
    has_more: bool = False


def _script_ends_in_stock(scripted: Mapping[str, Any]) -> bool:
    """True when a scripted demo call's final record step reports in_stock == 'yes'."""
    last_record: Mapping[str, Any] | None = None
    for step in scripted.get("steps", []):
        if isinstance(step, Mapping) and step.get("type") == "record":
            rec = step.get("record")
            if isinstance(rec, Mapping):
                last_record = rec
    return bool(last_record and last_record.get("in_stock") == "yes")


def _hybrid_no_answer_steps(dial_at_ms: int) -> list[dict[str, Any]]:
    """Build a ringing -> no_answer timeline (at 22 s, like demo-sri-balaji)."""
    ring_at = max(0, int(dial_at_ms))
    end_at = max(HYBRID_NO_ANSWER_AT_MS, ring_at + 1000)
    return [
        {"at_ms": ring_at, "type": "status", "status": "ringing"},
        {"at_ms": end_at, "type": "end", "end_reason": "no_answer", "status": "no_answer"},
    ]


class NearbyLocationBody(BaseModel):
    """Browser geolocation, sent only after the user pressed "Use my location"."""

    # Roughly India's bounding box: nearby-live only calls Indian numbers anyway.
    lat: float = Field(ge=6.0, le=37.5)
    lng: float = Field(ge=68.0, le=97.5)


class NearbyLocateBody(BaseModel):
    """`POST /api/nearby/locate` body: coordinates or the area the user typed or said."""

    location: NearbyLocationBody | None = None
    area: str | None = Field(default=None, max_length=120)
    # Both given and far apart: the page asks the user and sends the choice back here.
    prefer: Literal["gps", "area"] | None = None


class CreateHuntBody(BaseModel):
    """`POST /api/hunts` body."""

    playbook: str = "medicine_hunt"
    mode: Literal["demo", "live"] = "demo"
    scenario: str | None = None
    request: dict[str, Any] | None = None
    include_simulated: bool = False
    callback_phone: str | None = None
    # Demo only: playback speed multiplier (the web UI offers 1x and 2x).
    speed: float | None = Field(default=None, ge=0.25, le=8.0)
    # nearby-live only: ignored; the confirmed plan (below) fixes the place and the shops.
    location: NearbyLocationBody | None = None
    # nearby-live only, required: `plan_id` from POST /api/nearby/locate, sent when the user
    # pressed "Call these N shops". Without it nothing is dialled.
    nearby_plan_id: str | None = Field(default=None, max_length=64)


def _new_id() -> str:
    return str(ULID())


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_hunt_request(
    raw_request: Mapping[str, Any] | None,
    *,
    fallback: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge a real user request with scenario defaults while staying events.schema.json-valid."""
    merged: dict[str, Any] = copy.deepcopy(dict(fallback))
    if not isinstance(raw_request, Mapping):
        return merged

    raw_med = raw_request.get("medicine")
    if isinstance(raw_med, Mapping):
        fb_med = merged["medicine"]
        display = str(raw_med.get("display") or raw_med.get("query") or fb_med["display"]).strip()
        query = str(raw_med.get("query") or display or fb_med["query"]).strip()
        merged["medicine"] = {
            "query": query[:120],
            "medicine_id": (
                str(raw_med["medicine_id"])
                if isinstance(raw_med.get("medicine_id"), str) and raw_med["medicine_id"].strip()
                else None
            ),
            "display": display[:80],
            "strength": (
                str(raw_med["strength"]).strip()
                if isinstance(raw_med.get("strength"), str) and raw_med["strength"].strip()
                else None
            ),
            "form": (
                str(raw_med["form"]).strip()
                if isinstance(raw_med.get("form"), str) and raw_med["form"].strip()
                else None
            ),
        }

    if "quantity" in raw_request:
        qty = raw_request["quantity"]
        if isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= 50:
            merged["quantity"] = qty
        else:
            merged["quantity"] = 1

    if "unit" in raw_request:
        unit = raw_request["unit"]
        merged["unit"] = str(unit).strip() if isinstance(unit, str) and unit.strip() else None

    area = raw_request.get("area")
    if isinstance(area, str) and area.strip():
        merged["area"] = area.strip()[:120]

    if "needed_by" in raw_request:
        nb = raw_request["needed_by"]
        if nb is None:
            merged["needed_by"] = None
        elif isinstance(nb, Mapping):
            nb_text = nb.get("text")
            nb_at = nb.get("at")
            merged["needed_by"] = {
                "text": str(nb_text).strip()
                if isinstance(nb_text, str) and nb_text.strip()
                else None,
                "at": str(nb_at).strip() if isinstance(nb_at, str) and nb_at.strip() else None,
            }

    first_name = raw_request.get("requester_first_name")
    if isinstance(first_name, str) and first_name.strip():
        merged["requester_first_name"] = first_name.strip()[:30]

    language = raw_request.get("language")
    if isinstance(language, str) and language in _VALID_LANGUAGES:
        merged["language"] = language

    return merged


@dataclass
class _Entry:
    run: HuntRun
    orchestrator: HuntOrchestrator


def build_demo_run(
    playbook: Playbook,
    scenario_id: str,
    *,
    clock: Clock,
    verifier_provider: str = "sarvam",
    hunt_max_duration_s: int = 300,
    new_id: Callable[[], str] = _new_id,
    now: datetime | None = None,
    view_token_hash: str = "",
    share_id: str = "",
    client_ip_hash: str = "",
) -> tuple[HuntRun, HuntOrchestrator, list[CallWorker]]:
    """Build a hunt, its orchestrator and one `DemoCallWorker` per scripted shop."""
    scenario = playbook.scenarios[scenario_id]
    request = copy.deepcopy(scenario["request"])
    created = now or datetime.now(UTC)
    run = HuntRun(
        id=new_id(),
        view_token_hash=view_token_hash,
        share_id=share_id,
        playbook=playbook.id,
        mode="demo",
        scenario=scenario_id,
        request=request,
        requested_quantity=int(request.get("quantity") or 1),
        created_at=created,
        client_ip_hash=client_ip_hash,
    )
    orchestrator = HuntOrchestrator(
        run,
        clock=clock,
        playbook=playbook,
        verifier_provider=verifier_provider,
        hunt_max_duration_s=hunt_max_duration_s,
    )
    renderer = Renderer(playbook.lines)
    workers: list[CallWorker] = []
    for index, scripted in enumerate(scenario["calls"], start=1):
        shop = playbook.public_shop(scripted["shop_id"])
        language = str(scripted["language"])
        call = CallState(id=new_id(), seq=index, shop=shop, worker="demo", language=language)
        run.calls.append(call)
        stop_text = renderer.template("agent", "early_stop", language)
        on_stop = scripted.get("on_stop")
        workers.append(
            DemoCallWorker(
                call_id=call.id,
                seq=index,
                steps=scripted["steps"],
                on_stop=on_stop,
                verifier=scripted.get("verifier"),
                hooks=orchestrator,
                clock=clock,
                interrupt=call.interrupt,
                stop_line=(stop_text, None),
            )
        )
    return run, orchestrator, workers


def build_hybrid_run(
    playbook: Playbook,
    *,
    live_shop: ShopRecord,
    settings: Settings,
    request: Mapping[str, Any] | None,
    clock: Clock,
    dial_counters: DialCounters,
    now_fn: Callable[[], datetime],
    provider: VobizProvider | None = None,
    on_live_finished: Callable[[], None] | None = None,
    scenario_id: str = HYBRID_SCENARIO_ID,
    replaced_shop_id: str = HYBRID_REPLACED_SHOP_ID,
    new_id: Callable[[], str] = _new_id,
    view_token_hash: str = "",
    share_id: str = "",
    client_ip_hash: str = "",
) -> tuple[HuntRun, HuntOrchestrator, list[CallWorker]]:
    """Build a hybrid live hunt: 7 scripted demo tiles + 1 live call replacing Sai Medicals."""
    scenario = playbook.scenarios[scenario_id]
    normalized_request = _normalize_hunt_request(request, fallback=scenario["request"])
    created = now_fn()
    run = HuntRun(
        id=new_id(),
        view_token_hash=view_token_hash,
        share_id=share_id,
        playbook=playbook.id,
        mode="live",
        scenario=scenario_id,
        request=normalized_request,
        requested_quantity=int(normalized_request.get("quantity") or 1),
        created_at=created,
        client_ip_hash=client_ip_hash,
    )
    orchestrator = HuntOrchestrator(
        run,
        clock=clock,
        playbook=playbook,
        verifier_provider=settings.verifier_provider,
        hunt_max_duration_s=settings.hunt_max_duration_s,
        # The live call has no separate verifier: its proof is verbatim, speaker-matched quotes
        # from its own transcript (INV-3). Scripted tiles bring their own evidence.
        use_transcript_evidence=True,
    )
    renderer = Renderer(playbook.lines)
    workers: list[CallWorker] = []
    replaced = False

    for index, scripted in enumerate(scenario["calls"], start=1):
        shop = playbook.public_shop(scripted["shop_id"])
        if scripted["shop_id"] == replaced_shop_id and not replaced:
            replaced = True
            live_language = live_shop.languages[0] if live_shop.languages else "hi-IN"
            shop["is_demo"] = False
            shop["languages"] = list(live_shop.languages)
            call = CallState(
                id=new_id(),
                seq=index,
                shop=shop,
                worker="live",
                language=live_language,
            )
            run.calls.append(call)
            workers.append(
                make_call_worker(
                    settings,
                    clock=clock,
                    hunt_id=run.id,
                    call_id=call.id,
                    shop=live_shop,
                    display_shop_name=str(shop["name"]),
                    display_shop_area=str(shop["area"]),
                    language=live_language,
                    request=normalized_request,
                    hooks=orchestrator,
                    interrupt=call.interrupt,
                    dial_counters=dial_counters,
                    now_fn=now_fn,
                    provider=provider,
                    on_finished=on_live_finished,
                    playbook_id=playbook.id,
                )
            )
        else:
            language = str(scripted["language"])
            call = CallState(id=new_id(), seq=index, shop=shop, worker="demo", language=language)
            run.calls.append(call)
            stop_text = renderer.template("agent", "early_stop", language)
            if _script_ends_in_stock(scripted):
                steps = _hybrid_no_answer_steps(int(scripted.get("dial_at_ms") or 0))
                on_stop = None
                verifier = None
            else:
                steps = scripted["steps"]
                on_stop = scripted.get("on_stop")
                verifier = scripted.get("verifier")
            workers.append(
                DemoCallWorker(
                    call_id=call.id,
                    seq=index,
                    steps=steps,
                    on_stop=on_stop,
                    verifier=verifier,
                    hooks=orchestrator,
                    clock=clock,
                    interrupt=call.interrupt,
                    stop_line=(stop_text, None),
                )
            )

    if not replaced:
        raise ValueError(f"Scenario {scenario_id!r} has no shop {replaced_shop_id!r} to replace")
    return run, orchestrator, workers


class HuntManager:
    """Owns every hunt in memory and the limits around creating them."""

    def __init__(
        self,
        settings: Settings,
        playbook: Playbook,
        *,
        provider_factory: Callable[[Settings], VobizProvider] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        shop_finder: ShopFinder | None = None,
        nearby_store: NearbyStore | None = None,
    ) -> None:
        self._settings = settings
        self._playbook = playbook
        self._intake_parser: IntakeParser | None = None
        self._provider_factory = provider_factory
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._entries: dict[str, _Entry] = {}
        self._shares: dict[str, str] = {}
        self._idempotency: dict[str, tuple[str, dict[str, Any]]] = {}
        self._ip_hits: dict[str, list[float]] = {}
        self._live_day: str = ""
        self._live_calls_today: int = 0
        self._live_shop_calls_today: dict[str, int] = {}
        self._active_live_calls: int = 0
        self._kill_switch_active: bool = False
        self._shop_finder = shop_finder
        self._nearby_store = nearby_store
        self._nearby_dialer: NearbyDialer | None = None
        self._nearby_plans: dict[str, _NearbyPlan] = {}

    # -- nearby-live -----------------------------------------------------------------------

    @property
    def nearby_dialer(self) -> NearbyDialer:
        """Created on first use so demo and hybrid never touch data/runtime."""
        if self._nearby_dialer is None:
            store = self._nearby_store or NearbyStore(
                self._settings.nearby_state_path, tz_name=self._settings.tz_name
            )
            self._nearby_dialer = NearbyDialer(
                self._settings,
                store,
                now_fn=self._now_fn,
                kill_switch=lambda: self._kill_switch_active,
            )
        return self._nearby_dialer

    @property
    def shop_finder(self) -> ShopFinder:
        if self._shop_finder is None:
            self._shop_finder = ShopFinder(
                api_key=self._settings.google_maps_api_key,
                radius_m=self._settings.nearby_radius_m,
                cache_path=self._settings.nearby_state_path / "places_cache.json",
            )
        return self._shop_finder

    def _require_live_code(self, live_code: str | None) -> None:
        expected = self._settings.live_access_code.strip()
        if not expected or not live_code or not secrets.compare_digest(live_code.strip(), expected):
            raise ApiError(
                403,
                "live_code_invalid",
                "Live access code required",
                "Provide a valid X-Live-Code header to start a live hunt.",
            )

    async def _search_nearby(
        self, location: NearbyLocationBody | None, area: str | None
    ) -> NearbySearch:
        try:
            if location is not None:
                return await self.shop_finder.search(lat=location.lat, lng=location.lng)
            return await self.shop_finder.search(query=area or "")
        except LocationNotFound as exc:
            raise ApiError(
                404,
                "location_not_found",
                "Place not found",
                "Try a nearby landmark, area or city, or press Use my location.",
            ) from exc
        except ShopSearchFailed as exc:
            raise ApiError(
                502,
                "map_unavailable",
                "Could not look up nearby pharmacies",
                "The map service did not answer. Please try again in a minute.",
            ) from exc

    async def locate(self, body: NearbyLocateBody, *, live_code: str | None) -> dict[str, Any]:
        """Where we would search and which shops would be called. Places no call.

        The user's own location (Use my location) wins over an area named in the request. If both
        are given and are different places, the reply asks the page to let the user choose. A ready
        reply carries a `plan_id`: the hunt dials only the shops of a plan the user confirmed.
        """
        if not self._settings.nearby_live_enabled:
            raise ApiError(404, "not_found", "nearby-live is off", "Set LIVE_NEARBY=true.")
        self._require_live_code(live_code)
        self._require_call_window()
        area = (body.area or "").strip() or None
        basis: Literal["gps", "area"]
        if body.location is None and area is None:
            raise ApiError(
                400, "location_missing", "Where should we look?",
                "Press Use my location, or say or type the area.",
            )  # fmt: skip
        if body.location is not None and (body.prefer == "gps" or area is None):
            found, basis = await self._search_nearby(body.location, None), "gps"
        elif body.location is None or body.prefer == "area":
            found, basis = await self._search_nearby(None, area), "area"
        else:
            gps = await self._search_nearby(body.location, None)
            try:
                named: NearbySearch | None = await self._search_nearby(None, area)
            except ApiError:
                named = None  # the named place cannot be found: the user's location stands
            if named is not None:
                apart = haversine_m(
                    gps.location.lat, gps.location.lng, named.location.lat, named.location.lng
                )
                if apart > max(NEARBY_CONFLICT_MIN_M, 2 * self._settings.nearby_radius_m):
                    return {
                        "status": "choose_location",
                        "gps": _place_view(gps.location),
                        "named": {**_place_view(named.location), "text": area},
                        "distance_km": round(apart / 1000, 1),
                    }
            found, basis = gps, "gps"
        return self._plan_view(found, basis)

    def _require_call_window(self) -> None:
        settings = self._settings
        if not settings.is_call_window_open(self._now_fn()):
            raise ApiError(
                423,
                "outside_call_window",
                "Outside calling hours",
                window_text(settings),
            )

    def _plan_view(self, found: NearbySearch, basis: Literal["gps", "area"]) -> dict[str, Any]:
        limit = min(NEARBY_MAX_SHOPS, self._settings.max_parallel_calls)
        picked = pick_shops(found.shops, self.nearby_dialer, limit=limit)
        language = call_language(self._settings, found.location.language)
        plan_id = ""
        unavailable: dict[str, str] | None = None
        if self.nearby_dialer.store.hunts_today() >= self._settings.nearby_max_hunts_per_day:
            picked = []  # the hunt would be refused: do not offer a list that cannot be called
        if picked:
            has_more = len(pick_shops(found.shops, self.nearby_dialer, limit=limit + 1)) > len(
                picked
            )
            plan_id = self._store_plan(
                _NearbyPlan(found.location, tuple(picked), basis, time.monotonic(), has_more)
            )
        else:
            unavailable = unavailable_reason(
                found.shops,
                self.nearby_dialer,
                self._settings,
                near=near_phrase(found.location.label),
            )
        return {
            "status": "ready",
            "plan_id": plan_id or None,
            "unavailable": unavailable,
            "basis": basis,
            **_place_view(found.location),
            "language": language,
            "source": self.shop_finder.source,
            "found": found.found_places,
            "callable": len(picked),
            "shops": [
                {
                    "name": shop.name,
                    "area": shop.area,
                    "distance_m": shop.distance_m,
                    "open_now": shop.open_now,
                    "phone_last4": shop.phone.e164[-4:],
                }
                for shop in picked
            ],
        }

    def _store_plan(self, plan: _NearbyPlan) -> str:
        now = time.monotonic()
        stale = [k for k, p in self._nearby_plans.items() if now - p.created > NEARBY_PLAN_TTL_S]
        for key in stale:
            del self._nearby_plans[key]
        while len(self._nearby_plans) >= NEARBY_MAX_PLANS:
            del self._nearby_plans[next(iter(self._nearby_plans))]
        plan_id = secrets.token_urlsafe(12)
        self._nearby_plans[plan_id] = plan
        return plan_id

    def _take_plan(self, plan_id: str) -> _NearbyPlan:
        plan = self._nearby_plans.pop(plan_id, None)
        if plan is None or time.monotonic() - plan.created > NEARBY_PLAN_TTL_S:
            raise ApiError(
                409,
                "confirmation_expired",
                "Please confirm the shops again",
                "That shop list is no longer valid. Look up the shops again and confirm them.",
            )
        return plan

    async def _create_nearby_live(
        self,
        body: CreateHuntBody,
        *,
        client_ip: str,
        idempotency_key: str | None,
        body_hash: str,
        live_code: str | None,
    ) -> dict[str, Any]:
        self._require_live_code(live_code)
        if not body.nearby_plan_id:
            # Nothing is dialled until the user saw the shop list and pressed "Call these N shops".
            raise ApiError(
                409,
                "confirmation_required",
                "Confirm the shops first",
                "Look up the shops with POST /api/nearby/locate, then confirm the list.",
            )
        settings = self._settings
        missing = [
            name
            for name, ok in (
                ("call_backend_keys_missing", settings.has_call_backend_keys),
                ("app_secret_missing", bool(settings.app_secret.strip())),
                ("public_base_url_missing", bool(settings.public_base_url.strip())),
            )
            if not ok
        ]
        if missing or self._kill_switch_active:
            raise ApiError(
                503,
                "live_unavailable",
                "Live calling is unavailable",
                "nearby-live needs the call backend credentials, APP_SECRET and PUBLIC_BASE_URL. "
                "Try the demo instead.",
            )
        self._require_call_window()
        dialer = self.nearby_dialer
        if dialer.store.hunts_today() >= settings.nearby_max_hunts_per_day:
            raise ApiError(
                429,
                "rate_limited",
                "Live calling limit reached",
                f"Today's limit of {settings.nearby_max_hunts_per_day} nearby hunts has been "
                "used. Try again tomorrow.",
                headers={"Retry-After": "3600"},
            )
        resolved = self._resolved_live(body, nearby=True)
        self._check_limits(client_ip)
        self._purge_expired_live()

        plan = self._take_plan(body.nearby_plan_id)
        area = (body.request or {}).get("area")
        limit = min(NEARBY_MAX_SHOPS, settings.max_parallel_calls)
        # Only shops from the confirmed list, re-checked: one called since then is skipped.
        shops = pick_shops(plan.shops, dialer, limit=limit)
        if not shops:
            raise ApiError(
                404,
                "no_shops_nearby",
                "No pharmacies to call nearby",
                "Every shop on this list has been called since you confirmed it. "
                "Look up the shops again.",
            )

        request = resolved
        if plan.basis == "gps" or not (isinstance(area, str) and area.strip()):
            # The user's own location wins. "Near Tirupati" -> "Tirupati": sentences add "near".
            request["area"] = (place_name(plan.location.label) or plan.location.label)[:120]
        dialer.store.record_hunt()

        clock = RealClock(speed=1.0)
        token = secrets.token_urlsafe(32)
        share_id = secrets.token_urlsafe(9)
        provider = self._provider_factory(settings) if self._provider_factory is not None else None
        run, orchestrator, workers = build_nearby_run(
            self._playbook,
            shops=shops,
            location=plan.location,
            request=request,
            settings=settings,
            clock=clock,
            dialer=dialer,
            now_fn=self._now_fn,
            new_id=_new_id,
            provider=provider,
            view_token_hash=_digest(token),
            share_id=share_id,
            client_ip_hash=_digest(client_ip),
            can_call_more=plan.has_more
            and dialer.store.hunts_today() < settings.nearby_max_hunts_per_day,
        )
        self._store(_Entry(run, orchestrator))
        self._shares[share_id] = run.id
        run.tasks.append(asyncio.create_task(self._launch(run, orchestrator, workers, clock)))

        response = {
            "hunt_id": run.id,
            "view_token": token,
            "share_id": share_id,
            "status": run.status,
            "stream_url": f"/api/hunts/{run.id}/events?token={token}",
        }
        if idempotency_key:
            self._idempotency[idempotency_key] = (body_hash, response)
        logger.info(
            "hunt {} created (mode=live, nearby=true, shops={}, language={}, source={})",
            run.id,
            len(shops),
            run.calls[0].language,
            self.shop_finder.source,
        )
        return response

    def _purge_expired_live(self) -> None:
        """Live transcripts stay in memory for the hunt and its replay only: 24 hours."""
        now = self._now_fn()
        for hunt_id, entry in list(self._entries.items()):
            run = entry.run
            if (
                run.mode == "live"
                and run.finished
                and (now - run.created_at).total_seconds() > (DAY_SECONDS)
            ):
                del self._entries[hunt_id]
                self._shares.pop(run.share_id, None)

    def _roll_live_day(self, now_ist: datetime) -> None:
        day_key = now_ist.date().isoformat()
        if self._live_day != day_key:
            self._live_day = day_key
            self._live_calls_today = 0
            self._live_shop_calls_today.clear()

    def _counters_for(self, shop_id: str, now_ist: datetime) -> DialCounters:
        self._roll_live_day(now_ist)
        return DialCounters(
            calls_today=self._live_calls_today,
            shop_calls_today=self._live_shop_calls_today.get(shop_id, 0),
            active_calls=self._active_live_calls,
            kill_switch_active=self._kill_switch_active,
        )

    def evaluate_hybrid_live(self) -> tuple[ShopRecord | None, str | None]:
        """Return (ShopRecord, None) when hybrid live calling is allowed right now."""
        if self._settings.app_mode != "live":
            return None, "app_mode_not_live"
        if not self._settings.live_dial_enabled:
            return None, "live_dial_disabled"
        shop_id = self._settings.live_shop_id.strip()
        if not shop_id:
            return None, "live_shop_id_missing"

        allowlist = load_allowlist_file(
            self._settings.allowlist_file,
            allow_non_indian_test_numbers=self._settings.allow_non_indian_test_numbers,
        )
        shop = allowlist.shops.get(shop_id)
        if shop is None:
            return None, "live_shop_not_in_allowlist"

        if self._settings.uses_sarvam_agent:
            if self._settings.missing_sarvam_va():
                return None, "sarvam_va_missing"
        else:
            if not self._settings.has_sarvam_key:
                return None, "sarvam_key_missing"
            if not self._settings.has_vobiz_keys:
                return None, "vobiz_keys_missing"
        if not self._settings.app_secret.strip():
            return None, "app_secret_missing"
        if not self._settings.public_base_url.strip():
            return None, "public_base_url_missing"

        language = shop.languages[0] if shop.languages else "hi-IN"
        try:
            if not self._settings.uses_sarvam_agent:  # the hosted agent has its own voices
                self._settings.tts_voice_for(language)
        except ValueError:
            return None, "tts_voice_missing"

        now_ist = self._now_fn().astimezone(ZoneInfo(self._settings.tz_name))
        counters = self._counters_for(shop.shop_id, now_ist)
        decision = can_dial(shop, now_ist, counters, self._settings)
        if not decision.allowed:
            return None, decision.reason
        return shop, None

    # -- creating --------------------------------------------------------------------------

    async def create(
        self,
        body: CreateHuntBody,
        *,
        client_ip: str,
        idempotency_key: str | None = None,
        live_code: str | None = None,
    ) -> dict[str, Any]:
        body_hash = _digest(json.dumps(body.model_dump(mode="json"), sort_keys=True))
        if idempotency_key:
            stored = self._idempotency.get(idempotency_key)
            if stored is not None:
                if stored[0] != body_hash:
                    raise ApiError(
                        409,
                        "idempotency_conflict",
                        "Idempotency key already used",
                        "The same Idempotency-Key was sent with a different request body.",
                    )
                return stored[1]

        if body.playbook != self._playbook.id:
            raise ApiError(400, "invalid_request", "Unknown playbook", body.playbook)

        self._check_restricted_medicine(body.request)

        if body.mode != "demo" and body.scenario == "provider_down":
            raise ApiError(400, "invalid_request", "This scenario is demo only.")

        if body.mode == "live" and self._settings.nearby_live_enabled:
            return await self._create_nearby_live(
                body,
                client_ip=client_ip,
                idempotency_key=idempotency_key,
                body_hash=body_hash,
                live_code=live_code,
            )
        if body.mode == "live":
            return await self._create_hybrid_live(
                body,
                client_ip=client_ip,
                idempotency_key=idempotency_key,
                body_hash=body_hash,
                live_code=live_code,
            )

        scenario_id = self._pick_scenario(body)
        self._check_limits(client_ip)

        speed = body.speed or self._settings.demo_speed
        clock = RealClock(speed=speed)
        token = secrets.token_urlsafe(32)
        share_id = secrets.token_urlsafe(9)
        run, orchestrator, workers = build_demo_run(
            self._playbook,
            scenario_id,
            clock=clock,
            verifier_provider=self._settings.verifier_provider,
            hunt_max_duration_s=self._settings.hunt_max_duration_s,
            view_token_hash=_digest(token),
            share_id=share_id,
            client_ip_hash=_digest(client_ip),
        )
        self._store(_Entry(run, orchestrator))
        self._shares[share_id] = run.id
        run.tasks.append(asyncio.create_task(self._launch(run, orchestrator, workers, clock)))

        response = {
            "hunt_id": run.id,
            "view_token": token,
            "share_id": share_id,
            "status": run.status,
            "stream_url": f"/api/hunts/{run.id}/events?token={token}",
        }
        if idempotency_key:
            self._idempotency[idempotency_key] = (body_hash, response)
        logger.info("hunt {} created (mode=demo, scenario={})", run.id, scenario_id)
        return response

    async def _create_hybrid_live(
        self,
        body: CreateHuntBody,
        *,
        client_ip: str,
        idempotency_key: str | None,
        body_hash: str,
        live_code: str | None,
    ) -> dict[str, Any]:
        expected_code = self._settings.live_access_code.strip()
        if expected_code and (
            not live_code or not secrets.compare_digest(live_code.strip(), expected_code)
        ):
            raise ApiError(
                403,
                "live_code_invalid",
                "Live access code required",
                "Provide a valid X-Live-Code header to start a live hunt.",
            )

        shop, refusal = self.evaluate_hybrid_live()
        if shop is None:
            if refusal == "outside_call_window":
                raise ApiError(
                    423,
                    "outside_call_window",
                    "Outside calling hours",
                    f"Live calls are allowed only between {self._settings.call_window_start} "
                    f"and {self._settings.call_window_end} ({self._settings.tz_name}).",
                )
            if refusal in (
                "daily_call_cap_reached",
                "shop_daily_cap_reached",
                "max_concurrent_calls_reached",
            ):
                raise ApiError(
                    429,
                    "rate_limited",
                    "Live calling limit reached",
                    f"Live call blocked by safety cap ({refusal}).",
                    headers={"Retry-After": "60"},
                )
            raise ApiError(
                503,
                "live_unavailable",
                "Live calling is unavailable",
                "Live calls need APP_MODE=live, LIVE_DIAL_ENABLED=true, LIVE_SHOP_ID in "
                "data/allowlist.csv, Sarvam and Vobiz credentials, and an open call window. "
                "Try the demo instead.",
            )

        scenario_id = body.scenario or self._infer_hybrid_scenario(body)
        if scenario_id != HYBRID_SCENARIO_ID:
            raise ApiError(
                400,
                "invalid_request",
                "Unsupported hybrid live scenario",
                f"Hybrid live mode supports only scenario={HYBRID_SCENARIO_ID}.",
            )

        resolved = self._resolved_live(body, nearby=False)
        self._check_limits(client_ip)

        now_ist = self._now_fn().astimezone(ZoneInfo(self._settings.tz_name))
        pre_reserve_counters = self._counters_for(shop.shop_id, now_ist)
        self._live_calls_today += 1
        self._live_shop_calls_today[shop.shop_id] = (
            self._live_shop_calls_today.get(shop.shop_id, 0) + 1
        )
        self._active_live_calls += 1

        released = False

        def _release_active() -> None:
            nonlocal released
            if not released:
                released = True
                self._active_live_calls = max(0, self._active_live_calls - 1)

        clock = RealClock(speed=1.0)
        token = secrets.token_urlsafe(32)
        share_id = secrets.token_urlsafe(9)
        provider = (
            self._provider_factory(self._settings) if self._provider_factory is not None else None
        )
        try:
            run, orchestrator, workers = build_hybrid_run(
                self._playbook,
                live_shop=shop,
                settings=self._settings,
                request=resolved,
                clock=clock,
                dial_counters=pre_reserve_counters,
                now_fn=self._now_fn,
                provider=provider,
                on_live_finished=_release_active,
                scenario_id=scenario_id,
                view_token_hash=_digest(token),
                share_id=share_id,
                client_ip_hash=_digest(client_ip),
            )
        except Exception:
            _release_active()
            raise

        self._store(_Entry(run, orchestrator))
        self._shares[share_id] = run.id
        run.tasks.append(asyncio.create_task(self._launch(run, orchestrator, workers, clock)))

        response = {
            "hunt_id": run.id,
            "view_token": token,
            "share_id": share_id,
            "status": run.status,
            "stream_url": f"/api/hunts/{run.id}/events?token={token}",
        }
        if idempotency_key:
            self._idempotency[idempotency_key] = (body_hash, response)
        logger.info(
            "hunt {} created (mode=live, hybrid=true, scenario={}, live_shop_id={})",
            run.id,
            scenario_id,
            shop.shop_id,
        )
        return response

    def _resolved_live(self, body: CreateHuntBody, *, nearby: bool) -> dict[str, Any]:
        """Never a demo default: medicine, strength, unit and name come from this request and
        the catalogue; an incomplete or inconsistent request is refused before any dial."""
        return resolve_live_request(
            body.request,
            self._playbook,
            require_area=not nearby,  # nearby takes the place from the confirmed list
            units=frozenset(str(u) for u in self._playbook.lexicon.get("units", {})),
            restricted_match=self._restricted_match,
        )

    def _restricted_match(self, text: str) -> Any:
        if self._intake_parser is None:
            self._intake_parser = IntakeParser.from_playbook(self._playbook)
        return self._intake_parser.restricted_match(text)

    def _check_restricted_medicine(self, request: Mapping[str, Any] | None) -> None:
        if not isinstance(request, Mapping):
            return
        med = request.get("medicine")
        if not isinstance(med, Mapping):
            return
        med_id = med.get("medicine_id")
        if isinstance(med_id, str):
            entry = self._playbook.medicines.get(med_id)
            if entry and entry.get("restricted"):
                raise ApiError(
                    422,
                    "restricted_medicine",
                    "Cannot search for this medicine",
                    "This medicine is restricted. Please ask the hospital pharmacy.",
                )

    def _infer_hybrid_scenario(self, body: CreateHuntBody) -> str:
        medicine = ((body.request or {}).get("medicine") or {}).get("medicine_id")
        if medicine:
            for scenario_id, data in self._playbook.scenarios.items():
                if data["request"]["medicine"].get("medicine_id") == medicine:
                    return scenario_id
        return HYBRID_SCENARIO_ID

    def _pick_scenario(self, body: CreateHuntBody) -> str:
        scenarios = self._playbook.scenarios
        if body.scenario:
            if body.scenario not in scenarios:
                raise ApiError(
                    400, "invalid_request", "Unknown demo scenario", f"scenario={body.scenario}"
                )
            return body.scenario
        medicine = ((body.request or {}).get("medicine") or {}).get("medicine_id")
        for scenario_id, data in scenarios.items():
            if data["request"]["medicine"].get("medicine_id") == medicine:
                return scenario_id
        raise ApiError(
            400,
            "invalid_request",
            "Demo scenario required",
            "Demo mode replays a scripted scenario; send `scenario` "
            f"(one of: {', '.join(scenarios)}).",
        )

    def _check_limits(self, client_ip: str) -> None:
        now = time.time()
        hits = [t for t in self._ip_hits.get(client_ip, []) if now - t < DAY_SECONDS]
        if len(hits) >= self._settings.max_hunts_per_ip_per_day:
            retry = max(1, int(DAY_SECONDS - (now - min(hits))))
            raise ApiError(
                429,
                "rate_limited",
                "Too many searches today",
                "This address has reached its daily limit.",
                headers={"Retry-After": str(retry)},
            )
        active = sum(1 for e in self._entries.values() if not e.run.finished)
        if active >= MAX_ACTIVE_HUNTS:
            raise ApiError(
                429,
                "rate_limited",
                "Busy right now",
                "Too many searches are running. Please try again in a minute.",
                headers={"Retry-After": "30"},
            )
        hits.append(now)
        self._ip_hits[client_ip] = hits

    def _store(self, entry: _Entry) -> None:
        self._entries[entry.run.id] = entry
        if len(self._entries) <= MAX_STORED_HUNTS:
            return
        for hunt_id, candidate in list(self._entries.items()):
            if candidate.run.finished and len(self._entries) > MAX_STORED_HUNTS:
                del self._entries[hunt_id]
                self._shares.pop(candidate.run.share_id, None)

    async def _launch(
        self,
        run: HuntRun,
        orchestrator: HuntOrchestrator,
        workers: list[CallWorker],
        clock: RealClock,
    ) -> None:
        """Give the browser a moment to open the event stream, then start the clock."""
        await asyncio.sleep(self._settings.demo_start_delay_s)
        clock.restart()
        await orchestrator.start(workers)
        run.initial_snapshot = copy.deepcopy(run.snapshot())

    # -- reading ---------------------------------------------------------------------------

    def _entry(self, hunt_id: str) -> _Entry:
        entry = self._entries.get(hunt_id)
        if entry is None:
            raise ApiError(404, "not_found", "Hunt not found", hunt_id)
        return entry

    def get(self, hunt_id: str, token: str | None) -> HuntRun:
        entry = self._entry(hunt_id)
        if not token or not secrets.compare_digest(_digest(token), entry.run.view_token_hash):
            raise ApiError(401, "unauthorized", "Invalid or missing token")
        return entry.run

    async def cancel(self, hunt_id: str, token: str | None) -> None:
        run = self.get(hunt_id, token)
        await self._entries[run.id].orchestrator.cancel()

    def share(self, share_id: str) -> dict[str, Any]:
        self._purge_expired_live()
        hunt_id = self._shares.get(share_id)
        entry = self._entries.get(hunt_id or "")
        initial = entry.run.initial_snapshot if entry is not None else None
        if entry is None or initial is None:
            raise ApiError(404, "not_found", "Replay not found", share_id)
        run = entry.run
        snapshot = copy.deepcopy(initial)
        events = copy.deepcopy(run.events)
        _redact_name(snapshot["hunt"]["request"])
        for event in events:
            data = event.get("data", {})
            if isinstance(data.get("hunt"), dict):
                _redact_name(data["hunt"]["request"])
        _drop_contact_phones(snapshot)
        _drop_contact_phones(events)
        snapshot, events = public_replay(snapshot, events)
        return {"snapshot": snapshot, "events": events, "recorded_at": iso(run.created_at)}

    def now(self) -> datetime:
        return self._now_fn()

    async def shutdown(self) -> None:
        for entry in self._entries.values():
            for task in entry.run.tasks:
                task.cancel()
        await asyncio.gather(
            *(task for e in self._entries.values() for task in e.run.tasks),
            return_exceptions=True,
        )


# A public replay shares approved summary fields only: statuses, numbers and the decision. Words
# said on a call (captions, quotes, free-text notes) and the user's own phrases never leave.
_RESULT_TEXT_FIELDS: Final = (
    "hold_until_text",
    "alternative_shop",
    "substitute_offered",
    "restock_eta_text",
    "notes",
)


def _public_result(result: Any) -> None:
    if isinstance(result, dict):
        for field in _RESULT_TEXT_FIELDS:
            if field in result:
                result[field] = None


def _public_verification(verification: Any) -> None:
    if isinstance(verification, dict):
        verification["evidence"] = []


def _public_call(call: dict[str, Any]) -> None:
    call["captions"] = []
    _public_result(call.get("result"))
    _public_verification(call.get("verification"))


def _public_hunt(hunt: dict[str, Any]) -> None:
    request = hunt.get("request")
    if isinstance(request, dict) and isinstance(request.get("needed_by"), dict):
        request["needed_by"]["text"] = None
    summary = hunt.get("summary")
    if isinstance(summary, dict):
        summary["spoken"] = None


def public_replay(
    snapshot: dict[str, Any], events: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Strip a shared replay down to approved summary fields (no caption text, no quotes)."""
    if isinstance(snapshot.get("hunt"), dict):
        _public_hunt(snapshot["hunt"])
    for call in snapshot.get("calls", []):
        if isinstance(call, dict):
            _public_call(call)
    kept: list[dict[str, Any]] = []
    for event in events:
        kind = event.get("type")
        data = event.get("data")
        if kind == "call.caption" or not isinstance(data, dict):
            continue  # what was said on a call is not shared
        if isinstance(data.get("hunt"), dict):
            _public_hunt(data["hunt"])
        for call in data.get("calls", []) if isinstance(data.get("calls"), list) else []:
            if isinstance(call, dict):
                _public_call(call)
        if kind == "call.result":
            _public_result(data.get("result"))
            _public_verification(data.get("verification"))
        if kind == "hunt.updated" and isinstance(data.get("summary"), dict):
            data["summary"]["spoken"] = None
        if kind == "notify.updated":
            data["message"] = None
        kept.append(event)
    return snapshot, kept


def _drop_contact_phones(value: Any) -> None:
    """Shared replays never carry a shop's number."""
    if isinstance(value, dict):
        value.pop("contact_phone", None)
        for item in value.values():
            _drop_contact_phones(item)
    elif isinstance(value, list):
        for item in value:
            _drop_contact_phones(item)


def _redact_name(request: dict[str, Any]) -> None:
    name = str(request.get("requester_first_name") or "")
    if name:
        request["requester_first_name"] = f"{name[0]}."


def _place_view(location: ResolvedLocation) -> dict[str, Any]:
    return {
        "label": location.label,
        "name": place_name(location.label),
        "city": location.city,
        "state": location.state,
    }
