"""Evidence quotes taken verbatim from a live call transcript (nearby-live, ADR-020).

Live calls run without a separate verifier model. For nearby-live the orchestrator passes these
quotes to `verify_rules.decide` in the verifier's place, with no opinion (`agrees` is None).
`decide` is unchanged: AVAILABLE still needs every quote to be found word for word in the
captions, and CONFIRMED still needs an affirmed read-back with matching numbers.

Quotes are produced only when the agent read back the stock and price, the shop clearly said yes
to that read-back, and the numbers in the read-back match the record. Anything less gives no
evidence, so the call stays `needs_check` (INV-3).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.core.numbers import parse_numbers
from app.core.verify_rules import last_readback_reply, numbers_match, readback_affirmed

_MAX_QUOTE = 300


def transcript_evidence(
    record: Mapping[str, Any] | None,
    captions: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """A verifier-shaped dict of verbatim quotes, or None when the transcript does not prove it."""
    if not record or record.get("in_stock") != "yes":
        return None
    price = record.get("price_inr")
    if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
        return None
    readback, reply = last_readback_reply(captions, record.get("readback_text"))
    if readback is None or reply is None:
        return None
    numbers = parse_numbers(readback)
    if not numbers_match(record, numbers) or not readback_affirmed(reply, numbers):
        return None
    return {
        "agrees": None,
        "evidence": [
            {"field": "in_stock", "speaker": "shop", "quote": reply.strip()[:_MAX_QUOTE]},
            {"field": "readback", "speaker": "agent", "quote": readback.strip()[:_MAX_QUOTE]},
            {"field": "readback_reply", "speaker": "shop", "quote": reply.strip()[:_MAX_QUOTE]},
        ],
    }
