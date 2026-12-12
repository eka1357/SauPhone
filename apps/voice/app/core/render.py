"""Render user-facing spoken lines from `lines.yaml` (read-backs, results, clarify questions).

Every spoken object has the same shape (API_CONTRACT.md section 3): `text` is what TTS speaks
(Devanagari for Hindi, Telugu script for Telugu), `display` is what the English UI shows (Hinglish
in Latin script for Hindi) or None to show `text`.
"""

from __future__ import annotations

import re
import string
from collections.abc import Callable, Mapping
from typing import Any, Final

from app.core.numbers import number_words, words

# Hindi speech gets a Hinglish display line; Telugu and English display their own text.
_DISPLAY_VARIANT: Final[dict[str, str]] = {"hi-IN": "hi-Latn"}

_TRAILING_UNTIL: Final = {"तक", "tak", "వరకు", "లోపు", "till"}
_LEADING_UNTIL: Final = {"until", "by", "till"}

# word -> concept
_CONCEPTS: Final[dict[str, str]] = {
    "kal": "tomorrow",
    "tomorrow": "tomorrow",
    "कल": "tomorrow",
    "రేపు": "tomorrow",
    "aaj": "today",
    "today": "today",
    "आज": "today",
    "ఈరోజు": "today",
    "parso": "dayafter",
    "परसों": "dayafter",
    "ఎల్లుండి": "dayafter",
    "subah": "morning",
    "morning": "morning",
    "सुबह": "morning",
    "ఉదయం": "morning",
    "dopahar": "afternoon",
    "afternoon": "afternoon",
    "दोपहर": "afternoon",
    "మధ్యాహ్నం": "afternoon",
    "shaam": "evening",
    "evening": "evening",
    "शाम": "evening",
    "సాయంత్రం": "evening",
    "raat": "night",
    "night": "night",
    "रात": "night",
    "రాత్రి": "night",
    "tonight": "tonight",
    "baje": "baje",
    "bje": "baje",
    "बजे": "baje",
    "గంటల": "baje",
    "tak": "drop",
    "by": "drop",
    "until": "drop",
    "లోపు": "drop",
    "వరకు": "drop",
    "का": "drop",
}

_CONCEPT_WORDS: Final[dict[str, dict[str, str]]] = {
    "hi-IN": {
        "tomorrow": "कल",
        "today": "आज",
        "dayafter": "परसों",
        "morning": "सुबह",
        "afternoon": "दोपहर",
        "evening": "शाम",
        "night": "रात",
        "tonight": "आज रात",
        "baje": "बजे",
        "tak": "तक",
    },
    "hi-Latn": {
        "tomorrow": "kal",
        "today": "aaj",
        "dayafter": "parso",
        "morning": "subah",
        "afternoon": "dopahar",
        "evening": "shaam",
        "night": "raat",
        "tonight": "aaj raat",
        "baje": "baje",
        "tak": "tak",
    },
    "te-IN": {
        "tomorrow": "రేపు",
        "today": "ఈరోజు",
        "dayafter": "ఎల్లుండి",
        "morning": "ఉదయం",
        "afternoon": "మధ్యాహ్నం",
        "evening": "సాయంత్రం",
        "night": "రాత్రి",
        "tonight": "ఈ రాత్రి",
        "baje": "గంటల",
        "tak": "",
    },
    "kn-IN": {
        "tomorrow": "ನಾಳೆ",
        "today": "ಇವತ್ತು",
        "dayafter": "ನಾಡಿದ್ದು",
        "morning": "ಬೆಳಿಗ್ಗೆ",
        "afternoon": "ಮಧ್ಯಾಹ್ನ",
        "evening": "ಸಂಜೆ",
        "night": "ರಾತ್ರಿ",
        "tonight": "ಇವತ್ತು ರಾತ್ರಿ",
        "baje": "ಗಂಟೆ",
        "tak": "",
    },
    "en-IN": {
        "tomorrow": "tomorrow",
        "today": "today",
        "dayafter": "day after tomorrow",
        "morning": "morning",
        "afternoon": "afternoon",
        "evening": "evening",
        "night": "night",
        "tonight": "tonight",
        "baje": "",
        "tak": "",
    },
}


_FORMATTER: Final = string.Formatter()
_SPACE_BEFORE_PUNCT: Final = re.compile(r"\s+([,.;:!?।])")
_MULTI_SPACE: Final = re.compile(r"[ ]{2,}")
_EMPTY_VALUES: Final = (None, "", "None", "null")


def fill_template(template: str, values: Mapping[str, Any]) -> str:
    """`str.format` that never prints a missing value: no "None", "null" or "{name}" on screen.

    A missing, None or empty variable renders as nothing; the spaces around it are then tidied.
    Lines whose variables are all present come out exactly as `str.format` would make them.
    """
    out: list[str] = []
    gap = False
    for literal, name, spec, conversion in _FORMATTER.parse(template):
        out.append(literal)
        if name is None:
            continue
        value = values.get(name)
        if value in _EMPTY_VALUES:
            gap = True
            continue
        if conversion:
            value = _FORMATTER.convert_field(value, conversion)
        out.append(_FORMATTER.format_field(value, spec or ""))
    text = "".join(out)
    if gap:
        text = _SPACE_BEFORE_PUNCT.sub(lambda m: m.group(1), _MULTI_SPACE.sub(" ", text)).strip()
    return text


def localize_needed_by(text: str | None, variant: str, *, keep_tak: bool = False) -> str:
    """Re-express "kal subah 9 baje tak" in another language variant, word by word."""
    if not text:
        return ""
    table = _CONCEPT_WORDS.get(variant, _CONCEPT_WORDS["en-IN"])
    out: list[str] = []
    for token in words_and_digits(text):
        concept = _CONCEPTS.get(token)
        if concept is None:
            out.append(token)
        elif concept == "drop":
            if keep_tak and table.get("tak"):
                out.append(table["tak"])
        else:
            word = table.get(concept, token)
            if word:
                out.append(word)
    return " ".join(out)


def words_and_digits(text: str) -> list[str]:
    """Tokens (digits included) in order, for needed-by localisation."""
    from app.core.numbers import tokenize

    return tokenize(text)


def strip_until(text: str) -> str:
    """Remove "tak"/"until" wrappers so templates can add their own."""
    parts = text.split()
    if parts and parts[-1].lower() in _TRAILING_UNTIL:
        parts = parts[:-1]
    if parts and parts[0].lower() in _LEADING_UNTIL:
        parts = parts[1:]
    return " ".join(parts)


class Renderer:
    """Fills `lines.yaml` templates for one playbook."""

    def __init__(self, lines: Mapping[str, Any]) -> None:
        self._lines = lines

    # -- building blocks -------------------------------------------------------------------

    def template(self, section: str, key: str, variant: str) -> str:
        block = self._lines[section][key]
        return str(block.get(variant) or block.get("en-IN") or next(iter(block.values())))

    def unit_word(self, unit: str | None, quantity: int, variant: str) -> str:
        if not unit:
            return ""
        entry = self._lines.get("units", {}).get(unit)
        if entry is None:
            return unit
        forms = entry.get(variant) or entry.get("en-IN") or {}
        return str(forms.get("one" if quantity == 1 else "many", unit))

    def form_word(self, form: str | None, variant: str) -> str:
        if not form:
            return ""
        entry = self._lines.get("forms", {}).get(form)
        if entry is None:
            return form
        return str(entry.get(variant) or entry.get("en-IN") or form)

    def spoken(
        self,
        section: str,
        key: str,
        lang: str,
        variables: Callable[[str], Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Render `section.key` for `lang`, plus its display variant when there is one."""
        text = fill_template(self.template(section, key, lang), variables(lang))
        display_variant = _DISPLAY_VARIANT.get(lang)
        display = (
            fill_template(self.template(section, key, display_variant), variables(display_variant))
            if display_variant
            else None
        )
        return {"text": text, "language": lang, "display": display}

    # -- user-side lines -------------------------------------------------------------------

    def readback(self, request: Mapping[str, Any], lang: str) -> dict[str, Any]:
        """The read-back the user confirms before any shop is called."""
        medicine = request["medicine"]
        quantity = int(request.get("quantity") or 1)
        needed_text = (request.get("needed_by") or {}).get("text") or "aaj"
        area = str(request["area"]).split(",")[0].strip()

        def variables(variant: str) -> dict[str, Any]:
            name_parts = [str(medicine["display"])]
            if medicine.get("strength"):
                name_parts.append(str(medicine["strength"]))
            form = self.form_word(medicine.get("form"), variant)
            if form:
                name_parts.append(form)
            keep_tak = variant in ("hi-IN", "hi-Latn")
            return {
                "medicine": " ".join(name_parts),
                "quantity_words": number_words(quantity, variant),
                "unit": self.unit_word(request.get("unit"), quantity, variant),
                "area": area,
                "needed_by": localize_needed_by(needed_text, variant, keep_tak=keep_tak),
                "name": request["requester_first_name"],
            }

        return self.spoken("user", "readback", lang, variables)

    def found(
        self,
        request: Mapping[str, Any],
        shop: Mapping[str, Any],
        result: Mapping[str, Any],
        lang: str,
    ) -> dict[str, Any]:
        """The spoken result when a shop confirmed a hold."""
        quantity = int(result.get("hold_quantity") or result.get("quantity_available") or 1)
        needed_text = (request.get("needed_by") or {}).get("text")
        hold_text = result.get("hold_until_text") or needed_text or ""

        def variables(variant: str) -> dict[str, Any]:
            landmark = shop.get("landmark", {})
            if variant == "hi-Latn" and needed_text:
                held = localize_needed_by(needed_text, "hi-Latn")
            else:
                held = strip_until(str(hold_text))
            return {
                "shop": shop["name"],
                "landmark": landmark.get(variant) or landmark.get(lang) or shop["address"],
                "quantity_words": number_words(quantity, variant),
                "unit": self.unit_word(result.get("unit"), quantity, variant),
                "price": result.get("price_inr", ""),
                "held_until": held,
            }

        key = (
            "found_unconfirmed"
            if result.get("price_inr") and not result.get("price_basis")
            else "found"
        )
        if result.get("price_basis") == "total":
            key = "found_total"
        return self.spoken("user", key, lang, variables)

    def partial_suffix(self, remaining: int, lang: str) -> str:
        return fill_template(
            self.template("user", "found_partial_suffix", lang), {"remaining": remaining}
        )

    def available_partial_suffix(self, available: int, requested: int, lang: str) -> str:
        """Holds off, the best shop has fewer than asked: "Only 1 of 2 reported available"."""
        return fill_template(
            self.template("user", "available_partial_suffix", lang),
            {"available": available, "requested": requested},
        )

    def available_no_hold(self, shop: Mapping[str, Any], lang: str) -> dict[str, Any]:
        return self.spoken("user", "available_no_hold", lang, lambda _v: {"shop": shop["name"]})

    def available_reserve(
        self, shop: Mapping[str, Any], result: Mapping[str, Any], lang: str
    ) -> dict[str, Any]:
        """nearby-live, holds off: never claim 'each' when price_basis is missing."""
        price = result.get("price_inr", "")
        basis = result.get("price_basis")
        if basis == "per_unit":
            key = "available_reserve"
        elif basis == "total":
            key = "available_reserve_total"
        else:
            key = "available_reserve_unconfirmed"
        return self.spoken("user", key, lang, lambda _v: {"shop": shop["name"], "price": price})

    def _not_found_counts_sentence(self, counts: Mapping[str, int] | None, variant: str) -> str:
        if not counts:
            return ""
        order = (
            "no_stock",
            "no_answer",
            "needs_check",
            "declined",
            "no_consent",
            "automated",
            "failed",
        )
        parts: list[str] = []
        table = self._lines.get("not_found_counts", {})
        for key in order:
            value = int(counts.get(key) or 0)
            if value <= 0:
                continue
            entry = table.get(key, {})
            template = str(entry.get(variant) or entry.get("en-IN") or "")
            if template:
                parts.append(fill_template(template, {"k": value}))
        if not parts:
            return ""
        end = "।" if variant == "hi-IN" else "."
        return ", ".join(parts) + end

    def not_found(
        self,
        shops_called: int,
        referral: str | None,
        lang: str,
        *,
        counts: Mapping[str, int] | None = None,
        can_call_more: bool = False,
    ) -> dict[str, Any]:
        def variables(variant: str) -> dict[str, Any]:
            counts_sentence = self._not_found_counts_sentence(counts, variant)
            referral_sentence = ""
            if referral:
                referral_sentence = fill_template(
                    self.template("user", "referral_sentence", variant),
                    {"referral_name": referral},
                )
            next_batch_sentence = (
                self.template("user", "not_found_next_batch", variant) if can_call_more else ""
            )
            return {
                "n": shops_called,
                "counts_sentence": counts_sentence,
                "referral_sentence": referral_sentence,
                "next_batch_sentence": next_batch_sentence,
            }

        spoken = self.spoken("user", "not_found", lang, variables)
        # Collapse extra spaces left behind when optional sentences are empty.
        spoken["text"] = " ".join(spoken["text"].split())
        if spoken["display"]:
            spoken["display"] = " ".join(spoken["display"].split())
        return spoken

    def calling_now(self, shops: int, lang: str) -> dict[str, Any]:
        return self.spoken("user", "calling_now", lang, lambda _v: {"n": shops})


def first_word(text: str) -> str:
    """First word of a string, normalised (used for loose area matching)."""
    parts = words(text)
    return parts[0] if parts else ""
