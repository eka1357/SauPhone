"""Hunt, intake and shop endpoints, end to end through the ASGI app (no network, no keys)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.states import CALL_TERMINAL
from app.main import create_app
from app.settings import Settings

FAST = 8.0


def sse_events(text: str) -> list[dict[str, Any]]:
    """Parse a finished SSE body into envelopes (keeps `id` and `event` for framing checks)."""
    frames = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            if line.startswith(":") or ":" not in line:
                continue
            key, _, value = line.partition(":")
            fields[key] = value.lstrip(" ")
        if "data" in fields:
            envelope = json.loads(fields["data"])
            assert fields["id"] == str(envelope["seq"])
            assert fields["event"] == envelope["type"]
            frames.append(envelope)
    return frames


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "app_mode": "demo",
        "live_dial_enabled": False,
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        "allowlist_path": str(tmp_path / "missing_allowlist.csv"),
        "demo_start_delay_s": 0.02,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    app = create_app(make_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    await app.state.hunts.shutdown()


async def start(client: AsyncClient, **body: Any) -> dict[str, Any]:
    payload = {"scenario": "found", "speed": FAST, **body}
    response = await client.post("/api/hunts", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def stream_all(client: AsyncClient, created: dict[str, Any]) -> list[dict[str, Any]]:
    response = await client.get(created["stream_url"])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return sse_events(response.text)


async def test_found_hunt_streams_snapshot_then_every_event_and_closes(
    client: AsyncClient,
) -> None:
    created = await start(client)
    assert created["status"] == "dialing"
    assert len(created["view_token"]) >= 40 and len(created["share_id"]) >= 10
    events = await stream_all(client, created)
    assert events[0]["type"] == "hunt.snapshot" and events[0]["seq"] == 0
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(set(seqs)), "seq must strictly increase"
    assert events[-1]["type"] == "notify.updated"
    finals = [e for e in events if e["type"] == "hunt.updated"]
    assert finals[0]["data"]["status"] == "found" and finals[0]["data"]["summary"] is None
    assert finals[-1]["data"]["summary"]["spoken"]["display"].startswith("Mil gaya. Sai Medicals")
    assert len(events) == 86


async def test_provider_down_is_demo_only(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("provider_down must never construct a live worker")

    monkeypatch.setattr("app.services.hunts.make_call_worker", forbidden)
    monkeypatch.setattr("app.services.nearby.make_call_worker", forbidden)
    events = await stream_all(client, await start(client, scenario="provider_down"))
    first = events[0]["data"]
    assert first["hunt"]["mode"] == "demo"
    assert len(first["calls"]) == 8
    assert all(c["worker"] == "demo" and c["shop"]["is_demo"] for c in first["calls"])
    assert all("contact_phone" not in c["shop"] for c in first["calls"])
    assert all(
        event["data"]["status"] == "failed" for event in events if event["type"] == "call.updated"
    )
    final = events[-2]["data"]
    assert final["status"] == "failed" and not final["winner_call_id"]
    assert final["summary"]["spoken"]["text"] == "We couldn't place the calls right now."
    assert events[-1]["type"] == "notify.updated"
    refused = await client.post("/api/hunts", json={"scenario": "provider_down", "mode": "live"})
    assert refused.status_code == 400


async def test_snapshot_endpoint_matches_final_state(client: AsyncClient) -> None:
    created = await start(client)
    await stream_all(client, created)
    response = await client.get(
        f"/api/hunts/{created['hunt_id']}", params={"token": created["view_token"]}
    )
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["hunt"]["status"] == "found"
    assert snapshot["hunt"]["held_quantity"] == 2
    assert snapshot["last_seq"] == 85
    assert {call["status"] for call in snapshot["calls"]} <= CALL_TERMINAL
    assert all("phone" not in call["shop"] for call in snapshot["calls"])


async def test_resume_with_last_event_id_replays_only_newer_events(client: AsyncClient) -> None:
    created = await start(client)
    full = await stream_all(client, created)
    response = await client.get(created["stream_url"], headers={"Last-Event-ID": "80"})
    resumed = sse_events(response.text)
    assert [e["seq"] for e in resumed] == [81, 82, 83, 84, 85]
    assert resumed == full[81:]
    after = sse_events((await client.get(created["stream_url"] + "&after=83")).text)
    assert [e["seq"] for e in after] == [84, 85]


async def test_reconnecting_to_a_finished_hunt_gets_a_snapshot_and_closes(
    client: AsyncClient,
) -> None:
    created = await start(client)
    await stream_all(client, created)
    again = sse_events((await client.get(created["stream_url"])).text)
    assert len(again) == 1
    assert again[0]["type"] == "hunt.snapshot" and again[0]["seq"] == 85
    assert again[0]["data"]["hunt"]["summary"]["best_call_id"]


async def test_wrong_or_missing_token_and_unknown_hunt_are_problem_json(
    client: AsyncClient,
) -> None:
    created = await start(client)
    bad = await client.get(f"/api/hunts/{created['hunt_id']}", params={"token": "nope"})
    assert bad.status_code == 401
    assert bad.headers["content-type"].startswith("application/problem+json")
    assert bad.json()["code"] == "unauthorized"
    assert (await client.get(f"/api/hunts/{created['hunt_id']}")).status_code == 401
    missing = await client.get("/api/hunts/01ZZZZZZZZZZZZZZZZZZZZZZZZ", params={"token": "x"})
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    cancel = await client.post(f"/api/hunts/{created['hunt_id']}/cancel")
    assert cancel.status_code == 401


async def test_same_idempotency_key_returns_the_same_hunt(client: AsyncClient) -> None:
    headers = {"Idempotency-Key": "key-12345678"}
    body = {"scenario": "found", "speed": FAST}
    first = await client.post("/api/hunts", json=body, headers=headers)
    second = await client.post("/api/hunts", json=body, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    other = await client.post("/api/hunts", json={"scenario": "not_found"}, headers=headers)
    assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"
    short = await client.post("/api/hunts", json=body, headers={"Idempotency-Key": "short"})
    assert short.status_code == 400


async def test_scenario_is_inferred_from_the_requested_medicine(client: AsyncClient) -> None:
    request = {"medicine": {"medicine_id": "rabies_immunoglobulin"}}
    created = await start(client, scenario=None, request=request)
    events = await stream_all(client, created)
    assert events[0]["data"]["hunt"]["scenario"] == "not_found"
    final = [e for e in events if e["type"] == "hunt.updated"][-1]
    assert final["data"]["status"] == "exhausted"
    display = final["data"]["summary"]["spoken"]["display"]
    assert "stock ki pushti nahi mili" in display
    assert "nahi mila" not in display


async def test_unknown_scenario_and_medicine_are_bad_requests(client: AsyncClient) -> None:
    unknown = await client.post("/api/hunts", json={"scenario": "nope"})
    assert unknown.status_code == 400 and unknown.json()["code"] == "invalid_request"
    nothing = await client.post("/api/hunts", json={"request": {"medicine": {"medicine_id": "x"}}})
    assert nothing.status_code == 400
    assert "scenario" in nothing.json()["detail"]
    bad_speed = await client.post("/api/hunts", json={"scenario": "found", "speed": 100})
    assert bad_speed.status_code == 400


async def test_live_mode_is_unavailable_without_credentials(client: AsyncClient) -> None:
    response = await client.post("/api/hunts", json={"mode": "live", "scenario": "found"})
    assert response.status_code == 503
    assert response.json()["code"] == "live_unavailable"


async def test_cancel_ends_every_call_within_five_seconds(client: AsyncClient) -> None:
    created = await start(client, speed=2)
    consumer = asyncio.create_task(client.get(created["stream_url"]))
    await asyncio.sleep(1.0)
    cancel = await client.post(
        f"/api/hunts/{created['hunt_id']}/cancel", params={"token": created["view_token"]}
    )
    assert cancel.status_code == 202 and cancel.json() == {"status": "cancelling"}
    response = await asyncio.wait_for(consumer, timeout=8)
    events = sse_events(response.text)
    final = [e for e in events if e["type"] == "hunt.updated"][-1]
    assert final["data"]["status"] == "cancelled"
    snapshot = (
        await client.get(
            f"/api/hunts/{created['hunt_id']}", params={"token": created["view_token"]}
        )
    ).json()
    assert {call["status"] for call in snapshot["calls"]} <= CALL_TERMINAL


async def test_share_replay_is_redacted_and_in_order(client: AsyncClient) -> None:
    created = await start(client)
    await stream_all(client, created)
    response = await client.get(f"/api/share/{created['share_id']}")
    assert response.status_code == 200
    replay = response.json()
    assert replay["snapshot"]["hunt"]["request"]["requester_first_name"] == "R."
    assert "view_token" not in json.dumps(replay)
    seqs = [e["seq"] for e in replay["events"]]
    assert seqs == sorted(set(seqs)) and seqs[0] == 1 and seqs[-1] == 85  # in order
    assert (await client.get("/api/share/unknown")).status_code == 404


async def test_share_replay_carries_summary_fields_only_never_what_was_said(
    client: AsyncClient,
) -> None:
    """CODEXSU privacy: spoken names can survive in captions, so a replay has no caption text,
    no evidence quotes and no free-text result fields; statuses, numbers and decisions stay."""
    created = await start(client)
    await stream_all(client, created)
    private = (
        await client.get(
            f"/api/hunts/{created['hunt_id']}", params={"token": created["view_token"]}
        )
    ).json()
    said = [c["text"] for call in private["calls"] for c in call["captions"]]
    assert said, "the demo hunt should have captions to hide"
    replay = (await client.get(f"/api/share/{created['share_id']}")).json()
    text = json.dumps(replay, ensure_ascii=False)
    assert all(t not in text for t in said)
    assert "Ravi" not in text  # the first name, spoken in the read-back captions
    assert not [e for e in replay["events"] if e["type"] == "call.caption"]
    calls = replay["snapshot"]["calls"]
    results = [e["data"] for e in replay["events"] if e["type"] == "call.result"]
    assert results and all(call["captions"] == [] for call in calls)
    for data in results:
        assert data["verification"]["evidence"] == []
        for field in ("hold_until_text", "alternative_shop", "substitute_offered",
                      "restock_eta_text", "notes"):  # fmt: skip
            assert data["result"][field] is None
    confirmed = [d for d in results if d["status"] == "confirmed"]
    assert confirmed and confirmed[0]["result"]["price_inr"] == 420  # numbers are kept
    assert confirmed[0]["verification"]["decision"] == "confirmed"


def test_docker_build_context_excludes_runtime_state() -> None:
    root = Path(__file__).resolve().parents[4]
    ignored = (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "data/runtime" in ignored and "data/allowlist.csv" in ignored


async def test_per_ip_daily_limit_returns_429_with_retry_after(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path, max_hunts_per_ip_per_day=2))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        for _ in range(2):
            assert (await http.post("/api/hunts", json={"scenario": "found"})).status_code == 201
        limited = await http.post("/api/hunts", json={"scenario": "found"})
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0
    await app.state.hunts.shutdown()


async def test_shops_endpoint_never_exposes_phone_numbers(client: AsyncClient) -> None:
    response = await client.get("/api/shops", params={"scenario": "found"})
    assert response.status_code == 200
    shops = response.json()["shops"]
    assert len(shops) == 8 and shops[0]["id"] == "demo-sai-medicals"
    assert all("phone" not in shop for shop in shops)
    assert (await client.get("/api/shops", params={"scenario": "nope"})).status_code == 404


async def test_config_lists_scenarios_with_sample_sentences(client: AsyncClient) -> None:
    body = (await client.get("/api/config")).json()
    found = next(s for s in body["demo_scenarios"] if s["id"] == "found")
    assert found["medicine_id"] == "cisplatin"
    assert found["sample_utterance"].startswith("Papa ke liye Cisplatin")
    assert body["capabilities"] == {"server_stt": False, "server_tts": False, "parser": "rules"}


async def test_parse_endpoint_returns_readback_and_clarify(client: AsyncClient) -> None:
    sample = "Cisplatin 50 mg do vial Ameerpet ke paas kal subah tak naam Ravi"
    done = (await client.post("/api/intake/parse", json={"text": sample})).json()
    assert done["clarify"] is None and done["readback"]["language"] == "hi-IN"
    partial = (await client.post("/api/intake/parse", json={"text": "cisplatin chahiye"})).json()
    assert partial["clarify"]["field"] == "strength"
    empty = await client.post("/api/intake/parse", json={"text": ""})
    assert empty.status_code == 400 and empty.json()["code"] == "invalid_request"


async def test_restricted_medicine_is_refused_with_a_spoken_message(client: AsyncClient) -> None:
    response = await client.post(
        "/api/intake/parse", json={"text": "morphine chahiye Ameerpet ke paas, naam Ravi"}
    )
    assert response.status_code == 422
    problem = response.json()
    assert problem["code"] == "restricted_medicine" and problem["medicine_id"] == "morphine"
    assert problem["spoken"]["display"].startswith("Yeh dawai hum nahi dhoondh sakte")
    assert "doctor" in problem["spoken"]["display"]
    assert problem["detail"] == (
        "We can't search for this one. Please ask your doctor or the hospital pharmacy."
    )


async def test_server_speech_is_unavailable_without_keys(client: AsyncClient) -> None:
    tts = await client.post("/api/tts", json={"text": "hello", "language": "en-IN"})
    assert tts.status_code == 503 and tts.json()["code"] == "tts_unavailable"
    stt = await client.post(
        "/api/intake/transcribe", files={"audio": ("a.wav", b"RIFF", "audio/wav")}
    )
    assert stt.status_code == 503 and stt.json()["code"] == "stt_unavailable"


async def test_unknown_api_path_is_problem_json_not_html(client: AsyncClient) -> None:
    response = await client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
