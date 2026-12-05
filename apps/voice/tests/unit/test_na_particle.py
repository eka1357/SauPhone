"""The word na in a read-back reply (INV-3): a tag particle after a yes, a no everywhere else.

"Haan, de do na" means "yes, please give it". "Na, nahi hai" means "no, we don't have it".
Only a "na" that ends a reply which already said yes is read as a tag particle.
"""

from __future__ import annotations

import pytest

from app.core.numbers import parse_numbers
from app.core.transcript_evidence import transcript_evidence
from app.core.verify_rules import readback_affirmed

READBACK = "Cisplatin 50 mg, do vial, 420 rupaye ek. Sahi hai?"
NUMBERS = parse_numbers(READBACK)


@pytest.mark.parametrize(
    "reply",
    [
        "na, nahi hai",
        "na na",
        "haan... na, 500 ka hai",  # the price differs from the read-back
        "nahi na",
        "na, khatam",
        "ना, नहीं है",
        "ना ना",
        "नहीं ना",
        "na",
        "na haan",  # a leading na is a no
        "haan na, 420 nahi 450",
    ],
)
def test_na_replies_are_not_affirmed(reply: str) -> None:
    assert not readback_affirmed(reply, NUMBERS)


@pytest.mark.parametrize(
    "reply",
    ["haan, de do na", "haan ji na", "हाँ, दे दो ना", "हाँ जी ना", "haan ji, sahi hai na"],
)
def test_na_as_a_closing_tag_after_yes_is_affirmed(reply: str) -> None:
    assert readback_affirmed(reply, NUMBERS)


def test_tag_na_reply_counts_as_transcript_evidence() -> None:
    record = {
        "in_stock": "yes",
        "quantity_available": 2,
        "price_inr": 420,
        "hold_agreed": "no",
        "readback_text": READBACK,
        "readback_confirmed": True,
    }
    agent = {"speaker": "agent", "text": READBACK}
    assert transcript_evidence(record, [agent, {"speaker": "shop", "text": "haan, de do na"}])
    assert transcript_evidence(record, [agent, {"speaker": "shop", "text": "na, khatam"}]) is None
