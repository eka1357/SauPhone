// Run with: node --test apps/voice/tests/js   (Node 22 or newer, no dependencies)
//
// Replays the recorded event log of the "found" demo hunt through the browser reducer and checks
// the invariants of docs/API_CONTRACT.md section 4 and ARCHITECTURE.md section 8 (INV-3).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  allCallsTerminal,
  applyEvent,
  emptyState,
  formatClock,
  isFinished,
  secondsBetween,
} from "../../app/static/reducer.js";

const fixture = new URL(
  "../../../../packages/contracts/fixtures/hunt.found.events.json",
  import.meta.url,
);
const { events } = JSON.parse(readFileSync(fileURLToPath(fixture), "utf-8"));

function replay(list, start = emptyState()) {
  return list.reduce((state, event) => applyEvent(state, event), start);
}

test("the fixture is a full hunt: snapshot first, strictly increasing seq", () => {
  assert.equal(events[0].type, "hunt.snapshot");
  for (let i = 1; i < events.length; i += 1) {
    assert.ok(events[i].seq > events[i - 1].seq, `seq not increasing at index ${i}`);
  }
});

test("replaying every event ends in a finished, found hunt", () => {
  const state = replay(events);
  assert.equal(state.hunt.status, "found");
  assert.equal(state.hunt.held_quantity, 2);
  assert.equal(state.calls.length, 8);
  assert.ok(allCallsTerminal(state));
  assert.ok(isFinished(state));
  assert.equal(state.notify.status, "sent");
  assert.equal(state.lastSeq, events[events.length - 1].seq);
  assert.ok(state.hunt.summary.spoken.text.length > 0);
});

test("INV-3: a call is confirmed only with an affirmed read-back and matching numbers", () => {
  const state = replay(events);
  const confirmed = state.calls.filter((call) => call.status === "confirmed");
  assert.equal(confirmed.length, 1);
  for (const call of confirmed) {
    assert.equal(call.verification.decision, "confirmed");
    assert.equal(call.verification.deterministic.readback_affirmed, true);
    assert.equal(call.verification.deterministic.numbers_match, true);
    assert.equal(call.result.readback_confirmed, true);
  }
  const winner = state.calls.find((call) => call.id === state.hunt.winner_call_id);
  assert.equal(winner.status, "confirmed");
});

test("a stopped call never counts as confirmed", () => {
  const state = replay(events);
  const stopped = state.calls.filter((call) => call.status === "stopped");
  assert.ok(stopped.length >= 1);
  for (const call of stopped) {
    assert.notEqual(call.verification.decision, "confirmed");
    assert.equal(call.end_reason, "early_stop");
  }
});

test("applying events twice, or out of order, changes nothing", () => {
  const once = replay(events);
  const twice = replay([...events, ...events]);
  assert.deepEqual(twice, once);
  const midway = replay(events.slice(0, 40));
  const stale = applyEvent(midway, events[10]);
  assert.equal(stale, midway, "an old event must return the same state object");
});

test("a reconnect snapshot taken midway ends in the same place", () => {
  const midway = replay(events.slice(0, 50));
  const snapshotEvent = {
    v: 1,
    seq: midway.lastSeq,
    type: "hunt.snapshot",
    at: events[49].at,
    hunt_id: events[0].hunt_id,
    data: { hunt: midway.hunt, calls: midway.calls, last_seq: midway.lastSeq },
  };
  const resumed = replay(
    events.filter((event) => event.seq > midway.lastSeq),
    applyEvent(emptyState(), snapshotEvent),
  );
  const full = replay(events);
  assert.equal(resumed.hunt.status, full.hunt.status);
  assert.equal(resumed.hunt.held_quantity, full.hunt.held_quantity);
  assert.deepEqual(
    resumed.calls.map((call) => [call.id, call.status]),
    full.calls.map((call) => [call.id, call.status]),
  );
  assert.deepEqual(resumed.calls.map((c) => c.captions.length), full.calls.map((c) => c.captions.length));
});

test("a caption delivered twice is shown once", () => {
  const caption = events.find((event) => event.type === "call.caption");
  const snapshot = events[0];
  const first = applyEvent(applyEvent(emptyState(), snapshot), caption);
  const again = applyEvent(first, { ...caption, seq: caption.seq + 1000 });
  const call = again.calls.find((c) => c.id === caption.data.call_id);
  assert.equal(call.captions.filter((c) => c.caption_id === caption.data.caption_id).length, 1);
});

test("clock helpers", () => {
  assert.equal(formatClock(0), "00:00");
  assert.equal(formatClock(65.9), "01:05");
  assert.equal(formatClock(-3), "00:00");
  assert.equal(secondsBetween("2026-11-26T09:00:00Z", "2026-11-26T09:00:25Z"), 25);
  assert.equal(secondsBetween(null, "2026-11-26T09:00:25Z"), 0);
});
