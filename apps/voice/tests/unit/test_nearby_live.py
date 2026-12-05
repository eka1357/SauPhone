"""nearby-live hunts end to end with fakes: no network, no real phone (ADR-020).

Covers: mode switch and precedence, access code, consent outcomes on tiles, the do-not-call list,
one call per shop per day, hunts per day, the call window, holds off (AVAILABLE + early stop),
holds on, concurrency, schema validity of every event, and share redaction.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import jsonschema
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.states import CALL_AVAILABLE, CALL_NO_ANSWER, CALL_STOPPED, HUNT_FOUND
from app.main import create_app
from app.services.hunts import HuntManager
from app.services.nearby_store import NearbyStore
from app.services.shop_finder import (
    NearbySearch,
    RawPlace,
    ResolvedLocation,
    ShopFinder,
    near_phrase,
    place_name,
    select_shops,
)
from app.settings import REPO_ROOT, Settings
from app.voice.pipeline import CallMetricsReport
from app.workers.live import clear_live_workers, get_live_worker

IST = ZoneInfo("Asia/Kolkata")
OPEN = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
CLOSED = datetime(2026, 12, 5, 22, 0, tzinfo=IST)
CODE = "finale-code"
TIRUPATI = (13.6288, 79.4192)

PLACES = [
    RawPlace("a", "Lakshmi Medicals - Best prices", "Gandhi Road, Tirupati, Andhra Pradesh 517501",
             13.6298, 79.4192, ("+91 98480 11111",), True, "google"),
    RawPlace("b", "Sri Venkateswara Medicals", "Tilak Road, Tirupati, Andhra Pradesh 517501",
             13.6308, 79.4192, ("0877 222 3344",), True, "google"),
    RawPlace("c", "Balaji Chemist", "Car Street, Tirupati, Andhra Pradesh 517501",
             13.6318, 79.4192, ("+91 99000 22222",), True, "google"),
    RawPlace("d", "Far Away Pharma", "Ahmedabad", 13.6328, 79.4192, ("079 2658 1234",), True,
             "google"),
    RawPlace("e", "Apollo Pharmacy", "Bazaar Street, Tirupati, Andhra Pradesh 517501",
             13.6338, 79.4192, ("+91 97000 33333",), True, "google"),
]  # fmt: skip
NUMBERS = {"+919848011111", "+918772223344", "+919900022222", "+919700033333"}


class _StubFinder(ShopFinder):
    def __init__(self, tmp_path: Path) -> None:
        super().__init__(api_key="", radius_m=2000, cache_path=tmp_path / "cache.json")
        self.searches = 0

    async def search(
        self, *, lat: float | None = None, lng: float | None = None, query: str | None = None
    ) -> NearbySearch:
        del lat, lng
        self.searches += 1
        if query and "ameerpet" in query.lower():
            # Somewhere else entirely (Hyderabad): the page must ask before searching there.
            far = ResolvedLocation(
                lat=17.4375, lng=78.4483, label="Ameerpet, Hyderabad", city="Hyderabad",
                state="Telangana", std_code="040", language="te-IN",
            )  # fmt: skip
            return NearbySearch(location=far, shops=[], found_places=0)
        location = ResolvedLocation(
            lat=TIRUPATI[0],
            lng=TIRUPATI[1],
            label="Near Tirupati",
            city="Tirupati",
            state="Andhra Pradesh",
            std_code="0877",
            language="te-IN",
        )
        shops = select_shops(
            PLACES, origin_lat=TIRUPATI[0], origin_lng=TIRUPATI[1], local_std="0877",
            city="Tirupati",
        )  # fmt: skip
        return NearbySearch(location=location, shops=shops, found_places=len(PLACES))


class _FakeProvider:
    def __init__(self) -> None:
        self.placed: list[tuple[str, str]] = []
        self.cancelled: list[str] = []
        self.hung_up: list[str] = []

    async def place_call(self, call_id: str, to_e164: str) -> str:
        self.placed.append((call_id, to_e164))
        return f"vobiz-{call_id}"

    async def cancel_call(self, call_uuid: str) -> None:
        self.cancelled.append(call_uuid)

    async def hangup_call(self, call_uuid: str) -> None:
        self.hung_up.append(call_uuid)


class _Ws:
    async def close(self, code: int = 1000, reason: str = "") -> None:
        del code, reason


START = {"stream_id": "s-1", "call_id": "vobiz-x", "encoding": "audio/x-mulaw"}


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_mode": "live",
        "live_dial_enabled": True,
        "live_nearby": True,
        "live_shop_id": "vol-01",  # must be ignored: nearby-live takes precedence
        "live_access_code": CODE,
        "app_secret": "secret",
        "public_base_url": "https://nearby-test.trycloudflare.com",
        "vobiz_auth_id": "MA_TEST",
        "vobiz_auth_token": "token",
        "vobiz_from_number": "+918064264631",
        "sarvam_api_key": "fake",
        "sarvam_tts_voice": "en_voice",
        "sarvam_tts_voice_hi": "hi_voice",
        "sarvam_tts_voice_te": "te_voice",
        "allowlist_path": str(tmp_path / "missing_allowlist.csv"),
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'n.db').as_posix()}",
        "nearby_state_dir": str(tmp_path / "runtime"),
        "demo_start_delay_s": 0.01,
        "dial_interval_ms": 0,
        "max_concurrent_calls": 8,
        "call_ring_timeout_s": 5,
        "call_max_duration_s": 30,
    }
    base.update(overrides)
    return Settings(**base)


def _manager(
    settings: Settings, tmp_path: Path, provider: _FakeProvider, now: datetime = OPEN
) -> HuntManager:
    app_playbook = create_app(settings).state.playbook
    return HuntManager(
        settings,
        app_playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: now,
        shop_finder=_StubFinder(tmp_path),
        nearby_store=NearbyStore(settings.nearby_state_path, now=lambda: now),
    )


def _request() -> dict[str, Any]:
    return {
        "medicine": {"query": "cisplatin 50 mg", "medicine_id": "cisplatin",
                     "display": "Cisplatin", "strength": "50 mg", "form": "injection"},
        "quantity": 2,
        "unit": "vial",
        "needed_by": {"text": "aaj", "at": None},
        "requester_first_name": "Ananya",
        "language": "en-IN",
    }  # fmt: skip


def _body(**extra: Any) -> dict[str, Any]:
    return {
        "playbook": "medicine_hunt",
        "mode": "live",
        "request": _request(),
        "location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]},
        **extra,
    }


async def _plan(http: AsyncClient, **body: Any) -> str:
    """The shop list the page shows; its plan_id is sent when the user confirms it."""
    resp = await http.post(
        "/api/nearby/locate",
        json=body or {"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}},
        headers={"X-Live-Code": CODE},
    )
    assert resp.status_code == 200, resp.text
    plan_id = resp.json()["plan_id"]
    assert plan_id
    return str(plan_id)


async def _confirmed(http: AsyncClient, **extra: Any) -> dict[str, Any]:
    return _body(nearby_plan_id=await _plan(http), **extra)


async def _until(check: Callable[[], bool], timeout: float = 3.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


Runner = Callable[..., Awaitable[CallMetricsReport]]


def _scripted(
    lines: list[tuple[str, str]], end_reason: str, record: dict[str, Any] | None = None
) -> Runner:
    async def _run(ws: Any, **kwargs: Any) -> CallMetricsReport:
        del ws
        for speaker, text in lines:
            await kwargs["on_caption"](speaker, text)
        if record is not None:
            await kwargs["on_record"](record)
        return CallMetricsReport(call_id=kwargs["call_id"], end_reason=end_reason)

    return _run


READBACK = "Cisplatin 50 mg, 2 vials available, 420 rupees each. Is that right?"
AVAILABLE_RECORD = {
    "in_stock": "yes",
    "quantity_available": 2,
    "unit": "vial",
    "price_inr": 420,
    "price_basis": "per_unit",
    "hold_agreed": "no",
    "hold_quantity": 0,
    "readback_text": READBACK,
    "readback_confirmed": True,
}


@pytest.fixture(autouse=True)
def _clean_workers() -> None:
    clear_live_workers()


async def test_config_shows_nearby_mode_and_precedence_over_live_shop_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        cfg = (await http.get("/api/config")).json()
    assert cfg["live_mode"] == "nearby"
    assert cfg["nearby_live"] is True
    assert cfg["hybrid_live"] is False
    assert cfg["allow_holds"] is False
    assert settings.live_reasons(allowlist_count=0) == []


def test_settings_require_access_code_in_nearby_mode(tmp_path: Path) -> None:
    settings = _settings(tmp_path, live_access_code="")
    assert "LIVE_ACCESS_CODE is missing" in settings.live_reasons(allowlist_count=0)
    with pytest.raises(Exception, match="LIVE_ACCESS_CODE"):
        settings.validate_startup(allowlist_count=0)
    demo = Settings(_env_file=None, live_nearby=True)  # type: ignore[call-arg]
    assert demo.nearby_live_enabled is False


async def test_access_code_required(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    app.state.hunts = _manager(settings, tmp_path, _FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        missing = await http.post("/api/hunts", json=_body())
        wrong = await http.post("/api/hunts", json=_body(), headers={"X-Live-Code": "nope"})
        locate = await http.post("/api/nearby/locate", json={"area": "Tirupati"})
    assert missing.status_code == wrong.status_code == locate.status_code == 403
    assert missing.json()["code"] == "live_code_invalid"


async def test_locate_preview_lists_callable_shops(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    app.state.hunts = _manager(settings, tmp_path, _FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        resp = await http.post(
            "/api/nearby/locate", json={"area": "Tirupati"}, headers={"X-Live-Code": CODE}
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["label"] == "Near Tirupati"
    assert data["language"] == "te-IN"
    assert data["callable"] == 4  # the Ahmedabad 079 landline is dropped
    assert data["shops"][0]["name"] == "Lakshmi Medicals"
    # The list the user confirms shows the last 4 digits of each number, never the whole number.
    assert [shop["phone_last4"] for shop in data["shops"]] == ["1111", "3344", "2222", "3333"]
    assert "+91" not in json.dumps(data) and "9848011111" not in json.dumps(data)
    assert data["status"] == "ready" and data["basis"] == "area" and data["plan_id"]


async def test_nearby_hunt_consent_decline_available_early_stop_and_schema(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    schema = json.loads((REPO_ROOT / "packages" / "contracts" / "events.schema.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        created = await http.post(
            "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
        )
        assert created.status_code == 201, created.text
        hunt = created.json()
        run = manager.get(hunt["hunt_id"], hunt["view_token"])
        await _until(lambda: len(provider.placed) == 4)

        # Every tile is a real call: cleaned name, short address, distance, the shop's number.
        assert len(run.calls) == 4
        assert {number for _, number in provider.placed} == NUMBERS
        first = run.calls[0]
        assert first.worker == "live" and first.language == "te-IN"
        assert first.shop["name"] == "Lakshmi Medicals"
        assert first.shop["is_demo"] is False
        assert first.shop["distance_m"] > 0
        assert first.shop["contact_phone"] == "+919848011111"
        assert run.calls[-1].shop["name"] == "Apollo Pharmacy"  # chains after independents

        declined, available, talking = run.calls[0], run.calls[1], run.calls[2]

        worker = get_live_worker(declined.id)
        assert worker is not None
        assert worker.context is not None and worker.context.consent_required
        assert worker.context.allow_holds is False
        await worker.on_media_start(
            _Ws(), START, run_live_call_fn=_scripted([("user", "వద్దు")], "declined")
        )
        await _until(lambda: declined.terminal)
        assert declined.status == CALL_NO_ANSWER and declined.end_reason == "declined"
        assert manager.nearby_dialer.store.is_do_not_call("+919848011111")

        # A third call is mid-conversation when the second shop confirms availability.
        talking_worker = get_live_worker(talking.id)
        assert talking_worker is not None

        async def _until_stopped(ws: Any, **kwargs: Any) -> CallMetricsReport:
            del ws
            await kwargs["stop_event"].wait()
            return CallMetricsReport(call_id=kwargs["call_id"], end_reason="early_stop")

        talking_task = asyncio.create_task(
            talking_worker.on_media_start(_Ws(), START, run_live_call_fn=_until_stopped)
        )
        await _until(lambda: talking.status == "talking")

        available_worker = get_live_worker(available.id)
        assert available_worker is not None
        await available_worker.on_media_start(
            _Ws(),
            START,
            run_live_call_fn=_scripted(
                [("agent", READBACK), ("user", "అవును, సరే")], "done", AVAILABLE_RECORD
            ),
        )
        await _until(lambda: available.terminal)
        assert available.status == CALL_AVAILABLE
        assert available.verification is not None
        assert available.verification["verifier"]["provider"] == "none"
        await talking_task
        await _until(lambda: run.finished)

        assert run.status == HUNT_FOUND
        assert run.winner_call_id == available.id
        assert talking.status == CALL_STOPPED and talking.end_reason == "early_stop"
        assert run.calls[3].status == CALL_STOPPED  # the queued chain was stopped too
        spoken = (run.summary or {})["spoken"]
        assert "420" in spoken["text"]
        assert "Sri Venkateswara Medicals" in spoken["text"]

        validator.validate(run.snapshot_event(OPEN))
        for event in run.events:
            validator.validate(event)

        shared = await http.get(f"/api/share/{hunt['share_id']}")
        assert shared.status_code == 200
        assert "contact_phone" not in shared.text
        assert "+91" not in shared.text

    await manager.shutdown()


async def test_do_not_call_and_one_call_per_shop_survive_a_restart(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    manager = _manager(settings, tmp_path, provider)
    app = create_app(settings)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        stale_plan = await _plan(http)  # confirmed list kept aside: its shops get called below
        created = await http.post(
            "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
        )
        assert created.status_code == 201
        await _until(lambda: len(provider.placed) == 4)
        # Even a confirmed list never re-calls a number that was called today.
        stale = await http.post(
            "/api/hunts", json=_body(nearby_plan_id=stale_plan), headers={"X-Live-Code": CODE}
        )
    assert stale.status_code == 404
    assert stale.json()["code"] == "no_shops_nearby"
    assert len(provider.placed) == 4
    await manager.shutdown()

    # Restart: a new manager and store over the same data/runtime directory.
    restarted = _manager(settings, tmp_path, _FakeProvider())
    app.state.hunts = restarted
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        again = await http.post(
            "/api/nearby/locate",
            json={"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}},
            headers={"X-Live-Code": CODE},
        )
    assert again.status_code == 200
    assert again.json()["callable"] == 0 and again.json()["plan_id"] is None
    store = restarted.nearby_dialer.store
    assert store.calls_today() == 4 and store.hunts_today() == 1


async def test_hunts_per_day_cap_and_call_window(tmp_path: Path) -> None:
    settings = _settings(tmp_path, nearby_max_hunts_per_day=1)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        first_body, second_body = await _confirmed(http), await _confirmed(http)
        first = await http.post("/api/hunts", json=first_body, headers={"X-Live-Code": CODE})
        second = await http.post("/api/hunts", json=second_body, headers={"X-Live-Code": CODE})
    assert first.status_code == 201
    assert second.status_code == 429
    await manager.shutdown()

    late_settings = _settings(tmp_path / "late")
    late_app = create_app(late_settings)
    late_app.state.hunts = _manager(late_settings, tmp_path, _FakeProvider(), now=CLOSED)
    async with AsyncClient(transport=ASGITransport(app=late_app), base_url="http://t") as http:
        late_search = await http.post(
            "/api/nearby/locate", json={"area": "Tirupati"}, headers={"X-Live-Code": CODE}
        )
        late = await http.post(
            "/api/hunts", json=_body(nearby_plan_id="any"), headers={"X-Live-Code": CODE}
        )
    assert late_search.status_code == late.status_code == 423
    assert late_search.json()["code"] == "outside_call_window"


async def test_concurrency_never_exceeds_max_concurrent_calls(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_concurrent_calls=2)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        created = (
            await http.post(
                "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
            )
        ).json()
    run = manager.get(created["hunt_id"], created["view_token"])
    await _until(lambda: len(provider.placed) == 2)
    await asyncio.sleep(0.4)
    assert len(provider.placed) == 2
    assert manager.nearby_dialer.active_calls == 2

    first = get_live_worker(run.calls[0].id)
    assert first is not None
    await first.on_media_start(_Ws(), START, run_live_call_fn=_scripted([], "no_consent"))
    await _until(lambda: len(provider.placed) == 3)
    await _until(lambda: run.calls[0].terminal)
    assert run.calls[0].end_reason == "no_consent"
    assert not manager.nearby_dialer.store.is_do_not_call(provider.placed[0][1])
    await manager.shutdown()


async def test_holds_on_keeps_the_hold_flow(tmp_path: Path) -> None:
    settings = _settings(tmp_path, allow_holds=True)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        created = (
            await http.post(
                "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
            )
        ).json()
    run = manager.get(created["hunt_id"], created["view_token"])
    await _until(lambda: len(provider.placed) == 4)
    worker = get_live_worker(run.calls[1].id)
    assert worker is not None and worker.context is not None
    assert worker.context.allow_holds is True and worker.context.consent_required is True

    # Holds on: availability without a hold does not stop the hunt early.
    await worker.on_media_start(
        _Ws(),
        START,
        run_live_call_fn=_scripted(
            [("agent", READBACK), ("user", "అవును")], "done", AVAILABLE_RECORD
        ),
    )
    await _until(lambda: run.calls[1].terminal)
    assert run.calls[1].status == CALL_AVAILABLE
    assert not run.terminal
    await manager.shutdown()


async def test_automated_line_is_hung_up_without_do_not_call(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        created = (
            await http.post(
                "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
            )
        ).json()
    run = manager.get(created["hunt_id"], created["view_token"])
    await _until(lambda: len(provider.placed) == 4)
    worker = get_live_worker(run.calls[0].id)
    assert worker is not None
    await worker.on_media_start(
        _Ws(), START, run_live_call_fn=_scripted([("user", "Press 1")], "automated_line")
    )
    await _until(lambda: run.calls[0].terminal)
    assert run.calls[0].status == CALL_NO_ANSWER
    assert run.calls[0].end_reason == "automated_line"
    assert not manager.nearby_dialer.store.is_do_not_call("+919848011111")
    await manager.shutdown()


# ---------------------------------------------------------------------------------------------
# INV-3: transcript evidence only for an affirmed read-back with matching numbers and a price


def _captions(reply: str, readback: str = READBACK) -> list[dict[str, Any]]:
    return [{"speaker": "agent", "text": readback}, {"speaker": "shop", "text": reply}]


@pytest.mark.parametrize(
    ("record_overrides", "reply", "proved"),
    [
        ({}, "yes, correct", True),
        ({}, "అవును", True),
        ({}, "no, it is 450", False),
        ({}, "haan, par 450 ka hai", False),
        ({}, "hmm", False),
        ({"price_inr": 450}, "yes", False),  # the record does not match the read-back
        ({"price_inr": None}, "yes", False),  # no price, no AVAILABLE
        ({"in_stock": "no"}, "yes", False),
    ],
)
def test_transcript_evidence_needs_an_affirmed_matching_readback(
    record_overrides: dict[str, Any], reply: str, proved: bool
) -> None:
    from app.core.transcript_evidence import transcript_evidence
    from app.core.verify_rules import decide

    record = {**AVAILABLE_RECORD, **record_overrides}
    captions = _captions(reply)
    evidence = transcript_evidence(record, captions)
    assert (evidence is not None) is proved
    decision = decide(record, captions, evidence, verifier_provider="none")["decision"]
    if proved:
        assert decision == "available"
    else:
        assert decision != "available" or record.get("in_stock") == "no"
        assert decision != "confirmed"


async def test_nothing_is_dialled_before_the_user_confirms_the_shop_list(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    headers = {"X-Live-Code": CODE}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        plan_id = await _plan(http)  # the search shows the list...
        unconfirmed = await http.post("/api/hunts", json=_body(), headers=headers)
        forged = await http.post(
            "/api/hunts", json=_body(nearby_plan_id="made-up"), headers=headers
        )
        await asyncio.sleep(0.2)
        # ...and nothing rings until "Call these N shops" sends the plan back.
        assert provider.placed == []
        assert manager.nearby_dialer.store.calls_today() == 0
        assert manager.nearby_dialer.store.hunts_today() == 0
        assert unconfirmed.status_code == 409
        assert unconfirmed.json()["code"] == "confirmation_required"
        assert forged.status_code == 409 and forged.json()["code"] == "confirmation_expired"

        confirmed = await http.post(
            "/api/hunts", json=_body(nearby_plan_id=plan_id), headers=headers
        )
        assert confirmed.status_code == 201
        await _until(lambda: len(provider.placed) == 4)
        reused = await http.post("/api/hunts", json=_body(nearby_plan_id=plan_id), headers=headers)
        assert reused.status_code == 409 and reused.json()["code"] == "confirmation_expired"
    await manager.shutdown()


async def test_my_location_wins_and_a_different_named_area_asks_first(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    gps = {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}
    headers = {"X-Live-Code": CODE}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        # The same place in other words: the user's location is used, no question.
        same = (
            await http.post(
                "/api/nearby/locate",
                json={"location": gps, "area": "Tirupati bus stand"},
                headers=headers,
            )
        ).json()
        assert same["status"] == "ready" and same["basis"] == "gps"

        # A different city in the request text: both are shown, nothing is searched or dialled.
        clash = (
            await http.post(
                "/api/nearby/locate", json={"location": gps, "area": "Ameerpet"}, headers=headers
            )
        ).json()
        assert clash["status"] == "choose_location"
        assert clash["gps"]["label"] == "Near Tirupati"
        assert clash["named"]["label"] == "Ameerpet, Hyderabad"
        assert clash["distance_km"] > 300
        assert "plan_id" not in clash

        mine = (
            await http.post(
                "/api/nearby/locate",
                json={"location": gps, "area": "Ameerpet", "prefer": "gps"},
                headers=headers,
            )
        ).json()
        assert mine["status"] == "ready" and mine["label"] == "Near Tirupati"
        assert mine["callable"] == 4

        # The hunt follows the confirmed location, whatever area the request text named.
        request = {**_request(), "area": "Ameerpet"}
        created = await http.post(
            "/api/hunts",
            json=_body(request=request, nearby_plan_id=mine["plan_id"]),
            headers=headers,
        )
        assert created.status_code == 201, created.text
        hunt = created.json()
        run = manager.get(hunt["hunt_id"], hunt["view_token"])
        assert run.request["area"] == "Tirupati"  # the place, not "Near Tirupati"
        await _until(lambda: len(provider.placed) == 4)
        assert {number for _, number in provider.placed} == NUMBERS
    await manager.shutdown()


async def test_call_more_offers_only_shops_not_called_today(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_parallel_calls=2)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    headers = {"X-Live-Code": CODE}
    gps = {"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        first = await http.post("/api/hunts", json=await _confirmed(http), headers=headers)
        assert first.status_code == 201
        await _until(lambda: len(provider.placed) == 2)
        called = {number[-4:] for _, number in provider.placed}

        more = (await http.post("/api/nearby/locate", json=gps, headers=headers)).json()
        assert more["callable"] == 2
        assert {shop["phone_last4"] for shop in more["shops"]}.isdisjoint(called)
        second = await http.post(
            "/api/hunts", json=_body(nearby_plan_id=more["plan_id"]), headers=headers
        )
        assert second.status_code == 201
        await _until(lambda: len(provider.placed) == 4)
        assert len({number for _, number in provider.placed}) == 4  # no number twice

        done = (await http.post("/api/nearby/locate", json=gps, headers=headers)).json()
        assert done["callable"] == 0 and done["plan_id"] is None
    await manager.shutdown()


async def _locate(http: AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    resp = await http.post("/api/nearby/locate", json=body, headers={"X-Live-Code": CODE})
    assert resp.status_code == 200, resp.text
    data: dict[str, Any] = resp.json()
    return data


async def test_searches_and_unconfirmed_lists_count_against_no_daily_cap(tmp_path: Path) -> None:
    """Only a dial counts against a number's limit; searches and unconfirmed lists count nothing."""
    settings = _settings(tmp_path, nearby_max_hunts_per_day=1)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    gps = {"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        for _ in range(12):  # more searches than any daily cap; none is confirmed
            listed = await _locate(http, gps)
            assert listed["callable"] == 4 and listed["plan_id"] and listed["unavailable"] is None
        store = manager.nearby_dialer.store
        assert store.calls_today() == 0 and store.hunts_today() == 0
        assert all(store.number_calls_today(number) == 0 for number in NUMBERS)
        assert provider.placed == []
        state = json.loads(store.path.read_text(encoding="utf-8")) if store.path.exists() else {}
        assert not state.get("numbers_today") and not state.get("calls_today")

        # The one confirmed hunt of the day still goes ahead after all those searches.
        hunt = await http.post(
            "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
        )
        assert hunt.status_code == 201, hunt.text
        await _until(lambda: len(provider.placed) == 4)
        assert store.hunts_today() == 1 and store.calls_today() == 4
    await manager.shutdown()


@pytest.mark.parametrize(
    ("overrides", "prepare", "code", "expected"),
    [
        (
            {"nearby_max_hunts_per_day": 1},
            lambda store: store.record_hunt(),
            "daily_hunt_cap_reached",
            "Today's limit of 1 nearby hunts has been used. Try again tomorrow.",
        ),
        (
            {"max_live_calls_per_day": 1},
            lambda store: store.record_call("+919811122233"),  # a shop somewhere else
            "daily_call_cap_reached",
            "Today's limit of 1 real calls has been used. Calls start again tomorrow.",
        ),
        (
            {},
            lambda store: [store.record_call(number) for number in sorted(NUMBERS)],
            "all_called_today",
            "All 4 pharmacies found near Tirupati were already called today or asked not to be "
            "called. Try another area.",
        ),
    ],
)
async def test_each_blocked_state_has_its_own_message(
    tmp_path: Path,
    overrides: dict[str, Any],
    prepare: Callable[[NearbyStore], object],
    code: str,
    expected: str,
) -> None:
    settings = _settings(tmp_path, **overrides)
    app = create_app(settings)
    manager = _manager(settings, tmp_path, _FakeProvider())
    app.state.hunts = manager
    prepare(manager.nearby_dialer.store)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        found = await _locate(http, {"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}})
    assert found["callable"] == 0 and found["plan_id"] is None and found["shops"] == []
    assert found["unavailable"] == {"code": code, "message": expected}
    assert "near near" not in expected.lower()
    await manager.shutdown()


async def test_no_phone_numbers_and_outside_hours_messages(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    app.state.hunts = _manager(settings, tmp_path, _FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        empty = await _locate(http, {"area": "Ameerpet"})
    assert empty["unavailable"] == {
        "code": "no_phone_numbers",
        "message": "No pharmacy with a phone number was found near Ameerpet, Hyderabad. "
        "Try a wider area or another place.",
    }

    late_settings = _settings(tmp_path / "late")
    late_app = create_app(late_settings)
    late_app.state.hunts = _manager(late_settings, tmp_path, _FakeProvider(), now=CLOSED)
    async with AsyncClient(transport=ASGITransport(app=late_app), base_url="http://t") as http:
        late = await http.post(
            "/api/nearby/locate",
            json={"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}},
            headers={"X-Live-Code": CODE},
        )
    assert late.status_code == 423
    assert late.json()["detail"] == "Calls are allowed 09:00 to 21:30 IST."


async def test_near_labels_are_not_doubled(tmp_path: Path) -> None:
    """Labels like "Near Tirupati" already say near: no sentence may say "near Near Tirupati"."""
    assert place_name("Near Tirupati") == "Tirupati"
    assert place_name("Ameerpet, Hyderabad") == "Ameerpet, Hyderabad"
    assert near_phrase("Near Tirupati") == "near Tirupati"
    assert near_phrase("Your location") == "near you"
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        listed = await _locate(http, {"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}})
        assert listed["label"] == "Near Tirupati" and listed["name"] == "Tirupati"
        created = await http.post(
            "/api/hunts",
            json=_body(nearby_plan_id=listed["plan_id"]),
            headers={"X-Live-Code": CODE},
        )
        assert created.status_code == 201, created.text
        reply = created.json()
        run = manager.get(reply["hunt_id"], reply["view_token"])
        assert run.request["area"] == "Tirupati"
    await manager.shutdown()


READBACK_ONE = "Cisplatin 50 mg, 1 vial available, 420 rupees each. Is that right?"
PARTIAL_RECORD = {**AVAILABLE_RECORD, "quantity_available": 1, "readback_text": READBACK_ONE}
READBACK_TWO = "Cisplatin 50 mg, 2 vials available, 380 rupees each. Is that right?"
FULL_RECORD = {**AVAILABLE_RECORD, "price_inr": 380, "readback_text": READBACK_TWO}


async def _start_hunt(http: AsyncClient, manager: HuntManager, provider: _FakeProvider) -> Any:
    created = await http.post(
        "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
    )
    assert created.status_code == 201, created.text
    hunt = created.json()
    await _until(lambda: len(provider.placed) == 4)
    return manager.get(hunt["hunt_id"], hunt["view_token"])


async def _talk(call: Any, runner: Runner) -> None:
    worker = get_live_worker(call.id)
    assert worker is not None
    await worker.on_media_start(_Ws(), START, run_live_call_fn=runner)
    await _until(lambda: call.terminal)


async def test_one_vial_does_not_stop_a_two_vial_hunt(tmp_path: Path) -> None:
    """CODEXSU P0: holds off, a shop with 1 of 2 is a partial lead; the second shop has both."""
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        run = await _start_hunt(http, manager, provider)
        assert run.requested_quantity == 2
        partial, full = run.calls[0], run.calls[1]

        await _talk(partial, _scripted([("agent", READBACK_ONE), ("user", "అవును")], "done",
                                       PARTIAL_RECORD))  # fmt: skip
        assert partial.status == CALL_AVAILABLE
        await asyncio.sleep(0.05)
        assert not run.terminal and run.status != HUNT_FOUND
        assert all(not call.terminal for call in run.calls[1:])  # nobody was stopped

        await _talk(full, _scripted([("agent", READBACK_TWO), ("user", "అవును, సరే")], "done",
                                    FULL_RECORD))  # fmt: skip
        assert full.status == CALL_AVAILABLE
        await _until(lambda: run.finished)
        assert run.status == HUNT_FOUND
        assert run.winner_call_id == full.id
        assert {c.status for c in run.calls[2:]} == {CALL_STOPPED}
        spoken = (run.summary or {})["spoken"]
        assert "380" in spoken["text"] and "of 2" not in spoken["text"]
    await manager.shutdown()


async def test_only_a_partial_lead_says_how_many_of_how_many(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    provider = _FakeProvider()
    app = create_app(settings)
    manager = _manager(settings, tmp_path, provider)
    app.state.hunts = manager
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        run = await _start_hunt(http, manager, provider)
        partial = run.calls[0]
        await _talk(partial, _scripted([("agent", READBACK_ONE), ("user", "అవును")], "done",
                                       PARTIAL_RECORD))  # fmt: skip
        for call in run.calls[1:]:
            await _talk(call, _scripted([("user", "వద్దు")], "declined"))
        await _until(lambda: run.finished)
        assert run.status == HUNT_FOUND
        assert run.winner_call_id == partial.id
        spoken = (run.summary or {})["spoken"]
        assert "Only 1 of 2 reported available there." in spoken["text"]
    await manager.shutdown()


def test_the_tile_says_1_of_2_reported_available() -> None:
    script = (REPO_ROOT / "apps" / "voice" / "app" / "static" / "app.js").read_text("utf-8")
    assert "`${have} of ${wanted} reported available`" in script
