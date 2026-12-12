"""An affirmation proves stock only for the original request. A hold needs its own words."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.core.clock import VirtualClock
from app.core.playbook import load_playbook
from app.core.request_binding import bind_to_request
from app.core.transcript_evidence import transcript_evidence
from app.services.hunts import build_demo_run
from app.settings import REPO_ROOT

BOOK = load_playbook(REPO_ROOT / "playbooks")
REQUEST = BOOK.scenarios["found"]["request"]
RECORD = dict(
    in_stock="yes",
    hold_agreed="yes",
    quantity_available=2,
    hold_quantity=2,
    unit="vial",
    price_inr=420,
    price_basis="per_unit",
    hold_until_text="tomorrow",
)
YES = "haan ji, sahi hai"
LINE = "Cisplatin 50 mg, 2 vials at 420 each"


@pytest.mark.parametrize(
    ("line", "reply", "earlier", "status", "held", "reason"),
    [
        (LINE, YES, "Ravi ke naam pe rakh denge", "confirmed", True, ""),
        (LINE, "haan, par 430 ka hai", "", "needs_check", False, "readback_not_affirmed"),
        (
            LINE.replace("Cisplatin", "Carboplatin"),
            YES,
            "",
            "needs_check",
            False,
            "A different medicine was mentioned",
        ),
        (
            "2 vials at 420 total",
            YES,
            "",
            "needs_check",
            False,
            "The price basis differs from the record",
        ),
        ("2 vials at 420 each", YES, "", "confirmed", False, ""),
        (LINE, YES, "please hold while I check", "confirmed", False, ""),
        ("2 vials at 420", YES, "", "confirmed", False, ""),
        ("2 vials at 420 each, no hold", YES, "", "confirmed", False, ""),
        ("2 vials at 420 each, kept under Ravi", YES, "", "confirmed", True, ""),
        (
            LINE.replace("50 mg", "150 mg"),
            YES,
            "",
            "needs_check",
            False,
            "A different strength was mentioned",
        ),
    ],
)
async def test_final_verdict(
    line: str, reply: str, earlier: str, status: str, held: bool, reason: str
) -> None:
    clock = VirtualClock(datetime(2026, 12, 12, tzinfo=UTC))
    run, engine, _ = build_demo_run(BOOK, "found", clock=clock)
    call = run.calls[0]
    run.calls = [call]
    if earlier:
        await engine.caption(call.id, "shop", earlier, None)
    await engine.caption(call.id, "agent", line, None)
    await engine.caption(call.id, "shop", reply, None)
    record = dict(RECORD, readback_text=line)
    await engine.record(call.id, record)

    await engine.end(call.id, "completed", verifier=transcript_evidence(record, call.captions))
    assert call.status == status
    assert call.result and call.verification
    assert call.result["binding"] == call.verification["binding"]
    assert bool(call.result["hold_agreed"]) is held
    assert run.held_quantity == (2 if held else 0)
    assert run.summary and bool(run.summary["holds"]) is held
    if line == "2 vials at 420":
        assert call.result["price_basis"] is None
    if reply != YES:
        assert call.result["binding"]["checks"]["Price"] == "different"
    if reason:
        assert reason in call.verification["reasons"]
        assert run.status == "exhausted"
    else:
        assert run.status == "found"
        if not held:
            assert call.result["hold_until_text"] is None
            assert "hold not confirmed" in run.summary["spoken"]["display"].lower()
    await clock.run_until_idle()


@pytest.mark.parametrize("name", ["कार्बोप्लैटिन", "కార్బోప్లాటిన్", "carbo platin", "Carboplatin"])
def test_other_alias_in_reply(name: str) -> None:
    bound = bind_to_request(REQUEST, LINE, f"yes {name}", RECORD, BOOK.medicines)
    assert bound.downgrade_to == "needs_check"
    assert bound.checks["Medicine"] == "different"


@pytest.mark.parametrize(
    "line",
    [
        "सिस्प्लैटिन ५० मिलीग्राम, दो वायल, 420 रुपये एक, रवि के नाम पर",
        "సిస్ప్లాటిన్ 50 ఎంజీ, రెండు వయల్స్, ఒక్కొక్కటి 420, రవి పేరు మీద ఉంచుతాను",
        "Cisplatin 50 milligrams, two vials, 420 per vial, in Ravi's name",
        "Cisplatin 50 mg, two vials, okkokati 420, keep aside",
    ],
)
def test_multilingual_match(line: str) -> None:
    result = bind_to_request(REQUEST, line, YES, RECORD, BOOK.medicines)
    assert result.ok and set(result.checks.values()) == {"matched"}


@pytest.mark.parametrize("word", ["कुल", "kul", "sab milake", "మొత్తం", "motham", "total"])
def test_total(word: str) -> None:
    result = bind_to_request(REQUEST, f"2 vials {word} 420", YES, RECORD, BOOK.medicines)
    assert result.checks["Price"] == "different"
    assert not result.ok


@pytest.mark.parametrize(
    "promise",
    [
        "rakh denge",
        "rakhenge",
        "नाम पे",
        "उठाकर रख देंगे",
        "ఉంచుతాను",
        "పక్కన పెడతాను",
        "keep it",
        "keep aside",
        "set aside",
        "reserve",
        "hold",
    ],
)
def test_shop_can_promise_earlier(promise: str) -> None:
    result = bind_to_request(REQUEST, LINE, YES, RECORD, BOOK.medicines, shop_turns=[promise])
    assert result.checks["Hold"] == "matched"


def test_partial_and_no_basis() -> None:
    record: dict[str, Any] = dict(RECORD, hold_quantity=1, quantity_available=1)
    bound = bind_to_request(REQUEST, "ek vial at 420, reserve it", YES, record, BOOK.medicines)
    assert bound.ok
    assert bound.checks == {
        "Medicine": "not said",
        "Strength": "not said",
        "Quantity": "different",
        "Price": "not said",
        "Hold": "matched",
    }
