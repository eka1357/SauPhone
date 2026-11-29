"""The demo engine must reproduce the recorded contract fixture event for event.

`packages/contracts/fixtures/hunt.found.events.json` is the full event log of the found scenario
(ARCHITECTURE.md section 5.4). Running the scenario through the real orchestrator on a virtual
clock must produce the same events, in the same order, with the same timestamps.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.core.clock import VirtualClock
from app.core.playbook import Playbook, load_playbook
from app.services.hunts import build_demo_run

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURE = REPO_ROOT / "packages" / "contracts" / "fixtures" / "hunt.found.events.json"
START = datetime(2026, 11, 26, 9, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def playbook() -> Playbook:
    return load_playbook(REPO_ROOT / "playbooks")


def _sequential_ids() -> Iterator[str]:
    counter = 0
    while True:
        counter += 1
        yield f"id{counter:03d}"


async def run_scenario(playbook: Playbook, scenario: str) -> tuple[Any, dict[str, Any]]:
    clock = VirtualClock(START)
    ids = _sequential_ids()
    run, orchestrator, workers = build_demo_run(
        playbook, scenario, clock=clock, new_id=lambda: next(ids), now=START
    )
    await orchestrator.start(workers)
    first_snapshot = run.snapshot()
    await clock.run_until_idle()
    return run, first_snapshot


def _normalize(value: Any, mapping: dict[str, str]) -> Any:
    text = json.dumps(value, ensure_ascii=False)
    for source, target in mapping.items():
        text = text.replace(source, target)
    return json.loads(text)


@pytest.mark.asyncio
async def test_found_scenario_matches_recorded_event_log(playbook: Playbook) -> None:
    run, snapshot = await run_scenario(playbook, "found")
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))["events"]

    fixture_calls = [call["id"] for call in fixture[0]["data"]["calls"]]
    ours = [call.id for call in run.calls]
    mapping_fixture = {cid: f"CALL{index}" for index, cid in enumerate(fixture_calls, start=1)}
    mapping_fixture[fixture[0]["hunt_id"]] = "HUNT"
    mapping_ours = {cid: f"CALL{index}" for index, cid in enumerate(ours, start=1)}
    mapping_ours[run.id] = "HUNT"

    expected = _normalize(fixture[1:], mapping_fixture)
    actual = _normalize(run.events, mapping_ours)
    assert len(actual) == len(expected), (len(actual), len(expected))
    for index, (got, want) in enumerate(zip(actual, expected, strict=True), start=1):
        assert got == want, f"event {index} differs:\n got  {got}\n want {want}"

    # First-connect snapshot: all calls queued, nothing dialed yet.
    expected_snapshot = _normalize(fixture[0]["data"], mapping_fixture)
    actual_snapshot = _normalize(snapshot, mapping_ours)
    assert [c["status"] for c in actual_snapshot["calls"]] == ["queued"] * 8
    assert actual_snapshot["hunt"]["request"] == expected_snapshot["hunt"]["request"]


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["found", "not_found"])
async def test_scenarios_reach_their_expected_outcome(playbook: Playbook, scenario: str) -> None:
    run, _ = await run_scenario(playbook, scenario)
    expected = playbook.scenarios[scenario]["expected"]
    scripted = playbook.scenarios[scenario]["calls"]

    assert run.status == expected["hunt_status"]
    assert run.held_quantity == expected["held_quantity"]
    assert run.finished
    assert run.summary is not None
    assert run.events[-1]["type"] == "notify.updated"
    assert run.summary["spoken"]["display"] == expected["spoken_result_hi_latn"]

    winner = next((c for c in run.calls if c.id == run.winner_call_id), None)
    assert (
        (winner.shop["id"] if winner else None) == expected["winner_shop_id"]
        if ("winner_shop_id" in expected)
        else winner is None
    )

    by_shop = {call.shop["id"]: call for call in run.calls}
    for item in scripted:
        assert by_shop[item["shop_id"]].status == item["expected_status"], item["shop_id"]
    assert all(call.terminal for call in run.calls)
    for shop_id in expected.get("stopped_shop_ids", []):
        assert by_shop[shop_id].status == "stopped"
    for shop_id in expected.get("needs_check_shop_ids", []):
        assert by_shop[shop_id].status == "needs_check"
    assert [r["name"] for r in run.summary["referrals"]] == expected["referrals"]


@pytest.mark.asyncio
async def test_never_green_without_a_verified_readback(playbook: Playbook) -> None:
    """INV-3: strip the shop's reply to the read-back and the call must not be confirmed."""
    scenario = playbook.scenarios["found"]
    sai = scenario["calls"][0]
    original = list(sai["steps"])
    try:
        sai["steps"] = [
            step
            for step in original
            if not (step["type"] == "caption" and step["text"] == "हाँ जी, बिल्कुल सही।")
        ]
        run, _ = await run_scenario(playbook, "found")
    finally:
        sai["steps"] = original
    call = next(c for c in run.calls if c.shop["id"] == "demo-sai-medicals")
    assert call.status == "needs_check"
    assert call.verification is not None
    assert "readback_not_affirmed" in call.verification["reasons"]
    assert run.winner_call_id != call.id


@pytest.mark.asyncio
async def test_cancel_stops_every_call(playbook: Playbook) -> None:
    clock = VirtualClock(START)
    ids = _sequential_ids()
    run, orchestrator, workers = build_demo_run(
        playbook, "found", clock=clock, new_id=lambda: next(ids), now=START
    )
    await orchestrator.start(workers)
    import asyncio

    async def cancel_at_ten_seconds() -> None:
        await clock.sleep_until(10_000, key=(0,))
        await orchestrator.cancel()

    task = asyncio.create_task(cancel_at_ten_seconds())
    await clock.run_until_idle()
    await task
    assert run.status == "cancelled"
    assert all(call.terminal for call in run.calls)
    assert run.finished
    cancelled_calls = [c for c in run.calls if c.end_reason == "cancelled"]
    assert cancelled_calls
