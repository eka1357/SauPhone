"""Persistent nearby-live safety state: the do-not-call list and the daily limits.

Kept in one gitignored JSON file (NEARBY_STATE_DIR, default data/runtime) so a restart does not
reset anything. Numbers are never written in clear text: each is stored as a SHA-256 digest plus
its last 4 digits (enough to recognise it in a support request, never enough to dial it).

    {
      "version": 1,
      "day": "2026-12-05",                     IST date the daily counters belong to
      "calls_today": 3, "hunts_today": 1,
      "numbers_today": {"<sha256>": 1},
      "do_not_call": {"<sha256>": {"last4": "3344", "reason": "declined", "at": "<ISO 8601>"}}
    }

Writes are synchronous and atomic (temp file + rename). They are a few hundred bytes and happen
before a dial, so the limit is on disk before the phone rings. One event loop owns the store.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

from loguru import logger

from app.core.india import mask_phone

STATE_FILE: Final = "nearby_state.json"
_VERSION: Final = 1


def number_key(e164: str) -> str:
    return hashlib.sha256(e164.strip().encode()).hexdigest()


def _empty(day: str) -> dict[str, Any]:
    return {
        "version": _VERSION,
        "day": day,
        "calls_today": 0,
        "hunts_today": 0,
        "numbers_today": {},
        "do_not_call": {},
    }


class NearbyStore:
    """Do-not-call list (forever) and per-day counters (reset at IST midnight)."""

    def __init__(
        self,
        state_dir: Path,
        *,
        tz_name: str = "Asia/Kolkata",
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._path = state_dir / STATE_FILE
        self._tz = ZoneInfo(tz_name)
        self._now = now
        self._state = self._load()

    @property
    def path(self) -> Path:
        return self._path

    def _today(self) -> str:
        return self._now().astimezone(self._tz).date().isoformat()

    def _load(self) -> dict[str, Any]:
        today = self._today()
        try:
            loaded = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return _empty(today)
        except (OSError, ValueError):
            # A damaged file must not silently drop the do-not-call list: refuse to start dialing.
            logger.error("nearby state file is unreadable; refusing to reset it")
            raise
        if not isinstance(loaded, dict):
            raise ValueError("nearby state file is not an object")
        state = _empty(str(loaded.get("day") or today))
        for key in ("calls_today", "hunts_today"):
            state[key] = int(loaded.get(key) or 0)
        for key in ("numbers_today", "do_not_call"):
            value = loaded.get(key)
            state[key] = dict(value) if isinstance(value, dict) else {}
        return state

    def _roll(self) -> None:
        today = self._today()
        if self._state["day"] != today:
            dnc = self._state["do_not_call"]
            self._state = _empty(today)
            self._state["do_not_call"] = dnc

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self._path)

    # -- do-not-call ---------------------------------------------------------------------------

    def is_do_not_call(self, e164: str) -> bool:
        return number_key(e164) in self._state["do_not_call"]

    def add_do_not_call(self, e164: str, reason: str) -> None:
        key = number_key(e164)
        if key in self._state["do_not_call"]:
            return
        self._state["do_not_call"][key] = {
            "last4": e164.strip()[-4:],
            "reason": reason,
            "at": self._now().astimezone(UTC).isoformat(),
        }
        self._save()
        logger.info("do-not-call: added {} ({})", mask_phone(e164), reason)

    def do_not_call_count(self) -> int:
        return len(self._state["do_not_call"])

    # -- daily counters ------------------------------------------------------------------------

    def calls_today(self) -> int:
        self._roll()
        return int(self._state["calls_today"])

    def hunts_today(self) -> int:
        self._roll()
        return int(self._state["hunts_today"])

    def number_calls_today(self, e164: str) -> int:
        self._roll()
        return int(self._state["numbers_today"].get(number_key(e164), 0))

    def record_call(self, e164: str) -> None:
        """Count a dial attempt (before the phone rings)."""
        self._roll()
        key = number_key(e164)
        self._state["numbers_today"][key] = int(self._state["numbers_today"].get(key, 0)) + 1
        self._state["calls_today"] = int(self._state["calls_today"]) + 1
        self._save()

    def record_hunt(self) -> None:
        self._roll()
        self._state["hunts_today"] = int(self._state["hunts_today"]) + 1
        self._save()
