"""Check what the transcript establishes beyond the existing numeric verdict."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from app.core.numbers import parse_numbers, tokenize
from app.core.verify_rules import quantity_for_check, readback_affirmed

Status = Literal["matched", "different", "not said"]
Catalogue = Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True)
class Binding:
    ok: bool
    downgrade_to: Literal["needs_check"] | None
    reasons: list[str]
    checks: dict[str, Status]


def _phrase(text: str) -> str:
    return " ".join(tokenize(text))


def _medicine(request: Mapping[str, Any], text: str, catalogue: Catalogue) -> Status:
    """Prefer complete names to overlapping aliases. Shared aliases cannot prove a conflict."""
    requested = request.get("medicine") or {}
    target = requested.get("medicine_id")
    names: dict[str, set[str]] = {}
    for key, item in catalogue.items():
        for name in (item.get("display"), item.get("generic_name"), *item.get("aliases", [])):
            if name and (alias := _phrase(name)):
                names.setdefault(alias, set()).add(key)
    expected = (
        {target}
        if target
        else names.get(_phrase(requested.get("display") or requested.get("query") or ""), set())
    )
    heard: Status = "not said"
    # Remove longest matches first so "anti rabies vaccine" is one mention.
    remaining = f" {text} "
    for alias in sorted(names, key=len, reverse=True):
        term = f" {alias} "
        if term not in remaining:
            continue
        if not names[alias].intersection(expected):
            return "different"
        heard = "matched"
        remaining = remaining.replace(term, " / ")
    return heard


_STRENGTH = {
    "mg": ("mg", "mgs", "milligram", "milligrams", "एमजी", "मिलीग्राम", "ఎంజీ", "ఎమ్జీ", "మిల్లీగ్రాములు"),
    "mcg": ("mcg", "ug", "microgram", "micrograms", "माइक्रोग्राम"),
    "ml": ("ml", "milliliters", "millilitres", "मिली", "మిల్లీ"),
    "iu": ("iu",),
    "g": ("gm", "g", "gram", "grams", "ग्राम"),
}
_UNITS = {alias: unit for unit, aliases in _STRENGTH.items() for alias in aliases}


def _strengths(text: str) -> set[tuple[Decimal, str]]:
    result: set[tuple[Decimal, str]] = set()
    tokens = tokenize(text)
    for i, token in enumerate(tokens):
        if i and token in _UNITS:
            previous = tokens[i - 1]
            if previous.replace(".", "").isdigit():
                value = Decimal(previous)
            else:
                # Only use number words immediately before the strength unit.
                if not parse_numbers(previous):
                    continue
                numbers = parse_numbers(" ".join(tokens[max(0, i - 4) : i]))
                if not numbers:
                    continue
                value = Decimal(numbers[-1])
            result.add((value, _UNITS[token]))
    return result


def _has(text: str, phrases: Sequence[str]) -> bool:
    return any(f" {phrase} " in f" {text} " for phrase in phrases)


_EACH = (
    "each",
    "per unit",
    "per vial",
    "per tablet",
    "per strip",
    "per bottle",
    "apiece",
    "प्रति",
    "हर वायल",
    "एक का",
    "रुपये एक",
    "रुपए एक",
    "का एक",
    "rupaye ek",
    "rupees ek",
    "rs ek",
    "ka ek",
    "रुपया एक",
    "rupay ek",
    "rupaye ka ek",
    "ek ka",
    "okkokati",
    "ఒక్కొక్కటి",
    "ఒక్కోటి",
    "ఒక్కో",
    "ఒక్కొక్క",
    "ఒకటి చొప్పున",
)
_TOTAL = (
    "total",
    "altogether",
    "in all",
    "kul",
    "कुल",
    "sab milake",
    "sab mila ke",
    "सब मिलाके",
    "सब मिलाकर",
    "सब मिला के",
    "मिलाकर",
    "motham",
    "mottam",
    "mottham",
    "మొత్తం",
    "కలిపి",
)
_HOLD = (
    "hold",
    "holding",
    "held",
    "keep it",
    "keep them",
    "keep aside",
    "kept",
    "set aside",
    "reserve",
    "reserved",
    "reservation",
    "under the name",
    "rakh denge",
    "rakh dunga",
    "rakhenge",
    "rakh diya",
    "naam pe",
    "naam par",
    "रख देंगे",
    "रख दूंगा",
    "रखेंगे",
    "रख दिया",
    "नाम पर",
    "नाम पे",
    "रख दीजिए",
    "रख देना",
    "रखेंगे जी",
    "ఉంచుతాను",
    "ఉంచుతాం",
    "ఉంచుతాము",
    "పేరు మీద",
    "పేరుతో",
    "పక్కన పెడతాను",
    "పక్కన పెడతాం",
    "పెడతాను",
    "ఉంచండి",
    "ఉంచుతాను అండి",
    "పెట్టండి",
    "దాచి పెడతాను",
    "రిజర్వ్",
    "unchutanu",
    "unchutam",
    "peru meeda",
    "pakkana pedathanu",
)
_NO_HOLD = (
    "no hold",
    "no reservation",
    "not held",
    "not reserved",
    "cannot",
    "can t",
    "won t",
    "not",
    "don t",
    "nahi",
    "nahin",
    "नहीं",
    "नही",
    "లేదు",
    "కాదు",
    "ఉంచలేను",
    "ledu",
    "without a hold",
    "no need to hold",
    "without reserving",
)


def _promise(text: str) -> Status:
    if _has(
        text, ("hold on", "please hold", "hold karo", "on hold", "hold the line", "hold kariye")
    ):
        return "not said"
    if not (_has(text, _HOLD) or re.search(r"\bin \w+(?: s)? name\b", text)):
        return "not said"
    return "different" if _has(text, _NO_HOLD) else "matched"


def bind_to_request(
    request: Mapping[str, Any],
    readback_text: str,
    reply_text: str,
    record: Mapping[str, Any],
    catalogue: Catalogue,
    *,
    shop_turns: Sequence[str] = (),
) -> Binding:
    """Only explicit conflicts block stock. Missing hold evidence suppresses reservation claims."""
    readback = _phrase(readback_text)
    reply = _phrase(reply_text)
    text = f"{readback} / {reply}"
    checks: dict[str, Status] = {}
    reasons: list[str] = []
    checks["Medicine"] = _medicine(request, text, catalogue)
    if checks["Medicine"] == "different":
        reasons.append("A different medicine was mentioned")

    wanted = _strengths((request.get("medicine") or {}).get("strength") or "")
    heard = _strengths(readback) | _strengths(reply)
    checks["Strength"] = "not said"
    if wanted and heard:
        checks["Strength"] = "different" if heard - wanted else "matched"
        if checks["Strength"] == "different":
            reasons.append("A different strength was mentioned")

    qty = quantity_for_check(record)
    numbers = parse_numbers(readback)
    checks["Quantity"] = "not said"
    if qty is not None and qty in numbers:
        checks["Quantity"] = "different" if qty < (request.get("quantity") or 1) else "matched"

    # A lone "ek vial" is a quantity, not a per-unit price.
    each = _has(text, _EACH) or any(
        f" {record.get('price_inr')} {word} " in f" {text} " for word in ("ek", "एक")
    )
    total = _has(text, _TOTAL)
    basis = record.get("price_basis")
    checks["Price"] = "not said"
    if (each and total) or (each and basis == "total") or (total and basis == "per_unit"):
        checks["Price"] = "different"
        reasons.append("The price basis differs from the record")
    elif (each or total) and record.get("price_inr") in numbers:
        checks["Price"] = "matched"

    # Corrections already rejected by the numeric gate should not show a matching price.
    if any(n not in numbers for n in parse_numbers(reply)) and _has(
        reply, ("ka hai", "का है", "rupees", "रुपये", "రూపాయలు", "price")
    ):
        checks["Price"] = "different"

    # Use shop promises anywhere, never an unaccepted agent offer.
    hold: Status = "not said"
    for turn in shop_turns:
        promise = _promise(_phrase(turn))
        if promise != "not said":
            hold = promise
    if readback_affirmed(reply_text, numbers) and hold != "different":
        spoken = _promise(readback)
        if spoken != "not said":
            hold = spoken
    answer = _promise(reply)
    checks["Hold"] = answer if answer != "not said" else hold
    return Binding(not reasons, "needs_check" if reasons else None, reasons, checks)
