"""Shared enums and terminal sets (ARCHITECTURE.md section 7).

Plain string constants keep the JSON contract (`packages/contracts/events.schema.json`) as the
single source of truth. Sets are frozen so no caller can mutate them by accident.
"""

from __future__ import annotations

from typing import Final

HUNT_DIALING: Final = "dialing"
HUNT_FOUND: Final = "found"
HUNT_EXHAUSTED: Final = "exhausted"
HUNT_CANCELLED: Final = "cancelled"
HUNT_FAILED: Final = "failed"

HUNT_TERMINAL: Final[frozenset[str]] = frozenset(
    {HUNT_FOUND, HUNT_EXHAUSTED, HUNT_CANCELLED, HUNT_FAILED}
)

CALL_QUEUED: Final = "queued"
CALL_RINGING: Final = "ringing"
CALL_TALKING: Final = "talking"
CALL_CONFIRMED: Final = "confirmed"
CALL_AVAILABLE: Final = "available"
CALL_NO_STOCK: Final = "no_stock"
CALL_NO_ANSWER: Final = "no_answer"
CALL_NO_RESULT: Final = "no_result"
CALL_NEEDS_CHECK: Final = "needs_check"
CALL_STOPPED: Final = "stopped"
CALL_FAILED: Final = "failed"

CALL_TERMINAL: Final[frozenset[str]] = frozenset(
    {
        CALL_CONFIRMED,
        CALL_AVAILABLE,
        CALL_NO_STOCK,
        CALL_NO_ANSWER,
        CALL_NO_RESULT,
        CALL_NEEDS_CHECK,
        CALL_STOPPED,
        CALL_FAILED,
    }
)

# A call in one of these states can still be stopped by early stop or cancel.
CALL_ACTIVE: Final[frozenset[str]] = frozenset({CALL_QUEUED, CALL_RINGING, CALL_TALKING})

DECISION_CONFIRMED: Final = "confirmed"
DECISION_AVAILABLE: Final = "available"
DECISION_NO_STOCK: Final = "no_stock"
DECISION_NEEDS_CHECK: Final = "needs_check"

END_COMPLETED: Final = "completed"
END_NO_ANSWER: Final = "no_answer"
END_EARLY_STOP: Final = "early_stop"
END_CANCELLED: Final = "cancelled"
END_TIMEOUT: Final = "timeout"
END_ERROR: Final = "error"

SPEAKER_AGENT: Final = "agent"
SPEAKER_SHOP: Final = "shop"
