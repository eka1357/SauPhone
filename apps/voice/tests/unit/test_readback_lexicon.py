"""INV-3 read-back affirmation: a real yes must count, in whatever script it is transcribed.

Regression for the first live hybrid call (30 Nov 2026): the shop clearly said "yes" to the
read-back, Sarvam transcribed it as "यस", and the call stayed "needs a check" because the
lexicon only had "yes" in Latin letters.
"""

from __future__ import annotations

import pytest

from app.core.numbers import parse_numbers
from app.core.states import DECISION_CONFIRMED, DECISION_NEEDS_CHECK
from app.core.transcript_evidence import transcript_evidence
from app.core.verify_rules import decide, readback_affirmed

# The read-back and the shop's replies exactly as the 30 Nov call captioned them.
LIVE_READBACK = (
    "तो Cisplatin 50 mg इंजेक्शन के 2 वायल, एक वायल का 450 रुपये, नाम Ravi, "
    "और कल सुबह तक अलग रखे गए हैं, क्या यह सही है?"
)
LIVE_CAPTIONS = [
    {"speaker": "agent", "text": "कितने वायल हैं अभी आपके पास?"},
    {"speaker": "shop", "text": "4 वायल है हमारे पास।"},
    {"speaker": "agent", "text": "एक वायल का क्या भाव है जी?"},
    {"speaker": "shop", "text": "₹450."},
    {
        "speaker": "agent",
        "text": "ठीक है। क्या आप दो वायल नाम Ravi के नाम पर कल सुबह तक के लिए अलग रख सकते हैं?",
    },
    {"speaker": "shop", "text": "ठीक है।"},
    {"speaker": "shop", "text": "ओके।"},
    {"speaker": "agent", "text": LIVE_READBACK},
    {"speaker": "shop", "text": "यस।"},
    {"speaker": "agent", "text": "बहुत धन्यवाद जी। नमस्ते।"},
]
LIVE_RECORD = {
    "in_stock": "yes",
    "quantity_available": 4,
    "price_inr": 450,
    "hold_agreed": "yes",
    "hold_quantity": 2,
    "readback_text": LIVE_READBACK,
    "readback_confirmed": True,
}
READBACK_NUMBERS = parse_numbers(LIVE_READBACK)


@pytest.mark.parametrize(
    "reply",
    [
        "यस।",
        "येस",
        "ओके।",
        "ओके, ठीक है।",
        "हाँजी।",
        "हांजी",
        "जीहाँ",
        "करेक्ट है।",
        "हाँ जी, सही है।",
        "yes",
        "ఎస్.",
        "యస్",
        "కరెక్ట్",
        "అవునండీ",
    ],
)
def test_yes_in_any_script_affirms_the_readback(reply: str) -> None:
    assert readback_affirmed(reply, READBACK_NUMBERS) is True


@pytest.mark.parametrize(
    "reply",
    [
        "नो।",
        "यस... नो, नो।",
        "ओके नहीं",
        "यस, पर 500 का है।",
        "నో",
        "ఎస్, కానీ రాంగ్",
        "हम्म",
        "हेलो?",
    ],
)
def test_no_or_correction_in_any_script_never_affirms(reply: str) -> None:
    assert readback_affirmed(reply, READBACK_NUMBERS) is False


def test_the_30_nov_live_call_now_turns_green() -> None:
    proof = transcript_evidence(LIVE_RECORD, LIVE_CAPTIONS)
    decision = decide(LIVE_RECORD, LIVE_CAPTIONS, proof, verifier_provider="sarvam")
    assert decision["deterministic"] == {
        "readback_affirmed": True,
        "numbers_match": True,
        "evidence_found": True,
    }
    assert decision["decision"] == DECISION_CONFIRMED
    assert decision["reasons"] == []


def test_the_same_call_with_a_correction_still_needs_a_check() -> None:
    captions = [*LIVE_CAPTIONS[:-2], {"speaker": "shop", "text": "नो, 500 का है।"}]
    decision = decide(LIVE_RECORD, captions, None, verifier_provider="sarvam")
    assert decision["decision"] == DECISION_NEEDS_CHECK
    assert "readback_not_affirmed" in decision["reasons"]
