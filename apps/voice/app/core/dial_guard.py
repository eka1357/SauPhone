"""Pure INV-1 dial guard and allowlist CSV validation (SECURITY.md section 4)."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime, time
from typing import Protocol
from zoneinfo import ZoneInfo

_INDIAN_MOBILE_RE = re.compile(r"^\+91[6-9]\d{9}$")
_INDIAN_NATIONAL_RE = re.compile(r"^\+91[1-9]\d{9}$")
_INDIAN_TOLL_FREE_RE = re.compile(r"^\+91(1800|1860)")

# nearby-live hard limits (not configurable): one call per shop number per IST day, and never more
# than 8 calls at the same time whatever MAX_CONCURRENT_CALLS says.
NEARBY_MAX_CALLS_PER_NUMBER_PER_DAY = 1
NEARBY_MAX_CONCURRENT_CALLS = 8
_INTL_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")


class DialSettingsProtocol(Protocol):
    """Settings subset needed by the pure dial guard."""

    @property
    def app_mode(self) -> str: ...

    @property
    def live_dial_enabled(self) -> bool: ...

    @property
    def allow_non_indian_test_numbers(self) -> bool: ...

    @property
    def call_window_start(self) -> str: ...

    @property
    def call_window_end(self) -> str: ...

    @property
    def tz_name(self) -> str: ...

    @property
    def max_live_calls_per_day(self) -> int: ...

    @property
    def max_calls_per_shop_per_day(self) -> int: ...

    @property
    def max_concurrent_calls(self) -> int: ...


@dataclass(frozen=True, slots=True)
class DialPolicy:
    """Explicit pure policy object for tests and callers."""

    app_mode: str = "demo"
    live_dial_enabled: bool = False
    allow_non_indian_test_numbers: bool = False
    call_window_start: str = "09:00"
    call_window_end: str = "21:30"
    tz_name: str = "Asia/Kolkata"
    max_live_calls_per_day: int = 60
    max_calls_per_shop_per_day: int = 3
    max_concurrent_calls: int = 3


@dataclass(frozen=True, slots=True)
class ShopRecord:
    """Allowlisted or demo shop record evaluated by the dial guard."""

    shop_id: str
    name: str
    area: str
    address: str
    lat: float
    lng: float
    languages: tuple[str, ...]
    phone_e164: str
    allowlisted: bool
    consent_by: str
    consent_at: str
    consent_note: str
    do_not_call: bool = False


@dataclass(frozen=True, slots=True)
class DialCounters:
    """Runtime dialing counters and kill-switch state."""

    calls_today: int = 0
    shop_calls_today: int = 0
    active_calls: int = 0
    kill_switch_active: bool = False


@dataclass(frozen=True, slots=True)
class DialDecision:
    """Result of evaluating INV-1 dialing rules."""

    allowed: bool
    reason: str


@dataclass(frozen=True, slots=True)
class RejectedAllowlistRow:
    """An allowlist CSV row rejected during validation."""

    row: int
    shop_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class AllowlistLoadResult:
    """Validated shops and rejected rows parsed from allowlist CSV text."""

    shops: dict[str, ShopRecord]
    rejected: tuple[RejectedAllowlistRow, ...]


def validate_phone_e164(phone_e164: str, allow_non_indian_test_numbers: bool) -> str | None:
    """Return None if phone_e164 is allowed, else a refusal reason."""
    cleaned = phone_e164.strip()
    if not _INTL_E164_RE.match(cleaned):
        return "invalid_phone_format"
    if cleaned.startswith("+91"):
        if not _INDIAN_MOBILE_RE.match(cleaned):
            return "invalid_indian_mobile"
        return None
    if not allow_non_indian_test_numbers:
        return "non_indian_number_not_allowed"
    return None


def _is_valid_iso_timestamp(value: str) -> bool:
    raw = value.strip()
    if not raw:
        return False
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _parse_hhmm(value: str) -> time:
    hour_str, minute_str = value.strip().split(":", 1)
    return time(int(hour_str), int(minute_str))


def can_dial(
    shop: ShopRecord,
    now_ist: datetime,
    counters: DialCounters,
    settings: DialSettingsProtocol,
) -> DialDecision:
    """Evaluate all five INV-1 conditions from SECURITY.md section 4."""
    # Condition 1: mode, both live flags, and kill switch
    if settings.app_mode != "live":
        return DialDecision(allowed=False, reason="app_mode_not_live")
    if not settings.live_dial_enabled:
        return DialDecision(allowed=False, reason="live_dial_disabled")
    if counters.kill_switch_active:
        return DialDecision(allowed=False, reason="kill_switch_active")

    # Condition 2: allowlist, recorded consent, and do_not_call
    if not shop.allowlisted:
        return DialDecision(allowed=False, reason="shop_not_allowlisted")
    if not shop.consent_by.strip():
        return DialDecision(allowed=False, reason="consent_by_missing")
    if not shop.consent_at.strip():
        return DialDecision(allowed=False, reason="consent_at_missing")
    if not _is_valid_iso_timestamp(shop.consent_at):
        return DialDecision(allowed=False, reason="consent_at_invalid")
    if shop.do_not_call:
        return DialDecision(allowed=False, reason="shop_do_not_call")

    # Condition 3: valid Indian mobile regex (+91[6-9]\d{9}), optional non-Indian test exception
    phone_error = validate_phone_e164(shop.phone_e164, settings.allow_non_indian_test_numbers)
    if phone_error is not None:
        return DialDecision(allowed=False, reason=phone_error)

    # Condition 4: inside IST call window
    if now_ist.tzinfo is None:
        return DialDecision(allowed=False, reason="timestamp_missing_timezone")
    local_now = now_ist.astimezone(ZoneInfo(settings.tz_name))
    start_time = _parse_hhmm(settings.call_window_start)
    end_time = _parse_hhmm(settings.call_window_end)
    current_time = local_now.time().replace(tzinfo=None)
    if not (start_time <= current_time <= end_time):
        return DialDecision(allowed=False, reason="outside_call_window")

    # Condition 5: global daily, per-shop daily, and concurrency caps
    if counters.calls_today >= settings.max_live_calls_per_day:
        return DialDecision(allowed=False, reason="daily_call_cap_reached")
    if counters.shop_calls_today >= settings.max_calls_per_shop_per_day:
        return DialDecision(allowed=False, reason="shop_daily_cap_reached")
    if counters.active_calls >= settings.max_concurrent_calls:
        return DialDecision(allowed=False, reason="max_concurrent_calls_reached")

    return DialDecision(allowed=True, reason="ok")


def parse_allowlist_csv(
    csv_text: str,
    *,
    allow_non_indian_test_numbers: bool = False,
) -> AllowlistLoadResult:
    """Parse allowlist CSV text, rejecting rows without consent or with invalid numbers."""
    reader = csv.DictReader(io.StringIO(csv_text))
    shops: dict[str, ShopRecord] = {}
    rejected: list[RejectedAllowlistRow] = []

    for row_num, raw in enumerate(reader, start=2):
        if not any((v or "").strip() for v in raw.values()):
            continue

        shop_id = (raw.get("shop_id") or "").strip()
        name = (raw.get("name") or "").strip()
        area = (raw.get("area") or "").strip()
        address = (raw.get("address") or "").strip()
        phone = (raw.get("phone_e164") or "").strip()
        consent_by = (raw.get("consent_by") or "").strip()
        consent_at = (raw.get("consent_at") or "").strip()
        consent_note = (raw.get("consent_note") or "").strip()
        do_not_call_raw = (raw.get("do_not_call") or "").strip().lower()
        do_not_call = do_not_call_raw in {"1", "true", "yes"}

        if not shop_id:
            rejected.append(RejectedAllowlistRow(row=row_num, shop_id="", reason="shop_id_missing"))
            continue
        if not consent_by:
            rejected.append(
                RejectedAllowlistRow(row=row_num, shop_id=shop_id, reason="consent_by_missing")
            )
            continue
        if not consent_at:
            rejected.append(
                RejectedAllowlistRow(row=row_num, shop_id=shop_id, reason="consent_at_missing")
            )
            continue
        if not _is_valid_iso_timestamp(consent_at):
            rejected.append(
                RejectedAllowlistRow(row=row_num, shop_id=shop_id, reason="consent_at_invalid")
            )
            continue

        phone_err = validate_phone_e164(phone, allow_non_indian_test_numbers)
        if phone_err is not None:
            rejected.append(RejectedAllowlistRow(row=row_num, shop_id=shop_id, reason=phone_err))
            continue

        raw_langs = (raw.get("languages") or "").strip()
        languages = tuple(part.strip() for part in raw_langs.split("|") if part.strip()) or (
            "hi-IN",
        )
        try:
            lat = float((raw.get("lat") or "0").strip())
            lng = float((raw.get("lng") or "0").strip())
        except ValueError:
            rejected.append(
                RejectedAllowlistRow(row=row_num, shop_id=shop_id, reason="invalid_coordinates")
            )
            continue

        shops[shop_id] = ShopRecord(
            shop_id=shop_id,
            name=name or shop_id,
            area=area,
            address=address,
            lat=lat,
            lng=lng,
            languages=languages,
            phone_e164=phone,
            allowlisted=True,
            consent_by=consent_by,
            consent_at=consent_at,
            consent_note=consent_note,
            do_not_call=do_not_call,
        )

    return AllowlistLoadResult(shops=shops, rejected=tuple(rejected))


# ---------------------------------------------------------------------------------------------
# nearby-live (ADR-021): real pharmacies found on the map, consent asked at the start of each call.


class NearbyDialSettingsProtocol(Protocol):
    """Settings subset needed by the nearby-live dial guard."""

    @property
    def app_mode(self) -> str: ...

    @property
    def live_dial_enabled(self) -> bool: ...

    @property
    def live_nearby(self) -> bool: ...

    @property
    def call_window_start(self) -> str: ...

    @property
    def call_window_end(self) -> str: ...

    @property
    def tz_name(self) -> str: ...

    @property
    def max_live_calls_per_day(self) -> int: ...

    @property
    def max_concurrent_calls(self) -> int: ...


@dataclass(frozen=True, slots=True)
class NearbyTarget:
    """A pharmacy number from the map, checked against the persistent do-not-call list."""

    phone_e164: str
    do_not_call: bool


@dataclass(frozen=True, slots=True)
class NearbyCounters:
    """Persistent daily counters (data/runtime) plus the live concurrency count."""

    calls_today: int = 0
    number_calls_today: int = 0
    active_calls: int = 0
    kill_switch_active: bool = False


def validate_nearby_phone(phone_e164: str) -> str | None:
    """Indian mobile or landline in E.164; never toll-free. None means allowed."""
    cleaned = phone_e164.strip()
    if _INDIAN_TOLL_FREE_RE.match(cleaned):
        return "toll_free_number"
    if not _INDIAN_NATIONAL_RE.match(cleaned):
        return "invalid_indian_number"
    return None


def _outside_window(now_ist: datetime, start: str, end: str, tz_name: str) -> bool:
    local_now = now_ist.astimezone(ZoneInfo(tz_name))
    current_time = local_now.time().replace(tzinfo=None)
    return not (_parse_hhmm(start) <= current_time <= _parse_hhmm(end))


def can_dial_nearby(
    target: NearbyTarget,
    now_ist: datetime,
    counters: NearbyCounters,
    settings: NearbyDialSettingsProtocol,
) -> DialDecision:
    """INV-1 for nearby-live. The allowlist is replaced by consent asked at the start of every
    call (app/core/consent.py) plus these checks, all of which must pass."""
    if settings.app_mode != "live":
        return DialDecision(allowed=False, reason="app_mode_not_live")
    if not settings.live_dial_enabled:
        return DialDecision(allowed=False, reason="live_dial_disabled")
    if not settings.live_nearby:
        return DialDecision(allowed=False, reason="live_nearby_disabled")
    if counters.kill_switch_active:
        return DialDecision(allowed=False, reason="kill_switch_active")
    if target.do_not_call:
        return DialDecision(allowed=False, reason="shop_do_not_call")
    phone_error = validate_nearby_phone(target.phone_e164)
    if phone_error is not None:
        return DialDecision(allowed=False, reason=phone_error)
    if now_ist.tzinfo is None:
        return DialDecision(allowed=False, reason="timestamp_missing_timezone")
    if _outside_window(
        now_ist, settings.call_window_start, settings.call_window_end, settings.tz_name
    ):
        return DialDecision(allowed=False, reason="outside_call_window")
    if counters.calls_today >= settings.max_live_calls_per_day:
        return DialDecision(allowed=False, reason="daily_call_cap_reached")
    if counters.number_calls_today >= NEARBY_MAX_CALLS_PER_NUMBER_PER_DAY:
        return DialDecision(allowed=False, reason="shop_daily_cap_reached")
    concurrency = min(settings.max_concurrent_calls, NEARBY_MAX_CONCURRENT_CALLS)
    if counters.active_calls >= concurrency:
        return DialDecision(allowed=False, reason="max_concurrent_calls_reached")
    return DialDecision(allowed=True, reason="ok")
