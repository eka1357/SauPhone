"""Demo and hybrid outputs are pinned: new modes must not change them.

`tests/fixtures/pinned_outputs.json` was written from `main` before nearby-live existed. It holds
every event of both demo scenarios (deterministic ids, virtual clock) and the fixed lines and call
prompt a hybrid live call speaks in each language. Regenerate it only for a deliberate change:

    PYTHONPATH=. uv run python tests/unit/test_modes_unchanged.py   (from apps/voice)
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import Any

from app.core.clock import VirtualClock
from app.core.playbook import load_playbook
from app.services.hunts import build_demo_run
from app.settings import REPO_ROOT
from app.voice.context import build_test_context, render_call_prompt
from app.voice.lines import early_stop_for, goodbye_for, greeting_for, idle_check_for

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "pinned_outputs.json"
HYBRID_LANGUAGES = ("hi-IN", "te-IN", "en-IN")


async def _demo_events(scenario: str) -> list[dict[str, Any]]:
    playbook = load_playbook(REPO_ROOT / "playbooks")
    start = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    clock = VirtualClock(start)
    counter = count(1)
    run, orchestrator, workers = build_demo_run(
        playbook,
        scenario,
        clock=clock,
        now=start,
        new_id=lambda: f"ID{next(counter):04d}",
    )
    await orchestrator.start(workers)
    await clock.run_until_idle()
    return [*run.events, run.snapshot_event(clock.wall_now())]


def _hybrid_lines() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for language in HYBRID_LANGUAGES:
        ctx = build_test_context(language=language)
        out[language] = {
            "greeting": greeting_for(ctx),
            "goodbye": goodbye_for(ctx),
            "idle_check": idle_check_for(ctx),
            "early_stop": early_stop_for(ctx),
            "call_prompt": render_call_prompt(ctx),
        }
    return out


async def build_pinned() -> dict[str, Any]:
    return {
        "demo": {name: await _demo_events(name) for name in ("found", "not_found")},
        "hybrid_lines": _hybrid_lines(),
    }


async def test_demo_event_streams_are_unchanged() -> None:
    pinned = json.loads(FIXTURE.read_text(encoding="utf-8"))
    current = await build_pinned()
    for scenario in ("found", "not_found"):
        assert current["demo"][scenario] == pinned["demo"][scenario], scenario


async def test_hybrid_call_lines_and_prompt_are_unchanged() -> None:
    pinned = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert _hybrid_lines() == pinned["hybrid_lines"]


if __name__ == "__main__":
    import asyncio

    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    data = asyncio.run(build_pinned())
    FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {FIXTURE}")
