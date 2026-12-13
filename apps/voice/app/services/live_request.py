"""The request a live hunt dials with, resolved from the user's words and the reviewed catalogue.

CODEXSU P0 "Live medicine inputs can inherit demo defaults": a nearby or hybrid hunt never takes a
field from a demo scenario. Medicine identity, display, strength, form and unit are resolved here
together, once, at creation; an incomplete or inconsistent request is rejected before any dial.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from typing import Any, Final

from app.api.errors import ApiError
from app.core.playbook import Playbook

LIVE_LANGUAGES: Final = frozenset({"hi-IN", "te-IN", "en-IN"})
MAX_QUANTITY: Final = 50
DEFAULT_QUANTITY: Final = 1
FREE_TEXT_UNIT: Final = "strip"
_WORD: Final = re.compile(r"[^\W_]+", re.UNICODE)


def _clean(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text[:limit] if text else None


def _key(text: str) -> str:
    """Case, spacing and punctuation free: "Pan-D 40" and "pan d 40" are the same name."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(_WORD.findall(folded))


def _strength_key(text: str) -> str:
    return _key(text).replace(" ", "")


def _reject(detail: str) -> ApiError:
    return ApiError(400, "invalid_request", "The request is not complete", detail)


def restricted_by_name(text: str, playbook: Playbook) -> str | None:
    """The restricted entry whose display, generic name or alias appears in `text`, or None."""
    words = f" {_key(text)} "
    for medicine_id, entry in playbook.medicines.items():
        if not entry.get("restricted"):
            continue
        for name in (entry.get("display"), entry.get("generic_name"), *entry.get("aliases", [])):
            if isinstance(name, str) and _key(name) and f" {_key(name)} " in words:
                return medicine_id
    return None


def restricted_error() -> ApiError:
    return ApiError(
        422,
        "restricted_medicine",
        "Cannot search for this medicine",
        "We can't search for this one. Please ask your doctor or the hospital pharmacy.",
    )


def resolve_live_request(
    raw: Mapping[str, Any] | None,
    playbook: Playbook,
    *,
    require_area: bool,
    units: frozenset[str],
    restricted_match: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """A complete, events.schema.json-valid request, or `ApiError` before anything is dialled."""
    if not isinstance(raw, Mapping):
        raise _reject("Say which medicine you need, for whom and where.")
    raw_med = raw.get("medicine")
    if not isinstance(raw_med, Mapping):
        raise _reject("Say which medicine you need.")

    query = _clean(raw_med.get("query"), 120)
    said = _clean(raw_med.get("display"), 80) or (query[:80] if query else None)
    strength = _clean(raw_med.get("strength"), 30)
    form = _clean(raw_med.get("form"), 30)
    medicine_id = _clean(raw_med.get("medicine_id"), 80)

    if medicine_id is not None:
        entry = playbook.medicines.get(medicine_id)
        if entry is None:
            raise _reject("This medicine is not in the catalogue. Say its name again.")
        if entry.get("restricted"):
            raise restricted_error()
        display = str(entry["display"])[:80]
        strengths = [str(s) for s in entry.get("common_strengths", [])]
        if strength is not None and strengths:
            match = [s for s in strengths if _strength_key(s) == _strength_key(strength)]
            if not match:
                raise _reject(f"{display} is not listed as {strength}. Check the strength.")
            strength = match[0]
        elif strength is None and len(strengths) == 1:
            strength = strengths[0]
        forms = [str(f) for f in entry.get("forms", [])]
        if form is not None and forms and form not in forms:
            raise _reject(f"{display} is not listed as a {form}. Check the medicine.")
        if form is None and len(forms) == 1:
            form = forms[0]
        entry_units = [str(u) for u in entry.get("units", [])]
        default_unit = entry_units[0] if entry_units else FREE_TEXT_UNIT
    else:
        if said is None:
            raise _reject("Say which medicine you need.")
        display = said
        default_unit = FREE_TEXT_UNIT
    query = query or display
    for text in (display, query):
        if restricted_by_name(text, playbook) is not None:
            raise restricted_error()
        # Near spellings of a restricted name ("Rivotrill") are refused too (INV-7).
        if medicine_id is None and restricted_match is not None and restricted_match(text):
            raise restricted_error()

    unit = _clean(raw.get("unit"), 30)
    if unit is not None and unit not in units:
        raise _reject(f"Unknown unit: {unit}.")
    unit = unit or default_unit

    quantity_raw = raw.get("quantity")
    if quantity_raw is None:
        quantity = DEFAULT_QUANTITY
    elif (
        isinstance(quantity_raw, int)
        and not isinstance(quantity_raw, bool)
        and 1 <= quantity_raw <= MAX_QUANTITY
    ):
        quantity = quantity_raw
    else:
        raise _reject(f"Quantity must be 1 to {MAX_QUANTITY}.")

    first_name = _clean(raw.get("requester_first_name"), 30)
    if first_name is None:
        raise _reject("Say the first name the shop should use.")
    language = raw.get("language")
    if language not in LIVE_LANGUAGES:
        raise _reject("Unknown language.")
    area = _clean(raw.get("area"), 120)
    if require_area and area is None:
        raise _reject("Say the area or landmark to search near.")

    needed_by: dict[str, Any] | None = None
    raw_needed = raw.get("needed_by")
    if isinstance(raw_needed, Mapping):
        needed_by = {
            "text": _clean(raw_needed.get("text"), 120),
            "at": _clean(raw_needed.get("at"), 40),
        }

    return {
        "medicine": {
            "query": query[:120],
            "medicine_id": medicine_id,
            "display": display,
            "strength": strength,
            "form": form,
        },
        "quantity": quantity,
        "unit": unit,
        "area": area,
        "needed_by": needed_by,
        "requester_first_name": first_name,
        "language": language,
    }
