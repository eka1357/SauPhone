"""Turn "kal subah 9 baje tak" into a timezone-aware datetime (playbook `needed_by_rules`).

All requests are about the future: "kal" means tomorrow, a bare "subah" said in the afternoon means
tomorrow morning. Matching is case-insensitive and works for Hindi (Devanagari and Latin), Telugu
and English words.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, time, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from app.core.numbers import normalize_text, words

IST: Final = ZoneInfo("Asia/Kolkata")

DEFAULT_RULES: Final[dict[str, Any]] = {
    "days": {
        "aaj": 0,
        "today": 0,
        "tonight": 0,
        "आज": 0,
        "ఈరోజు": 0,
        "kal": 1,
        "tomorrow": 1,
        "कल": 1,
        "రేపు": 1,
        "parso": 2,
        "परसों": 2,
        "ఎల్లుండి": 2,
    },
    "times": {
        "subah": "09:00",
        "morning": "09:00",
        "सुबह": "09:00",
        "ఉదయం": "09:00",
        "dopahar": "13:00",
        "afternoon": "13:00",
        "दोपहर": "13:00",
        "మధ్యాహ్నం": "13:00",
        "shaam": "18:00",
        "evening": "18:00",
        "शाम": "18:00",
        "సాయంత్రం": "18:00",
        "raat": "21:00",
        "night": "21:00",
        "tonight": "21:00",
        "रात": "21:00",
        "రాత్రి": "21:00",
    },
    "explicit_hour_pattern": r"(\d{1,2})\s*(baje|bje|बजे|గంటల|am|pm)",
    "default_time": "21:00",
}

_AFTERNOON_PERIODS: Final = frozenset(
    {"dopahar", "afternoon", "दोपहर", "మధ్యాహ్నం", "shaam", "evening", "शाम", "సాయంత్రం"}
    | {"raat", "night", "tonight", "रात", "రాత్రి"}
)


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":", 1)
    return time(int(hour), int(minute))


def resolve_needed_by(
    text: str | None,
    now: datetime,
    rules: Mapping[str, Any] | None = None,
) -> datetime | None:
    """Return the deadline in IST, or None when the text names no day or time at all."""
    if not text or not text.strip():
        return None
    cfg = rules or DEFAULT_RULES
    days: Mapping[str, int] = cfg.get("days", DEFAULT_RULES["days"])
    times: Mapping[str, str] = cfg.get("times", DEFAULT_RULES["times"])
    pattern = re.compile(cfg.get("explicit_hour_pattern", DEFAULT_RULES["explicit_hour_pattern"]))
    default_time = _parse_hhmm(cfg.get("default_time", DEFAULT_RULES["default_time"]))

    now_ist = now.astimezone(IST)
    normalized = normalize_text(text)
    tokens = words(text)

    day_offset: int | None = None
    for token in tokens:
        if token in days:
            day_offset = days[token]
            break

    period_token: str | None = None
    base_time: time | None = None
    for token in tokens:
        if token in times:
            period_token = token
            base_time = _parse_hhmm(times[token])
            break

    hour: int | None = None
    explicit_pm = False
    match = pattern.search(normalized)
    if match is not None:
        hour = int(match.group(1))
        explicit_pm = match.group(2) == "pm"
    elif base_time is not None:
        lone = re.findall(r"\b(\d{1,2})\b", normalized)
        if len(lone) == 1 and 1 <= int(lone[0]) <= 12:
            hour = int(lone[0])

    if day_offset is None and base_time is None and hour is None:
        return None

    if hour is not None:
        if hour > 23:
            return None
        if explicit_pm and hour < 12 or period_token in _AFTERNOON_PERIODS and 1 <= hour < 12:
            hour += 12
        resolved_time = time(hour, 0)
    elif base_time is not None:
        resolved_time = base_time
    else:
        resolved_time = default_time

    explicit_day = day_offset is not None
    target_date = now_ist.date() + timedelta(days=day_offset or 0)
    target = datetime.combine(target_date, resolved_time, tzinfo=IST)
    if not explicit_day and target <= now_ist:
        target += timedelta(days=1)
    return target
