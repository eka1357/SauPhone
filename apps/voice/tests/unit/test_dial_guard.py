"""Table tests covering all five INV-1 dial_guard conditions and allowlist CSV validation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.core.dial_guard import (
    DialCounters,
    DialPolicy,
    ShopRecord,
    can_dial,
    parse_allowlist_csv,
)
from app.settings import REPO_ROOT

IST = ZoneInfo("Asia/Kolkata")
VALID_NOW_IST = datetime(2026, 11, 26, 14, 0, tzinfo=IST)


def _valid_policy(**overrides: object) -> DialPolicy:
    base = {
        "app_mode": "live",
        "live_dial_enabled": True,
        "allow_non_indian_test_numbers": False,
        "call_window_start": "09:00",
        "call_window_end": "21:30",
        "tz_name": "Asia/Kolkata",
        "max_live_calls_per_day": 60,
        "max_calls_per_shop_per_day": 3,
        "max_concurrent_calls": 3,
    }
    base.update(overrides)
    return DialPolicy(**base)  # type: ignore[arg-type]


def _valid_shop(**overrides: object) -> ShopRecord:
    base = {
        "shop_id": "vol-01",
        "name": "Volunteer Shop One",
        "area": "Ameerpet",
        "address": "Team table A",
        "lat": 17.4371,
        "lng": 78.4479,
        "languages": ("hi-IN", "te-IN"),
        "phone_e164": "+919876543210",
        "allowlisted": True,
        "consent_by": "Volunteer Name",
        "consent_at": "2026-11-26T10:00:00+05:30",
        "consent_note": "Agreed in person until 13 Dec 2026",
        "do_not_call": False,
    }
    base.update(overrides)
    return ShopRecord(**base)  # type: ignore[arg-type]


# Condition 1: mode, live_dial_enabled, and kill_switch_active
@pytest.mark.parametrize(
    ("app_mode", "live_dial_enabled", "kill_switch", "expected_allowed", "expected_reason"),
    [
        ("live", True, False, True, "ok"),
        ("demo", True, False, False, "app_mode_not_live"),
        ("live", False, False, False, "live_dial_disabled"),
        ("live", True, True, False, "kill_switch_active"),
        ("demo", False, True, False, "app_mode_not_live"),
    ],
)
def test_condition_1_mode_flags_and_kill_switch(
    app_mode: str,
    live_dial_enabled: bool,
    kill_switch: bool,
    expected_allowed: bool,
    expected_reason: str,
) -> None:
    decision = can_dial(
        _valid_shop(),
        VALID_NOW_IST,
        DialCounters(kill_switch_active=kill_switch),
        _valid_policy(app_mode=app_mode, live_dial_enabled=live_dial_enabled),
    )
    assert decision.allowed is expected_allowed
    assert decision.reason == expected_reason


# Condition 2: allowlisted, consent_by, consent_at, and do_not_call
@pytest.mark.parametrize(
    ("allowlisted", "consent_by", "consent_at", "do_not_call", "expected_allowed", "reason"),
    [
        (True, "Owner", "2026-11-26T10:00:00+05:30", False, True, "ok"),
        (False, "Owner", "2026-11-26T10:00:00+05:30", False, False, "shop_not_allowlisted"),
        (True, "", "2026-11-26T10:00:00+05:30", False, False, "consent_by_missing"),
        (True, "   ", "2026-11-26T10:00:00+05:30", False, False, "consent_by_missing"),
        (True, "Owner", "", False, False, "consent_at_missing"),
        (True, "Owner", "not-a-timestamp", False, False, "consent_at_invalid"),
        (True, "Owner", "2026-11-26T10:00:00", False, False, "consent_at_invalid"),
        (True, "Owner", "2026-11-26T10:00:00+05:30", True, False, "shop_do_not_call"),
    ],
)
def test_condition_2_allowlist_consent_and_do_not_call(
    allowlisted: bool,
    consent_by: str,
    consent_at: str,
    do_not_call: bool,
    expected_allowed: bool,
    reason: str,
) -> None:
    shop = _valid_shop(
        allowlisted=allowlisted,
        consent_by=consent_by,
        consent_at=consent_at,
        do_not_call=do_not_call,
    )
    decision = can_dial(shop, VALID_NOW_IST, DialCounters(), _valid_policy())
    assert decision.allowed is expected_allowed
    assert decision.reason == reason


# Condition 3: Indian mobile regex + ALLOW_NON_INDIAN_TEST_NUMBERS exception
@pytest.mark.parametrize(
    ("phone_e164", "allow_non_indian", "expected_allowed", "expected_reason"),
    [
        ("+916000000001", False, True, "ok"),
        ("+917123456789", False, True, "ok"),
        ("+918123456789", False, True, "ok"),
        ("+919876543210", False, True, "ok"),
        ("+910000000001", False, False, "invalid_indian_mobile"),
        ("+910000000001", True, False, "invalid_indian_mobile"),
        ("+915999999999", False, False, "invalid_indian_mobile"),
        ("+91987654321", False, False, "invalid_indian_mobile"),
        ("+9198765432101", False, False, "invalid_indian_mobile"),
        ("9876543210", False, False, "invalid_phone_format"),
        ("+14155551234", False, False, "non_indian_number_not_allowed"),
        ("+14155551234", True, True, "ok"),
        ("invalid", True, False, "invalid_phone_format"),
    ],
)
def test_condition_3_phone_regex_and_non_indian_exception(
    phone_e164: str,
    allow_non_indian: bool,
    expected_allowed: bool,
    expected_reason: str,
) -> None:
    decision = can_dial(
        _valid_shop(phone_e164=phone_e164),
        VALID_NOW_IST,
        DialCounters(),
        _valid_policy(allow_non_indian_test_numbers=allow_non_indian),
    )
    assert decision.allowed is expected_allowed
    assert decision.reason == expected_reason


# Condition 4: IST call window edges (08:59, 09:00, 21:30, 21:31 IST)
@pytest.mark.parametrize(
    ("now_dt", "expected_allowed", "expected_reason"),
    [
        (datetime(2026, 11, 26, 8, 59, tzinfo=IST), False, "outside_call_window"),
        (datetime(2026, 11, 26, 9, 0, tzinfo=IST), True, "ok"),
        (datetime(2026, 11, 26, 14, 30, tzinfo=IST), True, "ok"),
        (datetime(2026, 11, 26, 21, 30, tzinfo=IST), True, "ok"),
        (datetime(2026, 11, 26, 21, 31, tzinfo=IST), False, "outside_call_window"),
        # 03:30 UTC == 09:00 IST -> inside window
        (datetime(2026, 11, 26, 3, 30, tzinfo=UTC), True, "ok"),
        # 03:29 UTC == 08:59 IST -> outside window
        (datetime(2026, 11, 26, 3, 29, tzinfo=UTC), False, "outside_call_window"),
        # Naive timestamp must be rejected
        (datetime(2026, 11, 26, 14, 0), False, "timestamp_missing_timezone"),
    ],
)
def test_condition_4_ist_call_window(
    now_dt: datetime,
    expected_allowed: bool,
    expected_reason: str,
) -> None:
    decision = can_dial(_valid_shop(), now_dt, DialCounters(), _valid_policy())
    assert decision.allowed is expected_allowed
    assert decision.reason == expected_reason


# Condition 5: daily, per-shop, and concurrency caps
@pytest.mark.parametrize(
    ("calls_today", "shop_calls_today", "active_calls", "expected_allowed", "expected_reason"),
    [
        (0, 0, 0, True, "ok"),
        (59, 2, 2, True, "ok"),
        (60, 0, 0, False, "daily_call_cap_reached"),
        (65, 0, 0, False, "daily_call_cap_reached"),
        (5, 3, 0, False, "shop_daily_cap_reached"),
        (5, 0, 3, False, "max_concurrent_calls_reached"),
    ],
)
def test_condition_5_caps(
    calls_today: int,
    shop_calls_today: int,
    active_calls: int,
    expected_allowed: bool,
    expected_reason: str,
) -> None:
    counters = DialCounters(
        calls_today=calls_today,
        shop_calls_today=shop_calls_today,
        active_calls=active_calls,
    )
    decision = can_dial(_valid_shop(), VALID_NOW_IST, counters, _valid_policy())
    assert decision.allowed is expected_allowed
    assert decision.reason == expected_reason


def test_parse_allowlist_rejects_example_placeholders() -> None:
    example_path: Path = REPO_ROOT / "data" / "allowlist.example.csv"
    result = parse_allowlist_csv(example_path.read_text(encoding="utf-8"))
    assert result.shops == {}
    assert len(result.rejected) == 3
    assert all(row.reason == "invalid_indian_mobile" for row in result.rejected)


def test_parse_allowlist_loads_valid_and_rejects_missing_consent() -> None:
    header = (
        "shop_id,name,area,address,lat,lng,languages,"
        "phone_e164,consent_by,consent_at,consent_note\n"
    )
    row1 = (
        "vol-01,Shop One,Ameerpet,Addr,17.4,78.4,hi-IN|en-IN,"
        "+919876543210,Owner,2026-11-26T10:00:00+05:30,ok\n"
    )
    row2 = (
        "vol-02,Shop Two,Ameerpet,Addr,17.4,78.4,hi-IN,"
        "+919876543211,,2026-11-26T10:00:00+05:30,missing by\n"
    )
    row3 = "vol-03,Shop Three,Ameerpet,Addr,17.4,78.4,hi-IN,+919876543212,Owner,,missing at\n"
    csv_text = header + row1 + row2 + row3
    result = parse_allowlist_csv(csv_text)
    assert list(result.shops.keys()) == ["vol-01"]
    assert result.shops["vol-01"].languages == ("hi-IN", "en-IN")
    assert [(r.shop_id, r.reason) for r in result.rejected] == [
        ("vol-02", "consent_by_missing"),
        ("vol-03", "consent_at_missing"),
    ]
