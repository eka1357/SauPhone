"""Consent on every nearby-live call, the do-not-call list and the nearby dial guard."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.consent import (
    ConsentAction,
    ConsentGate,
    classify_consent,
    detect_script_language,
)
from app.core.dial_guard import NearbyCounters, NearbyTarget, can_dial_nearby
from app.services.nearby_store import STATE_FILE, NearbyStore
from app.settings import Settings

SHOP = "+919848012345"
# 10:00 IST and 22:00 IST on the same day.
IN_WINDOW = datetime(2026, 12, 5, 4, 30, tzinfo=UTC)
LATE = datetime(2026, 12, 5, 16, 30, tzinfo=UTC)


# ---------------------------------------------------------------------------------------------
# classify_consent


@pytest.mark.parametrize(
    "reply",
    [
        "haan",
        "haan boliye",
        "हाँ बोलिए",
        "ji poochiye",
        "yes",
        "okay go ahead",
        "అవును చెప్పండి",
        "సరే",
        "ಹೌದು",
        "ಹೇಳಿ",
        "haan boliye na",
        "हाँ बोलिए ना",
    ],
)
def test_clear_yes_proceeds(reply: str) -> None:
    assert classify_consent(reply) == "yes"


@pytest.mark.parametrize(
    "reply",
    [
        "nahi",
        "nahin",
        "नहीं",
        "नो",
        "no",
        "busy hoon",
        "abhi busy",
        "baad mein karo",
        "call mat karo",
        "వద్దు",
        "ಬೇಡ",
        "illa",
        "I am busy, call later",
        "don't call again",
        "haan lekin abhi busy hoon",
    ],
)
def test_no_busy_later_or_dont_call_declines(reply: str) -> None:
    assert classify_consent(reply) == "decline"


@pytest.mark.parametrize(
    "reply",
    [
        "Press 1 for pharmacy",
        "Your call is important to us, please hold",
        "Welcome to the pharmacy helpline",
        "The number you have dialled is switched off",
        "कृपया लाइन पर बने रहें",
    ],
)
def test_ivr_prompts_are_automated_lines(reply: str) -> None:
    assert classify_consent(reply) == "ivr"


@pytest.mark.parametrize("reply", ["hello?", "kaun?", "what", "ఎవరు", ""])
def test_unclear_replies(reply: str) -> None:
    assert classify_consent(reply) == "unclear"


def test_script_detection_for_language_switch() -> None:
    assert detect_script_language("ಹೌದು ಹೇಳಿ") == "kn-IN"
    assert detect_script_language("అవును చెప్పండి") == "te-IN"
    assert detect_script_language("हाँ बोलिए") == "hi-IN"
    assert detect_script_language("yes go ahead") is None


# ---------------------------------------------------------------------------------------------
# ConsentGate


def _listening_gate() -> ConsentGate:
    gate = ConsentGate()
    gate.opening_done()
    return gate


def test_gate_yes_proceeds_and_opens() -> None:
    gate = _listening_gate()
    assert not gate.open
    assert gate.on_transcript("haan boliye") is ConsentAction.PROCEED
    assert gate.open
    assert gate.outcome == "granted"
    # Once granted, later words are the conversation, not consent.
    assert gate.on_transcript("nahi") is ConsentAction.WAIT


@pytest.mark.parametrize("reply", ["nahi", "busy", "नो", "వద్దు", "ಬೇಡ", "call mat karo"])
def test_gate_decline_ends_with_declined(reply: str) -> None:
    gate = _listening_gate()
    assert gate.on_transcript(reply) is ConsentAction.DECLINE
    assert gate.outcome == "declined"
    assert not gate.open


def test_gate_silence_twice_is_no_consent() -> None:
    gate = _listening_gate()
    assert gate.on_timeout() is ConsentAction.ASK_AGAIN
    assert gate.on_timeout() is ConsentAction.WAIT  # the repeat is still playing
    gate.opening_done()
    assert gate.on_timeout() is ConsentAction.NO_CONSENT
    assert gate.outcome == "no_consent"


def test_gate_unclear_then_silence_is_no_consent() -> None:
    gate = _listening_gate()
    assert gate.on_transcript("kaun?") is ConsentAction.ASK_AGAIN
    gate.opening_done()
    assert gate.on_timeout() is ConsentAction.NO_CONSENT


def test_gate_unclear_then_yes_proceeds() -> None:
    gate = _listening_gate()
    assert gate.on_transcript("hello?") is ConsentAction.ASK_AGAIN
    gate.opening_done()
    assert gate.on_transcript("haan") is ConsentAction.PROCEED


def test_gate_ivr_phrase_is_automated_line() -> None:
    gate = ConsentGate()  # even while the opening is still playing
    assert gate.on_transcript("press 1 for english") is ConsentAction.AUTOMATED
    assert gate.outcome == "automated_line"


def test_gate_sound_without_words_for_the_whole_wait_is_automated() -> None:
    gate = _listening_gate()
    gate.on_voice_activity()  # hold music trips the voice detector but never makes words
    assert gate.on_timeout() is ConsentAction.AUTOMATED
    assert gate.outcome == "automated_line"


def test_gate_ignores_words_over_the_opening_except_ivr() -> None:
    gate = ConsentGate()
    assert gate.on_transcript("haan") is ConsentAction.WAIT
    assert gate.on_transcript("nahi") is ConsentAction.WAIT
    assert gate.pending


# ---------------------------------------------------------------------------------------------
# NearbyStore: do-not-call list and limits survive a restart


def test_do_not_call_list_survives_a_restart(tmp_path: Path) -> None:
    store = NearbyStore(tmp_path, now=lambda: IN_WINDOW)
    store.add_do_not_call(SHOP, "declined")
    assert store.is_do_not_call(SHOP)

    restarted = NearbyStore(tmp_path, now=lambda: IN_WINDOW + timedelta(days=30))
    assert restarted.is_do_not_call(SHOP)
    assert not restarted.is_do_not_call("+919848099999")
    raw = (tmp_path / STATE_FILE).read_text(encoding="utf-8")
    assert SHOP not in raw and "9848012345" not in raw  # never in clear text
    assert '"last4": "2345"' in raw


def test_daily_limits_persist_across_restart_and_reset_at_ist_midnight(tmp_path: Path) -> None:
    store = NearbyStore(tmp_path, now=lambda: IN_WINDOW)
    store.record_hunt()
    store.record_call(SHOP)
    store.record_call("+918772223344")

    restarted = NearbyStore(tmp_path, now=lambda: IN_WINDOW + timedelta(hours=1))
    assert restarted.hunts_today() == 1
    assert restarted.calls_today() == 2
    assert restarted.number_calls_today(SHOP) == 1

    # 00:30 IST the next day.
    next_day = NearbyStore(tmp_path, now=lambda: datetime(2026, 12, 5, 19, 0, tzinfo=UTC))
    assert next_day.hunts_today() == 0
    assert next_day.number_calls_today(SHOP) == 0


def test_damaged_state_file_refuses_to_reset(tmp_path: Path) -> None:
    (tmp_path / STATE_FILE).write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        NearbyStore(tmp_path, now=lambda: IN_WINDOW)


# ---------------------------------------------------------------------------------------------
# can_dial_nearby (INV-1 for nearby-live)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_mode": "live",
        "live_dial_enabled": True,
        "live_nearby": True,
        "max_concurrent_calls": 8,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]


def _decide(
    *,
    phone: str = SHOP,
    dnc: bool = False,
    now: datetime = IN_WINDOW,
    counters: NearbyCounters | None = None,
    **settings: object,
) -> str:
    decision = can_dial_nearby(
        NearbyTarget(phone_e164=phone, do_not_call=dnc),
        now,
        counters or NearbyCounters(),
        _settings(**settings),
    )
    return decision.reason


def test_nearby_guard_allows_mobile_and_landline_in_window() -> None:
    assert _decide() == "ok"
    assert _decide(phone="+918772223344") == "ok"


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"app_mode": "demo"}, "app_mode_not_live"),
        ({"live_dial_enabled": False}, "live_dial_disabled"),
        ({"live_nearby": False}, "live_nearby_disabled"),
        ({"dnc": True}, "shop_do_not_call"),
        ({"phone": "+9118001234567"}, "toll_free_number"),
        ({"phone": "+14155550100"}, "invalid_indian_number"),
        ({"now": LATE}, "outside_call_window"),
        ({"counters": NearbyCounters(kill_switch_active=True)}, "kill_switch_active"),
        ({"counters": NearbyCounters(number_calls_today=1)}, "shop_daily_cap_reached"),
        ({"counters": NearbyCounters(calls_today=60)}, "daily_call_cap_reached"),
        ({"counters": NearbyCounters(active_calls=8)}, "max_concurrent_calls_reached"),
    ],
)
def test_nearby_guard_blocks(kwargs: dict[str, object], reason: str) -> None:
    assert _decide(**kwargs) == reason  # type: ignore[arg-type]


def test_nearby_concurrency_never_exceeds_eight() -> None:
    counters = NearbyCounters(active_calls=8)
    assert _decide(counters=counters, max_concurrent_calls=20) == "max_concurrent_calls_reached"
    assert _decide(counters=NearbyCounters(active_calls=2), max_concurrent_calls=3) == "ok"
    assert (
        _decide(counters=NearbyCounters(active_calls=3), max_concurrent_calls=3)
        == "max_concurrent_calls_reached"
    )
