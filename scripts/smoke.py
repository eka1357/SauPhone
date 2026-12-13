#!/usr/bin/env python3
"""End-to-end smoke test of a running Sau Phone demo. Standard library only, no keys.

    python scripts/smoke.py                       # http://127.0.0.1:8000
    python scripts/smoke.py http://localhost:8011

Checks: the page and /healthz are up, the intake parser understands the sample sentence, a demo hunt
runs to the end over Server-Sent Events, and the result obeys the safety rules (a shop is
"confirmed" only after a verified read-back; the other calls are stopped early). Exit code 0 means
everything passed. Used by the Docker smoke workflow and handy before recording the demo.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
SPEED = 8.0  # replay fast: the whole hunt takes about four seconds
failures: list[str] = []


def check(ok: bool, message: str) -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {message}")
    if not ok:
        failures.append(message)


def call(method: str, path: str, body: dict[str, Any] | None = None, *, headers: dict[str, str] | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def wait_until_up(seconds: int = 90) -> None:
    deadline = time.monotonic() + seconds
    last = ""
    while time.monotonic() < deadline:
        try:
            if call("GET", "/healthz").get("status") == "ok":
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            last = str(exc)
        time.sleep(1)
    raise SystemExit(f"server at {BASE} did not become healthy in {seconds}s ({last})")


def read_events(stream_url: str, timeout_s: int = 120) -> list[dict[str, Any]]:
    """Read the SSE stream until the server closes it, return the event envelopes."""
    events: list[dict[str, Any]] = []
    request = urllib.request.Request(BASE + stream_url, headers={"Accept": "text/event-stream"})
    deadline = time.monotonic() + timeout_s
    with urllib.request.urlopen(request, timeout=30) as response:
        data_lines: list[str] = []
        for raw in response:
            line = raw.decode("utf-8").rstrip("\r\n")
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))
            elif line == "" and data_lines:
                events.append(json.loads("\n".join(data_lines)))
                data_lines = []
                if events[-1]["type"] == "notify.updated":
                    break
            if time.monotonic() > deadline:
                raise SystemExit("hunt did not finish in time")
    return events


def run_hunt(scenario: str, utterance: str) -> list[dict[str, Any]]:
    parsed = call("POST", "/api/intake/parse", {"text": utterance, "language": "hi-IN"})
    check(parsed["clarify"] is None and not parsed["missing"], f"{scenario}: sentence understood without questions")
    created = call(
        "POST",
        "/api/hunts",
        {"playbook": "medicine_hunt", "mode": "demo", "scenario": scenario, "request": parsed["request"], "speed": SPEED},
        headers={"Idempotency-Key": f"smoke-{scenario}-{int(time.time())}"},
    )
    check(created["status"] == "dialing" and created["stream_url"].startswith("/api/hunts/"), f"{scenario}: hunt created")
    events = read_events(created["stream_url"])
    seqs = [event["seq"] for event in events]
    check(events[0]["type"] == "hunt.snapshot", f"{scenario}: stream starts with a snapshot")
    check(all(b > a for a, b in zip(seqs, seqs[1:], strict=False)), f"{scenario}: seq strictly increases ({len(events)} events)")
    return events


def final_state(events: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    snapshot = events[0]["data"]
    calls = {c["id"]: c for c in snapshot["calls"]}
    hunt = snapshot["hunt"]
    for event in events[1:]:
        data = event["data"]
        if event["type"] == "hunt.updated":
            hunt = {**hunt, **{k: data[k] for k in ("status", "held_quantity", "winner_call_id", "summary")}}
        elif event["type"] == "call.updated":
            calls[data["call_id"]] = {**calls[data["call_id"]], "status": data["status"], "end_reason": data["end_reason"]}
        elif event["type"] == "call.result":
            calls[data["call_id"]] = {**calls[data["call_id"]], "status": data["status"], "result": data["result"], "verification": data["verification"]}
    return hunt, calls


def main() -> int:
    print(f"Sau Phone smoke test against {BASE}")
    wait_until_up()
    check(True, "server is healthy")

    page = urllib.request.urlopen(BASE + "/", timeout=20).read().decode("utf-8")
    check("Sau Phone" in page and "app.js" in page, "demo page is served")

    config = call("GET", "/api/config")
    scenarios = {s["id"]: s for s in config["demo_scenarios"]}
    check(config["mode"] == "demo" and not config["live_available"], "runs in demo mode, live calling is off")
    check({"found", "not_found", "provider_down"} <= set(scenarios), "all three demo scenarios are available")

    found = run_hunt("found", scenarios["found"]["sample_utterance"])
    hunt, calls = final_state(found)
    check(hunt["status"] == "found" and hunt["held_quantity"] == 2, "found: two vials held")
    winner = calls.get(hunt["winner_call_id"], {})
    verification = winner.get("verification") or {}
    check(winner.get("status") == "confirmed", "found: the winner is confirmed")
    check(
        (verification.get("deterministic") or {}).get("readback_affirmed") is True
        and (verification.get("deterministic") or {}).get("numbers_match") is True,
        "found: confirmed only after an affirmed read-back with matching numbers (INV-3)",
    )
    check(
        sum(1 for c in calls.values() if c["status"] == "confirmed") == 1
        and any(c["status"] == "stopped" and c.get("end_reason") == "early_stop" for c in calls.values()),
        "found: exactly one confirmed shop and the other calls were stopped early",
    )
    check(bool((hunt["summary"] or {}).get("spoken", {}).get("text")), "found: a spoken result is ready")
    check(found[-1]["type"] == "notify.updated", "found: the user is notified last")

    missing = run_hunt("not_found", scenarios["not_found"]["sample_utterance"])
    hunt, calls = final_state(missing)
    check(hunt["status"] == "exhausted" and hunt["held_quantity"] == 0, "not_found: nothing held")
    check(not any(c["status"] == "confirmed" for c in calls.values()), "not_found: no shop shown as confirmed")

    down = call("POST", "/api/hunts", {"mode": "demo", "scenario": "provider_down", "speed": SPEED})
    hunt, calls = final_state(read_events(down["stream_url"]))
    check(hunt["status"] == "failed" and not hunt["winner_call_id"], "provider_down: no stock claim")
    check(
        len(calls) == 8 and all(c["worker"] == "demo" and c["status"] == "failed" for c in calls.values()),
        "provider_down: simulated failures only",
    )
    check(
        hunt["summary"]["spoken"]["text"] == "We couldn't place the calls right now.",
        "provider_down: plain-language fallback",
    )

    restricted = None
    try:
        call("POST", "/api/intake/parse", {"text": "morphine chahiye Ameerpet ke paas, naam Ravi"})
    except urllib.error.HTTPError as exc:
        restricted = exc.code
    check(restricted == 422, "restricted medicines are refused (INV-7)")

    print()
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
