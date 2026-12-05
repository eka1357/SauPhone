"""Deterministic verification and the decision rule (ARCHITECTURE.md section 8, INV-3).

A call is `confirmed` only when the shop said yes to a read-back that repeated the right numbers,
the quotes the verifier cites really appear in the transcript, and the verifier agrees (or is
unavailable and every deterministic check passes). The verifier can only agree or block; it can
never upgrade a call.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from app.core.numbers import parse_numbers, words
from app.core.states import (
    DECISION_AVAILABLE,
    DECISION_CONFIRMED,
    DECISION_NEEDS_CHECK,
    DECISION_NO_STOCK,
    SPEAKER_AGENT,
    SPEAKER_SHOP,
)

# CONVERSATION_DESIGN.md section 7. Matching is on whole words (multi-word entries as a phrase).
AFFIRMATIVE: Final[frozenset[str]] = frozenset(
    {
        # Hindi
        "हाँ",
        "हां",
        "हा",
        "जी",
        "जी हाँ",
        "जी हां",
        "सही",
        "सही है",
        "ठीक",
        "ठीक है",
        "बिल्कुल",
        "पक्का",
        "रख देंगे",
        "रख दिया",
        "कर देंगे",
        "haan",
        "ha",
        "ji",
        "sahi",
        "theek",
        "bilkul",
        "pakka",
        # Sarvam speech-to-text writes English words in the call's script. On the first live hybrid
        # call (30 Nov 2026) the shop's clear "yes" to the read-back came back as "यस", so these
        # spellings are needed or a real yes never counts.
        "यस",
        "येस",
        "ओके",
        "ओकै",
        "करेक्ट",
        "राइट",
        "श्योर",
        "डन",
        # "haan ji" and "ji haan" written as one word
        "हाँजी",
        "हांजी",
        "जीहाँ",
        "जीहां",
        # Telugu
        "అవును",
        "అవునండి",
        "అవున",
        "సరే",
        "అలాగే",
        "ఓకే",
        "ఉంచుతాను",
        "avunu",
        "avunandi",
        "sare",
        "alage",
        "ok",
        # English words in Telugu script
        "ఎస్",
        "యస్",
        "యెస్",
        "కరెక్ట్",
        "రైట్",
        "ష్యూర్",
        "డన్",
        "అవునండీ",
        # Kannada (the shop's own words and English words in Kannada script)
        "ಹೌದು",
        "ಹೌದು ಸರ್",
        "ಸರಿ",
        "ಆಯ್ತು",
        "ಓಕೆ",
        "ಯೆಸ್",
        "ಇದೆ",
        "houdu",
        "sari",
        "aaytu",
        # English
        "yes",
        "yeah",
        "yep",
        "correct",
        "right",
        "okay",
        "sure",
        "done",
    }
)

NEGATIVE: Final[frozenset[str]] = frozenset(
    {
        # Hindi
        "नहीं",
        "नही",
        "ना",
        "गलत",
        "ग़लत",
        "ख़त्म",
        "खत्म",
        "nahi",
        "nahin",
        "na",
        "galat",
        "khatam",
        "khatm",
        # English words in Devanagari, so "यस... नो" is never read as a yes
        "नो",
        "नॉट",
        "रॉन्ग",
        # Telugu
        "లేదు",
        "కాదు",
        "వద్దు",
        "అయిపోయింది",
        "ledu",
        "kaadu",
        "vaddu",
        # English words in Telugu script
        "నో",
        "నాట్",
        "రాంగ్",
        # Kannada
        "ಇಲ್ಲ",
        "ಬೇಡ",
        "ನೋ",
        "illa",
        "beda",
        # English
        "no",
        "not",
        "wrong",
        "incorrect",
        "can't",
        "cant",
        "cannot",
        "sold out",
    }
)

_REASON_STOPPED: Final = "stopped_early"


def _contains_phrase(padded: str, phrase: str) -> bool:
    return f" {phrase} " in padded


# "na" closing a reply that already said yes is a tag particle ("haan, de do na" = "yes, give it").
# Anywhere else ("na, nahi hai", "na na", "haan... na, 500 ka hai") it stays a no.
_TAG_PARTICLES: Final[frozenset[str]] = frozenset({"na", "ना"})


def _drop_closing_tag(tokens: list[str]) -> list[str]:
    if len(tokens) < 2 or tokens[-1] not in _TAG_PARTICLES:
        return tokens
    head = tokens[:-1]
    padded = " " + " ".join(head) + " "
    if any(_contains_phrase(padded, token) for token in AFFIRMATIVE):
        return head
    return tokens


def readback_affirmed(text: str, readback_numbers: Sequence[int], lang: str | None = None) -> bool:
    """True when the shop's reply says yes, says no, and repeats no number that differs.

    `readback_numbers` are the numbers the agent just read back (quantity, price and so on).
    "Haan, par 430 ka hai" is a correction, not an affirmation.
    """
    del lang
    tokens = _drop_closing_tag(words(text))
    padded = " " + " ".join(tokens) + " "
    has_affirmative = any(_contains_phrase(padded, token) for token in AFFIRMATIVE)
    has_negative = any(_contains_phrase(padded, token) for token in NEGATIVE)
    if not has_affirmative or has_negative:
        return False
    allowed = set(readback_numbers)
    return all(number in allowed for number in parse_numbers(text))


def last_readback_reply(
    captions: Sequence[Mapping[str, Any]], readback_text: str | None
) -> tuple[str | None, str | None]:
    """Find the agent's last read-back caption and the first shop utterance after it.

    Returns `(readback_caption_text, shop_reply_text)`; either can be None.
    """
    if not readback_text:
        return None, None
    wanted = " ".join(readback_text.split())
    index: int | None = None
    for position, caption in enumerate(captions):
        if (
            caption.get("speaker") == SPEAKER_AGENT
            and " ".join(str(caption.get("text", "")).split()) == wanted
        ):
            index = position
    if index is None:
        return None, None
    readback = str(captions[index].get("text", ""))
    for caption in captions[index + 1 :]:
        if caption.get("speaker") == SPEAKER_SHOP:
            return readback, str(caption.get("text", ""))
        if caption.get("speaker") == SPEAKER_AGENT:
            # The agent spoke again (another question) before the shop answered: a "yes" after
            # that answers the new question, not the read-back.
            return readback, None
    return readback, None


def quantity_for_check(record: Mapping[str, Any]) -> int | None:
    """The quantity the read-back must have repeated."""
    for key in ("hold_quantity", "quantity_available"):
        value = record.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            return value
    return None


def numbers_match(record: Mapping[str, Any], readback_numbers: Sequence[int]) -> bool:
    """Quantity and price in the record must both appear in the numbers the agent read back."""
    spoken = set(readback_numbers)
    quantity = quantity_for_check(record)
    if quantity is None or quantity not in spoken:
        return False
    price = record.get("price_inr")
    return not (isinstance(price, int) and not isinstance(price, bool) and price not in spoken)


def evidence_found(
    evidence: Sequence[Mapping[str, Any]], captions: Sequence[Mapping[str, Any]]
) -> bool:
    """Every cited quote must be an exact substring of a caption by the speaker it names."""
    for item in evidence:
        quote = str(item.get("quote", "")).strip()
        speaker = item.get("speaker")
        if not quote or speaker not in (SPEAKER_AGENT, SPEAKER_SHOP):
            return False
        if not any(
            quote in str(caption.get("text", ""))
            for caption in captions
            if caption.get("speaker") == speaker
        ):
            return False
    return True


def hold_evidence_ok(
    evidence: Sequence[Mapping[str, Any]], captions: Sequence[Mapping[str, Any]]
) -> bool:
    """A confirmed hold needs proof in the transcript: at least one quote, at least one of them by
    the shop, and every quote found word for word in captions by the speaker it names (INV-3)."""
    if not evidence:
        return False
    if not any(item.get("speaker") == SPEAKER_SHOP for item in evidence):
        return False
    return evidence_found(evidence, captions)


def _price_present(record: Mapping[str, Any]) -> bool:
    price = record.get("price_inr")
    return isinstance(price, int) and not isinstance(price, bool) and price > 0


def run_deterministic_checks(
    record: Mapping[str, Any] | None,
    captions: Sequence[Mapping[str, Any]],
    evidence: Sequence[Mapping[str, Any]],
) -> dict[str, bool]:
    """The three deterministic checks of section 8."""
    affirmed = False
    matches = False
    if record is not None:
        readback_caption, reply = last_readback_reply(captions, record.get("readback_text"))
        if readback_caption is not None:
            readback_numbers = parse_numbers(readback_caption)
            matches = numbers_match(record, readback_numbers)
            if reply is not None:
                affirmed = readback_affirmed(reply, readback_numbers)
    return {
        "readback_affirmed": affirmed,
        "numbers_match": matches,
        "evidence_found": evidence_found(evidence, captions),
    }


def decide(
    record: Mapping[str, Any] | None,
    captions: Sequence[Mapping[str, Any]],
    verifier: Mapping[str, Any] | None,
    *,
    verifier_provider: str,
    stopped: bool = False,
) -> dict[str, Any]:
    """Apply the decision table. Returns a `Verification` object (API_CONTRACT.md section 2)."""
    evidence = [dict(item) for item in (verifier or {}).get("evidence", [])]
    deterministic = run_deterministic_checks(record, captions, evidence)

    agrees: bool | None = None
    provider = "none"
    latency: int | None = None
    if verifier is not None and not stopped:
        raw = verifier.get("agrees")
        agrees = raw if isinstance(raw, bool) else None
        provider = verifier_provider
        latency = 0

    reasons: list[str] = []
    decision = DECISION_NEEDS_CHECK
    rec: Mapping[str, Any] = record or {}
    in_stock = rec.get("in_stock")
    hold_agreed = rec.get("hold_agreed")
    hold_quantity = rec.get("hold_quantity")
    has_hold = isinstance(hold_quantity, int) and hold_quantity >= 1

    if stopped:
        reasons.append(_REASON_STOPPED)
    elif record is None:
        reasons.append("no_record")
    elif in_stock == "yes" and hold_agreed == "yes" and has_hold:
        if not deterministic["readback_affirmed"]:
            reasons.append("readback_not_affirmed")
        if not deterministic["numbers_match"]:
            reasons.append("numbers_mismatch")
        if not _price_present(rec):
            reasons.append("price_missing")
        # Never green without proof: no verifier and no transcript quotes is not proof.
        if not hold_evidence_ok(evidence, captions):
            reasons.append("evidence_missing")
        if agrees is False:
            reasons.append("verifier_disagrees")
        if not reasons:
            decision = DECISION_CONFIRMED
    elif in_stock == "yes" and hold_agreed == "no":
        stock_quotes = [item for item in evidence if item.get("field") == "in_stock"]
        if agrees is False:
            reasons.append("verifier_disagrees")
        elif deterministic["evidence_found"] and (agrees is True or stock_quotes):
            decision = DECISION_AVAILABLE
        else:
            reasons.append("evidence_missing")
    elif in_stock == "no":
        if agrees is False:
            reasons.append("verifier_disagrees")
        elif not deterministic["evidence_found"]:
            reasons.append("evidence_missing")
        else:
            decision = DECISION_NO_STOCK
    else:
        if in_stock == "yes":
            reasons.append("hold_unclear")
        if agrees is False:
            reasons.append("verifier_disagrees")
        if not reasons:
            reasons.append("answer_unclear")

    return {
        "decision": decision,
        "reasons": reasons,
        "deterministic": deterministic,
        "verifier": {"provider": provider, "agrees": agrees, "latency_ms": latency},
        "evidence": evidence,
    }


def tri_state(value: Any) -> bool | None:
    """Map the agent's "yes" / "no" / "unknown" strings to True / False / None."""
    if value in ("yes", True):
        return True
    if value in ("no", False):
        return False
    return None


def build_call_result(
    record: Mapping[str, Any] | None,
    *,
    language: str,
    hold_until_iso: str | None,
    readback_affirmed_ok: bool,
) -> dict[str, Any]:
    """Turn the agent's `record_answer` payload into the public CallResult object."""
    rec: Mapping[str, Any] = record or {}
    return {
        "in_stock": tri_state(rec.get("in_stock")),
        "quantity_available": rec.get("quantity_available"),
        "unit": rec.get("unit"),
        "price_inr": rec.get("price_inr"),
        "price_basis": rec.get("price_basis"),
        "mrp_inr": rec.get("mrp_inr"),
        "hold_agreed": tri_state(rec.get("hold_agreed")),
        "hold_quantity": rec.get("hold_quantity"),
        "hold_until_text": rec.get("hold_until_text"),
        "hold_until": hold_until_iso,
        "readback_confirmed": bool(rec.get("readback_confirmed")) and readback_affirmed_ok,
        "alternative_shop": rec.get("alternative_shop"),
        "substitute_offered": rec.get("substitute_offered"),
        "restock_eta_text": rec.get("restock_eta_text"),
        "notes": rec.get("notes"),
        "language": language,
    }
