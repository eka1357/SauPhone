"""CALL_BACKEND=sarvam (ADR-021): hosted Sarvam Voice Agent calls, results by webhook.

respx stands in for apps.sarvam.ai and the webhooks are posted to our own route, so no phone
rings and nothing leaves the machine.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest
import respx
from httpx import ASGITransport, AsyncClient

from app.core.states import (
    CALL_AVAILABLE,
    CALL_CONFIRMED,
    CALL_FAILED,
    CALL_NEEDS_CHECK,
    CALL_NO_ANSWER,
    CALL_STOPPED,
    HUNT_FOUND,
)
from app.core.verify_rules import last_readback_reply
from app.main import create_app
from app.services.hunts import HuntManager
from app.services.nearby_store import NearbyStore
from app.services.shop_finder import (
    NearbySearch,
    RawPlace,
    ResolvedLocation,
    ShopFinder,
    select_shops,
)
from app.settings import REPO_ROOT, Settings
from app.telephony.sarvam_va_provider import (
    OutboundCall,
    SarvamVAError,
    SarvamVAProvider,
    sign_webhook,
    verify_webhook_sig,
)
from app.workers.live import LiveCallWorker
from app.workers.sarvam import (
    SarvamCallWorker,
    align_readback,
    clear_sarvam_workers,
    coerce_bool,
    coerce_int,
    make_call_worker,
    record_from_variables,
)

IST = ZoneInfo("Asia/Kolkata")
OPEN = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
CODE = "finale-code"
SECRET = "sarvam-test-secret"
ORG, WORKSPACE = "org-test", "ws-test"
OUTBOUND_URL = (
    f"https://apps.sarvam.ai/api/outbounds/v1/orgs/{ORG}/workspaces/{WORKSPACE}/outbounds"
)
TIRUPATI = (13.6288, 79.4192)

PLACES = [
    RawPlace("a", "Lakshmi Medicals", "Gandhi Road, Tirupati, Andhra Pradesh 517501",
             13.6298, 79.4192, ("+91 98480 11111",), True, "google"),
    RawPlace("b", "Sri Venkateswara Medicals", "Tilak Road, Tirupati, Andhra Pradesh 517501",
             13.6308, 79.4192, ("0877 222 3344",), True, "google"),
    RawPlace("c", "Balaji Chemist", "Car Street, Tirupati, Andhra Pradesh 517501",
             13.6318, 79.4192, ("+91 99000 22222",), True, "google"),
    RawPlace("e", "Apollo Pharmacy", "Bazaar Street, Tirupati, Andhra Pradesh 517501",
             13.6338, 79.4192, ("+91 97000 33333",), True, "google"),
]  # fmt: skip

AGENT_READBACK = "So you have 2 vials of Cisplatin 50 mg at 420 rupees each. Is that right?"
AVAILABLE_VARS = {
    "consent_given": "true",
    "opted_out": "false",
    "in_stock": "true",
    "quantity_available": "2",
    "price_inr": "420",
    "hold_agreed": "false",
    "hold_quantity": "0",
    # The agent paraphrases: this is not word for word what it said on the call.
    "readback_text": "2 vials, 420 each, correct?",
    "readback_confirmed": "true",
}


def _transcript(*turns: tuple[str, str]) -> list[dict[str, str]]:
    return [{"role": role, "en_text": text} for role, text in turns]


HAPPY_TRANSCRIPT = _transcript(
    ("agent", "Hello, I am an AI assistant calling for a family. May I ask for 30 seconds?"),
    ("user", "Yes, go ahead."),
    ("agent", "Do you have Cisplatin 50 mg injection? We need two vials."),
    ("user", "Yes, we have 2 vials. 420 rupees each."),
    ("agent", AGENT_READBACK),
    ("user", "Yes, that's right."),
)  # fmt: skip


class _StubFinder(ShopFinder):
    def __init__(self, tmp_path: Path) -> None:
        super().__init__(api_key="", radius_m=2000, cache_path=tmp_path / "cache.json")

    async def search(
        self, *, lat: float | None = None, lng: float | None = None, query: str | None = None
    ) -> NearbySearch:
        del lat, lng, query
        location = ResolvedLocation(
            lat=TIRUPATI[0], lng=TIRUPATI[1], label="Near Tirupati", city="Tirupati",
            state="Andhra Pradesh", std_code="0877", language="te-IN",
        )  # fmt: skip
        shops = select_shops(
            PLACES, origin_lat=TIRUPATI[0], origin_lng=TIRUPATI[1], local_std="0877",
            city="Tirupati",
        )  # fmt: skip
        return NearbySearch(location=location, shops=shops, found_places=len(PLACES))


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_mode": "live",
        "live_dial_enabled": True,
        "live_nearby": True,
        "live_access_code": CODE,
        "app_secret": SECRET,
        "public_base_url": "https://sarvam-test.trycloudflare.com",
        "call_backend": "sarvam",
        "sarvam_va_api_key": "va-test-key",
        "sarvam_va_org_id": ORG,
        "sarvam_va_workspace_id": WORKSPACE,
        "sarvam_va_app_id": "app-test",
        "sarvam_va_app_version": "2",
        "sarvam_va_connection_id": "conn-test",
        "sarvam_va_agent_number": "+918000000000",
        "allowlist_path": str(tmp_path / "missing_allowlist.csv"),
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 's.db').as_posix()}",
        "nearby_state_dir": str(tmp_path / "runtime"),
        "dial_interval_ms": 0,
        "max_concurrent_calls": 8,
        "call_ring_timeout_s": 5,
        "call_max_duration_s": 30,
    }
    base.update(overrides)
    return Settings(**base)


def _manager(settings: Settings, tmp_path: Path) -> HuntManager:
    playbook = create_app(settings).state.playbook
    return HuntManager(
        settings,
        playbook,
        now_fn=lambda: OPEN,
        shop_finder=_StubFinder(tmp_path),
        nearby_store=NearbyStore(settings.nearby_state_path, now=lambda: OPEN),
    )


def _body() -> dict[str, Any]:
    return {
        "playbook": "medicine_hunt",
        "mode": "live",
        "request": {
            "medicine": {"query": "cisplatin 50 mg", "medicine_id": "cisplatin",
                         "display": "Cisplatin", "strength": "50 mg", "form": "injection"},
            "quantity": 2,
            "unit": "vial",
            "needed_by": {"text": "aaj", "at": None},
            "requester_first_name": "Ananya",
            "language": "en-IN",
        },
        "location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]},
    }  # fmt: skip


async def _confirmed(http: AsyncClient) -> dict[str, Any]:
    """Look up the shops, then confirm them, as the page does before any call."""
    located = await http.post(
        "/api/nearby/locate",
        json={"location": {"lat": TIRUPATI[0], "lng": TIRUPATI[1]}},
        headers={"X-Live-Code": CODE},
    )
    assert located.status_code == 200, located.text
    return {**_body(), "nearby_plan_id": located.json()["plan_id"]}


async def _until(check: Callable[[], bool], timeout: float = 3.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


def _webhook(sent: dict[str, Any], status: str, **extra: Any) -> dict[str, Any]:
    """What Sarvam posts back: our metadata echoed inside webhook_config."""
    payload: dict[str, Any] = {
        "attempt_id": sent["attempt_id"],
        "status": status,
        "channel_info": {"channel_type": "v2v", "channel_provider": "exotel",
                         "agent_phone_number": "+918000000000"},
        "app_id": "app-test",
        "app_version": 2,
        "duration": None,
        "interaction_id": None,
        "failure_reason": None,
        "final_agent_variables": None,
        "interaction_transcript": None,
        "webhook_config": sent["body"]["webhook_config"],
    }  # fmt: skip
    payload.update(extra)
    return payload


class _SarvamFake:
    """respx route for the outbounds endpoint: records each request, returns attempt ids."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        attempt_id = f"attempt-{len(self.sent) + 1}"
        self.sent.append(
            {
                "attempt_id": attempt_id,
                "body": json.loads(request.content),
                "api_key": request.headers.get("X-API-Key"),
            }
        )
        return httpx.Response(200, json={"attempt_id": attempt_id})

    def to(self, number: str) -> dict[str, Any]:
        return next(s for s in self.sent if s["body"]["user_config"]["user_phone_number"] == number)


@pytest.fixture(autouse=True)
def _clean() -> None:
    clear_sarvam_workers()


async def _start(tmp_path: Path, **overrides: Any) -> tuple[Any, HuntManager, Any, _SarvamFake]:
    settings = _settings(tmp_path, **overrides)
    app = create_app(settings)
    manager = _manager(settings, tmp_path)
    app.state.hunts = manager
    fake = _SarvamFake()
    return app, manager, settings, fake


# -- provider --------------------------------------------------------------------------------------


def test_request_body_matches_the_agent_contract(tmp_path: Path) -> None:
    provider = SarvamVAProvider(_settings(tmp_path))
    body = provider.build_body(
        OutboundCall(
            hunt_id="H1", call_id="C1", to_e164="+919900022222", language="te-IN",
            agent_variables={"medicine": "Cisplatin", "allow_holds": "false"},
        )
    )  # fmt: skip
    app_config = body["app_config"]
    assert app_config["app_id"] == "app-test"
    assert app_config["app_version"] == 2
    assert app_config["app_type"] == "agent"
    assert app_config["connection_config"] == {
        "connection_id": "conn-test",
        "agent_phone_number": "+918000000000",
    }
    assert app_config["app_overrides"] == {"initial_language_name": "Telugu"}
    assert "initial_bot_message" not in json.dumps(body)
    assert body["user_config"] == {"user_phone_number": "+919900022222"}
    hook = body["webhook_config"]
    assert hook["url"] == "https://sarvam-test.trycloudflare.com/sarvam/webhook"
    assert hook["metadata"]["sig"] == sign_webhook(SECRET, "H1", "C1")
    assert verify_webhook_sig(SECRET, "H1", "C1", hook["metadata"]["sig"])
    assert not verify_webhook_sig(SECRET, "H1", "C2", hook["metadata"]["sig"])
    assert not verify_webhook_sig("", "H1", "C1", hook["metadata"]["sig"])


@respx.mock
async def test_place_call_retries_only_on_5xx(tmp_path: Path) -> None:
    route = respx.post(OUTBOUND_URL).mock(
        side_effect=[httpx.Response(502), httpx.Response(200, json={"attempt_id": "a-1"})]
    )
    provider = SarvamVAProvider(_settings(tmp_path), backoff_s=0)
    call = OutboundCall(hunt_id="H", call_id="C", to_e164="+919900022222", language="hi-IN")
    assert await provider.place_call(call) == "a-1"
    assert route.call_count == 2
    assert route.calls[0].request.headers["X-API-Key"] == "va-test-key"

    route.side_effect = [httpx.Response(422, json={"detail": "bad number +919900022222"})]
    with pytest.raises(SarvamVAError) as err:
        await provider.place_call(call)
    assert route.call_count == 3  # a 4xx is never retried
    assert err.value.status_code == 422
    assert "9900022222" not in str(err.value) and "2222" in str(err.value)
    assert "va-test-key" not in str(err.value)


def test_backend_choice(tmp_path: Path) -> None:
    common: dict[str, Any] = {
        "call_id": "c",
        "shop": None,
        "display_shop_name": "S",
        "display_shop_area": "A",
        "language": "hi-IN",
        "request": {},
        "hooks": None,
        "interrupt": asyncio.Event(),
    }
    vobiz = make_call_worker(_settings(tmp_path, call_backend="vobiz"), hunt_id="h", **common)
    sarvam = make_call_worker(_settings(tmp_path), hunt_id="h", **common)
    assert isinstance(vobiz, LiveCallWorker)
    assert isinstance(sarvam, SarvamCallWorker)


def test_settings_require_the_sarvam_ids_not_vobiz(tmp_path: Path) -> None:
    ready = _settings(tmp_path)
    assert ready.live_reasons(allowlist_count=0) == []
    missing = _settings(tmp_path, sarvam_va_app_version="", sarvam_va_api_key="")
    reasons = missing.live_reasons(allowlist_count=0)
    assert "SARVAM_VA_API_KEY is missing" in reasons
    assert "SARVAM_VA_APP_VERSION is missing" in reasons
    with pytest.raises(RuntimeError, match="SARVAM_VA_APP_VERSION"):
        missing.validate_startup(allowlist_count=0)
    vobiz = _settings(tmp_path, call_backend="vobiz")
    assert "VOBIZ credentials are missing" in vobiz.live_reasons(allowlist_count=0)


# -- coercion and read-back alignment -------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("4", 4), ("450", 450), ("Rs 450", 450), ("₹1,200", 1200), ("4.0", 4), (4, 4),
     ("four", None), ("-3", None), (True, None), (None, None), ("4.5", None)],
)  # fmt: skip
def test_coerce_int(raw: Any, expected: int | None) -> None:
    assert coerce_int(raw) == expected


def test_coerce_bool_and_record() -> None:
    assert coerce_bool("true") is True and coerce_bool("False") is False
    assert coerce_bool("maybe") is None
    record = record_from_variables(AVAILABLE_VARS, unit="vial", allow_holds=False)
    assert record == {
        "in_stock": "yes",
        "hold_agreed": "no",
        "readback_confirmed": True,
        "quantity_available": 2,
        "price_inr": 420,
        "hold_quantity": 0,
        "readback_text": "2 vials, 420 each, correct?",
        "unit": "vial",
    }
    # Holds off: a hold the agent somehow recorded is dropped.
    forced = record_from_variables(
        {**AVAILABLE_VARS, "hold_agreed": "true", "hold_quantity": "2"}, unit="", allow_holds=False
    )
    assert forced["hold_agreed"] == "no" and forced["hold_quantity"] == 0


def test_paraphrased_readback_is_aligned_to_the_spoken_turn() -> None:
    captions = [
        {"speaker": "agent" if t["role"] == "agent" else "shop", "text": t["en_text"]}
        for t in HAPPY_TRANSCRIPT
    ]
    record = record_from_variables(AVAILABLE_VARS, unit="vial", allow_holds=False)
    assert last_readback_reply(captions, record["readback_text"]) == (None, None)
    aligned = align_readback(record, captions)
    assert aligned["readback_text"] == AGENT_READBACK
    assert last_readback_reply(captions, aligned["readback_text"]) == (
        AGENT_READBACK,
        "Yes, that's right.",
    )
    # No agent turn says both numbers: nothing is invented, the call stays unproven.
    vague = [c for c in captions if c["text"] != AGENT_READBACK]
    assert align_readback(record, vague)["readback_text"] == record["readback_text"]


# -- end to end through the hunt and the webhook route ---------------------------------------------


async def test_available_from_webhook_with_paraphrased_readback_and_early_stop(
    tmp_path: Path,
) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path)
    schema = json.loads((REPO_ROOT / "packages" / "contracts" / "events.schema.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as http:
            cfg = (await http.get("/api/config")).json()
            assert cfg["call_backend"] == "sarvam" and cfg["live_mode"] == "nearby"
            created = await http.post(
                "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
            )
            assert created.status_code == 201, created.text
            hunt = created.json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 4)
            await _until(lambda: all(c.status == "ringing" for c in run.calls))

            first = fake.sent[0]
            assert first["api_key"] == "va-test-key"
            variables = first["body"]["app_config"]["agent_variables"]
            assert variables == {
                "medicine": "Cisplatin",
                "strength": "50 mg",
                "quantity": "2",
                "unit": "vial",
                "area": "Tirupati",  # the place, not the "Near Tirupati" label
                "customer_first_name": "Ananya",
                "allow_holds": "false",
                "shop_name": variables["shop_name"],
            }
            assert first["body"]["app_config"]["app_overrides"] == {
                "initial_language_name": "Telugu"
            }

            winner = run.calls[1]
            sent = fake.to(winner.shop["contact_phone"])
            resp = await http.post(
                "/sarvam/webhook",
                json=_webhook(
                    sent,
                    "connected",
                    duration=48.2,
                    final_agent_variables=AVAILABLE_VARS,
                    interaction_transcript=HAPPY_TRANSCRIPT,
                ),
            )
            assert resp.json() == {"status": "ok"}
            await _until(lambda: run.finished)

            assert winner.status == CALL_AVAILABLE
            assert [c["speaker"] for c in winner.captions] == [
                "agent", "shop", "agent", "shop", "agent", "shop"
            ]  # fmt: skip
            assert winner.captions[4]["text"] == AGENT_READBACK
            assert run.status == HUNT_FOUND and run.winner_call_id == winner.id
            # No end-call API: the other tiles stop and no new call is placed.
            others = [c for c in run.calls if c.id != winner.id]
            assert all(c.status == CALL_STOPPED for c in others)
            assert len(fake.sent) == 4

            # A late result for a stopped call still honours a refusal.
            late = run.calls[0]
            late_sent = fake.to(late.shop["contact_phone"])
            refusal = {"consent_given": "false", "opted_out": "true"}
            resp = await http.post(
                "/sarvam/webhook",
                json=_webhook(late_sent, "connected", final_agent_variables=refusal),
            )
            assert resp.json() == {"status": "ok"}
            assert late.status == CALL_STOPPED
            assert manager.nearby_dialer.store.is_do_not_call(late.shop["contact_phone"])

            validator.validate(run.snapshot_event(OPEN))
            for event in run.events:
                validator.validate(event)
    await manager.shutdown()


async def test_webhook_statuses_decline_signature_and_duplicates(tmp_path: Path) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path)
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 4)
            await _until(lambda: all(c.status == "ringing" for c in run.calls))
            declined, no_answer, busy, failed = run.calls
            sent = {c.id: fake.to(c.shop["contact_phone"]) for c in run.calls}

            forged = _webhook(sent[no_answer.id], "no_answer")
            forged["webhook_config"] = {
                **forged["webhook_config"],
                "metadata": {**forged["webhook_config"]["metadata"], "sig": "0" * 64},
            }
            assert (await http.post("/sarvam/webhook", json=forged)).status_code == 403
            assert no_answer.status == "ringing"

            for call, status in ((no_answer, "no_answer"), (busy, "busy"), (failed, "failed")):
                resp = await http.post("/sarvam/webhook", json=_webhook(sent[call.id], status))
                assert resp.json() == {"status": "ok"}
            assert (no_answer.status, no_answer.end_reason) == (CALL_NO_ANSWER, "no_answer")
            assert (busy.status, busy.end_reason) == (CALL_NO_ANSWER, "busy")
            assert (failed.status, failed.end_reason) == (CALL_FAILED, "error")

            refusal = _webhook(
                sent[declined.id],
                "connected",
                final_agent_variables={"consent_given": "false", "opted_out": "false"},
                interaction_transcript=_transcript(
                    ("agent", "Hello, I am an AI assistant. May I ask for 30 seconds?"),
                    ("user", "No, we are busy."),
                ),
            )
            assert (await http.post("/sarvam/webhook", json=refusal)).json() == {"status": "ok"}
            assert (declined.status, declined.end_reason) == (CALL_NO_ANSWER, "declined")
            assert len(declined.captions) == 2
            store = manager.nearby_dialer.store
            assert store.is_do_not_call(declined.shop["contact_phone"])

            # The same delivery again changes nothing.
            again = await http.post("/sarvam/webhook", json=refusal)
            assert again.json() in ({"status": "duplicate"}, {"status": "unknown_call"})
            assert len(declined.captions) == 2
            await _until(lambda: run.finished)
    await manager.shutdown()


async def test_duplicate_webhook_while_the_call_is_live_is_ignored(tmp_path: Path) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path, max_concurrent_calls=1)
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 1)
            call = run.calls[0]
            await _until(lambda: call.status == "ringing")
            payload = _webhook(
                fake.sent[0],
                "connected",
                final_agent_variables={**AVAILABLE_VARS, "in_stock": "false"},
                interaction_transcript=_transcript(("agent", "Do you have it?"), ("user", "No.")),
            )
            first, second = await asyncio.gather(
                http.post("/sarvam/webhook", json=payload),
                http.post("/sarvam/webhook", json=payload),
            )
            statuses = sorted([first.json()["status"], second.json()["status"]])
            assert statuses[1] == "ok" and statuses[0] in ("duplicate", "unknown_call")
            assert len(call.captions) == 2
            # One concurrent slot: the next shop is dialled only after the first call's webhook.
            await _until(lambda: len(fake.sent) == 2)
    await manager.shutdown()


async def test_unaffirmed_readback_is_needs_check(tmp_path: Path) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path)
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 4)
            call = run.calls[0]
            await _until(lambda: call.status == "ringing")
            transcript = [*HAPPY_TRANSCRIPT[:-1], {"role": "user", "en_text": "No, it is 450."}]
            await http.post(
                "/sarvam/webhook",
                json=_webhook(
                    fake.to(call.shop["contact_phone"]),
                    "connected",
                    final_agent_variables=AVAILABLE_VARS,
                    interaction_transcript=transcript,
                ),
            )
            assert call.status == CALL_NEEDS_CHECK
            assert not run.terminal
    await manager.shutdown()


async def test_holds_on_affirmed_readback_is_confirmed(tmp_path: Path) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path, allow_holds=True)
    readback = "So 2 vials of Cisplatin 50 mg at 420 rupees each, kept under Ananya. Right?"
    held_vars = {
        **AVAILABLE_VARS,
        "hold_agreed": "true",
        "hold_quantity": "2",
        "readback_text": "Two vials held for Ananya, 420 each.",
    }
    transcript = _transcript(
        ("agent", "Do you have Cisplatin 50 mg? We need two vials."),
        ("user", "Yes, 2 vials, 420 each."),
        ("agent", "Can you keep them aside under the name Ananya?"),
        ("user", "Okay, till 6 pm."),
        ("agent", readback),
        ("user", "Yes, correct."),
    )
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 4)
            assert fake.sent[0]["body"]["app_config"]["agent_variables"]["allow_holds"] == "true"
            call = run.calls[0]
            await _until(lambda: call.status == "ringing")
            await http.post(
                "/sarvam/webhook",
                json=_webhook(
                    fake.to(call.shop["contact_phone"]),
                    "connected",
                    final_agent_variables=held_vars,
                    interaction_transcript=transcript,
                ),
            )
            assert call.status == CALL_CONFIRMED, call.verification
            assert call.record is not None and call.record["readback_text"] == readback
    await manager.shutdown()


async def test_unknown_call_and_bad_body(tmp_path: Path) -> None:
    app, manager, _settings_obj, _fake = await _start(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        meta = {"hunt_id": "H", "call_id": "C", "sig": sign_webhook(SECRET, "H", "C")}
        resp = await http.post(
            "/sarvam/webhook",
            json={"attempt_id": "x", "status": "busy", "webhook_config": {"metadata": meta}},
        )
        assert resp.json() == {"status": "unknown_call"}
        assert (await http.post("/sarvam/webhook", content=b"not json")).status_code == 400
        assert (await http.post("/sarvam/webhook", json={"status": "busy"})).status_code == 403
    await manager.shutdown()


@pytest.mark.parametrize(
    ("text", "numbers"),
    [("So 2 vials at 420 rupees each, right?", [2, 420]), ("so, 450 each", [450]),
     ("do so rupaye", [200]), ("ek so pachas", [150]), ("sau do", [102]), ("char so", [400])],
)  # fmt: skip
def test_english_so_does_not_start_a_number(text: str, numbers: list[int]) -> None:
    from app.core.numbers import parse_numbers

    assert parse_numbers(text) == numbers


@pytest.mark.parametrize(
    ("shop_said", "in_stock", "expected"),
    [
        ("At Punjagutta, madam.", "no", "Punjagutta"),
        ("No madam. At Punjagutta they will have it.", "no", "Punjagutta"),
        ("In stock, 2 vials.", "unknown", None),
        ("Not there. Try Apollo Pharmacy on Tilak Road.", "no", "Apollo Pharmacy"),
        ("You will get it at Medplus Ameerpet.", "unknown", "Medplus Ameerpet"),
        ("Check with Sri Balaji Medicals.", "no", "Sri Balaji Medicals"),
        ("Go to Gandhi Road, sir", "no", "Gandhi Road"),
        ("Try tomorrow.", "no", None),
        ("At the moment, no stock.", "no", None),
        ("Please try again later.", "no", None),
        ("Sorry madam, not available.", "no", None),
        # A shop that has it is answering where it is, not sending us elsewhere.
        ("At Punjagutta, madam.", "yes", None),
    ],
)
def test_referral_read_from_the_shops_own_words(
    shop_said: str, in_stock: str, expected: str | None
) -> None:
    from app.workers.sarvam import alternative_shop

    captions = [
        {"speaker": "agent", "text": "Do you have Cisplatin 50 mg?"},
        {"speaker": "shop", "text": shop_said},
    ]
    assert alternative_shop({}, {"in_stock": in_stock}, captions) == expected
    # The agent's own word wins; agent turns are never read as a referral.
    assert alternative_shop({"alternative_shop": "Care Medicals"}, {}, []) == "Care Medicals"
    assert alternative_shop({"alternative_shop": "none"}, {"in_stock": "no"}, []) is None
    agent_only = [{"speaker": "agent", "text": "Try Apollo Pharmacy?"}]
    assert alternative_shop({}, {"in_stock": "no"}, agent_only) is None


async def test_referral_reaches_the_tile_and_the_result(tmp_path: Path) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path)
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 4)
            await _until(lambda: all(c.status == "ringing" for c in run.calls))
            first, *rest = run.calls
            no_stock = {**AVAILABLE_VARS, "in_stock": "false", "quantity_available": "0"}
            await http.post(
                "/sarvam/webhook",
                json=_webhook(
                    fake.to(first.shop["contact_phone"]),
                    "connected",
                    final_agent_variables=no_stock,
                    interaction_transcript=_transcript(
                        ("agent", "Do you have Cisplatin 50 mg?"),
                        ("user", "No. At Punjagutta, madam."),
                    ),
                ),
            )
            for call in rest:
                await http.post(
                    "/sarvam/webhook", json=_webhook(fake.to(call.shop["contact_phone"]), "busy")
                )
            await _until(lambda: run.finished)
            assert first.result is not None and first.result["alternative_shop"] == "Punjagutta"
            assert run.summary is not None
            assert run.summary["referrals"] == [{"name": "Punjagutta", "from_call_id": first.id}]
    await manager.shutdown()


@pytest.mark.parametrize(
    ("consent", "opted_out", "end_reason", "do_not_call"),
    [
        (None, "false", "no_consent", False),  # the field is absent
        ("", "false", "no_consent", False),  # blank
        ("maybe", "false", "no_consent", False),  # unclear
        ("true", "true", "declined", True),  # yes, then a late opt-out
    ],
)
async def test_stock_fields_are_discarded_without_an_explicit_yes(
    tmp_path: Path, consent: str | None, opted_out: str, end_reason: str, do_not_call: bool
) -> None:
    """CODEXSU P0: only an explicit consent_given=true lets the call's stock answer count."""
    app, manager, _settings_obj, fake = await _start(tmp_path)
    variables: dict[str, Any] = {**AVAILABLE_VARS, "opted_out": opted_out}
    if consent is None:
        del variables["consent_given"]
    else:
        variables["consent_given"] = consent
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: len(fake.sent) == 4)
            await _until(lambda: all(c.status == "ringing" for c in run.calls))
            call = run.calls[0]
            payload = _webhook(
                fake.to(call.shop["contact_phone"]),
                "connected",
                final_agent_variables=variables,
                interaction_transcript=HAPPY_TRANSCRIPT,
            )
            assert (await http.post("/sarvam/webhook", json=payload)).json() == {"status": "ok"}
            await _until(lambda: call.terminal)
            assert (call.status, call.end_reason) == (CALL_NO_ANSWER, end_reason)
            assert call.record is None and call.result is None  # nothing from the call is used
            assert run.status != "found"
            store = manager.nearby_dialer.store
            assert store.is_do_not_call(call.shop["contact_phone"]) is do_not_call
    await manager.shutdown()


async def test_an_explicit_yes_still_gives_an_available_result(tmp_path: Path) -> None:
    app, manager, _settings_obj, fake = await _start(tmp_path)
    async with respx.mock(assert_all_called=False) as mock:
        mock.post(OUTBOUND_URL).mock(side_effect=fake)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            hunt = (
                await http.post(
                    "/api/hunts", json=await _confirmed(http), headers={"X-Live-Code": CODE}
                )
            ).json()
            run = manager.get(hunt["hunt_id"], hunt["view_token"])
            await _until(lambda: all(c.status == "ringing" for c in run.calls))
            call = run.calls[0]
            payload = _webhook(
                fake.to(call.shop["contact_phone"]),
                "connected",
                final_agent_variables=AVAILABLE_VARS,
                interaction_transcript=HAPPY_TRANSCRIPT,
            )
            assert (await http.post("/sarvam/webhook", json=payload)).json() == {"status": "ok"}
            await _until(lambda: call.terminal)
            assert call.status == CALL_AVAILABLE
    await manager.shutdown()


def test_consent_helpers_need_an_explicit_true() -> None:
    from app.workers.sarvam import consented, declined

    assert consented({"consent_given": "true"}) is True
    assert consented({"consent_given": True, "opted_out": "false"}) is True
    for missing in ({}, {"consent_given": ""}, {"consent_given": None}, {"consent_given": "?"}):
        assert consented(missing) is False and declined(missing) is False
    assert consented({"consent_given": "true", "opted_out": "true"}) is False
    assert declined({"consent_given": "true", "opted_out": "true"}) is True
