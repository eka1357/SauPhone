// Pure event reducer for one hunt (API_CONTRACT.md section 4). No DOM, so Node can test it.
//
// State shape: { hunt, calls, notify, lastSeq }. Applying the same event twice, or an older one,
// changes nothing (clients may see events twice after a reconnect).

export const CALL_TERMINAL = new Set([
  "confirmed",
  "available",
  "no_stock",
  "no_answer",
  "no_result",
  "needs_check",
  "stopped",
  "failed",
]);
export const HUNT_TERMINAL = new Set(["found", "exhausted", "cancelled", "failed"]);

export function emptyState() {
  return { hunt: null, calls: [], notify: null, lastSeq: -1 };
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function findCall(state, callId) {
  return state.calls.find((call) => call.id === callId);
}

export function allCallsTerminal(state) {
  return state.calls.length > 0 && state.calls.every((call) => CALL_TERMINAL.has(call.status));
}

/** True once the server has nothing more to say: the stream closes after this. */
export function isFinished(state) {
  const hunt = state.hunt;
  return Boolean(hunt && HUNT_TERMINAL.has(hunt.status) && hunt.summary && allCallsTerminal(state));
}

export function applyEvent(state, event) {
  if (event.type === "hunt.snapshot") {
    if (event.seq < state.lastSeq) return state;
    const snapshot = clone(event.data);
    return {
      hunt: snapshot.hunt,
      calls: snapshot.calls,
      notify: state.notify,
      lastSeq: event.seq,
    };
  }
  if (!state.hunt || event.seq <= state.lastSeq) return state;

  const next = { ...state, hunt: { ...state.hunt }, calls: state.calls.map((c) => ({ ...c })) };
  const data = event.data;
  switch (event.type) {
    case "hunt.updated": {
      next.hunt.status = data.status;
      next.hunt.held_quantity = data.held_quantity;
      next.hunt.winner_call_id = data.winner_call_id;
      next.hunt.summary = data.summary ?? null;
      if (HUNT_TERMINAL.has(data.status) && !next.hunt.ended_at) next.hunt.ended_at = event.at;
      break;
    }
    case "call.updated": {
      const call = findCall(next, data.call_id);
      if (call) {
        for (const key of ["status", "end_reason", "line_wait", "language", "dialed_at", "answered_at", "ended_at"]) {
          if (key in data) call[key] = data[key];
        }
        if (data.line_wait) call.line_wait_since = call.line_wait_since ?? event.at;
        else call.line_wait_since = null;
      }
      break;
    }
    case "call.caption": {
      const call = findCall(next, data.call_id);
      if (call && !call.captions.some((c) => c.caption_id === data.caption_id)) {
        call.captions = [
          ...call.captions,
          {
            caption_id: data.caption_id,
            speaker: data.speaker,
            text: data.text,
            text_en: data.text_en ?? null,
            language: data.language,
            at: data.at,
          },
        ];
      }
      break;
    }
    case "call.result": {
      const call = findCall(next, data.call_id);
      if (call) {
        call.status = data.status;
        call.result = data.result;
        call.verification = data.verification;
      }
      break;
    }
    case "notify.updated": {
      next.notify = data;
      break;
    }
    default:
      return state;
  }
  next.lastSeq = event.seq;
  return next;
}

/** Whole seconds between two RFC 3339 timestamps (never negative). */
export function secondsBetween(from, to) {
  if (!from || !to) return 0;
  return Math.max(0, Math.round((Date.parse(to) - Date.parse(from)) / 1000));
}

export function formatClock(totalSeconds) {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const minutes = Math.floor(seconds / 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}
