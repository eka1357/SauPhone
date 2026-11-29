"""Hunt manager: creates hunts, keeps them in memory, enforces limits (API_CONTRACT.md section 3).

Demo hunts replay a scripted scenario through the same orchestrator, verification rules and early
stop a live hunt uses (ARCHITECTURE.md section 5.4), so demo mode is also the main integration test.
Live hunts need Sarvam and Vobiz credentials and go through the dial guard; until those are
configured the manager answers `503 live_unavailable`.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field
from ulid import ULID

from app.api.errors import ApiError
from app.core.clock import Clock, RealClock
from app.core.hunt import CallState, HuntRun, iso
from app.core.orchestrator import HuntOrchestrator
from app.core.playbook import Playbook
from app.core.render import Renderer
from app.settings import Settings
from app.workers.base import CallWorker
from app.workers.demo import DemoCallWorker

MAX_STORED_HUNTS = 200
MAX_ACTIVE_HUNTS = 30
DAY_SECONDS = 24 * 3600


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


def _new_id() -> str:
    return str(ULID())


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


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


class HuntManager:
    """Owns every hunt in memory and the limits around creating them."""

    def __init__(self, settings: Settings, playbook: Playbook) -> None:
        self._settings = settings
        self._playbook = playbook
        self._entries: dict[str, _Entry] = {}
        self._shares: dict[str, str] = {}
        self._idempotency: dict[str, tuple[str, dict[str, Any]]] = {}
        self._ip_hits: dict[str, list[float]] = {}

    # -- creating --------------------------------------------------------------------------

    async def create(
        self,
        body: CreateHuntBody,
        *,
        client_ip: str,
        idempotency_key: str | None = None,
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
        if body.mode == "live":
            raise ApiError(
                503,
                "live_unavailable",
                "Live calling is unavailable",
                "Live calls need Sarvam and Vobiz credentials, an allowlisted number and "
                "APP_MODE=live. Try the demo instead.",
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
        return {"snapshot": snapshot, "events": events, "recorded_at": iso(run.created_at)}

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def shutdown(self) -> None:
        for entry in self._entries.values():
            for task in entry.run.tasks:
                task.cancel()
        await asyncio.gather(
            *(task for e in self._entries.values() for task in e.run.tasks),
            return_exceptions=True,
        )


def _redact_name(request: dict[str, Any]) -> None:
    name = str(request.get("requester_first_name") or "")
    if name:
        request["requester_first_name"] = f"{name[0]}."
