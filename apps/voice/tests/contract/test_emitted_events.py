"""Every event the engine emits validates against `packages/contracts/events.schema.json`.

Runs both demo scenarios end to end on the virtual clock (API_CONTRACT.md section 5).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from app.core.clock import VirtualClock
from app.core.playbook import load_playbook
from app.services.hunts import build_demo_run
from app.settings import REPO_ROOT

SCHEMA = json.loads(
    (REPO_ROOT / "packages" / "contracts" / "events.schema.json").read_text(encoding="utf-8")
)
FIXTURES = REPO_ROOT / "packages" / "contracts" / "fixtures"


async def _run(scenario: str) -> list[dict[str, Any]]:
    """Events of one scenario, framed by the first-connect and the last-state snapshots."""
    playbook = load_playbook(REPO_ROOT / "playbooks")
    start = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    clock = VirtualClock(start)
    run, orchestrator, workers = build_demo_run(playbook, scenario, clock=clock, now=start)
    await orchestrator.start(workers)
    first = run.snapshot_event(start)
    await clock.run_until_idle()
    return [first, *run.events, run.snapshot_event(clock.wall_now())]


@pytest.mark.parametrize("scenario", ["found", "not_found"])
async def test_every_emitted_event_matches_the_schema(scenario: str) -> None:
    validator = Draft202012Validator(SCHEMA)
    events = await _run(scenario)
    assert len(events) > 20
    for event in events:
        errors = sorted(validator.iter_errors(event), key=lambda e: list(e.path))
        assert not errors, f"{event['type']} seq {event['seq']}: {errors[0].message}"
    assert events[-2]["type"] == "notify.updated"


async def test_provider_down_validates_without_synthetic_stock() -> None:
    validator = Draft202012Validator(SCHEMA)
    events = await _run("provider_down")
    for event in events:
        validator.validate(event)
    assert [e["type"] for e in events].count("call.updated") == 8
    assert all(e["type"] != "call.result" for e in events)


def test_recorded_fixtures_still_validate() -> None:
    validator = Draft202012Validator(SCHEMA)
    for name in ("events.examples.json", "hunt.found.events.json"):
        data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        envelopes = data["events"] if isinstance(data, dict) else data
        assert envelopes
        for envelope in envelopes:
            validator.validate(envelope)
