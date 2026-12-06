"""Keyless request parser: "Papa ke liye Cisplatin 50 mg ..." -> a medicine request (no API key).

This is the rule-based twin of the LLM intake in `playbooks/medicine_hunt/intake_prompt.md`. It
reads the medicine catalog and the phrase lexicon of the playbook, so nothing about medicines is
hardcoded here. It understands Hindi (Devanagari and Latin), Telugu and English, spoken or typed.

It is deliberately conservative. It only fills a field when it can point at the words that gave
it, asks one clarifying question at a time (`clarify_order` of the playbook), and the caller always
shows the spoken read-back so the user confirms before any shop is phoned.
"""

from __future__ import annotations

import difflib
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from app.core.needed_by import resolve_needed_by
from app.core.numbers import TOKEN_RE, normalize_text, parse_numbers
from app.core.render import Renderer

LANGUAGES: Final = ("hi-IN", "te-IN", "en-IN")
FUZZY_CUTOFF: Final = 0.88
# A word this close to a restricted name is refused too: "Rivotrill", "alprazolum" (INV-7).
RESTRICTED_FUZZY_CUTOFF: Final = 0.8
MAX_FREE_TEXT_TOKENS: Final = 3
FREE_TEXT_UNIT: Final = "strip"
MEDICINE_SOURCES: Final = ("catalog", "as_said", "llm")
MAX_NAME_TOKENS: Final = 1
DEFAULT_CLARIFY_ORDER: Final = ("medicine", "strength", "area", "requester_first_name")
SEGMENT_BREAKS: Final = frozenset(",.;:!?।\n\r")


class RestrictedMedicineError(Exception):
    """The requested medicine is on the restricted list (INV-7): never searched, never phoned."""

    def __init__(self, medicine_id: str, display: str, reason: str | None) -> None:
        super().__init__(f"restricted medicine: {medicine_id}")
        self.medicine_id = medicine_id
        self.display = display
        self.reason = reason


# -- lexicon ---------------------------------------------------------------------------------


def _norm_word(word: str) -> str:
    return unicodedata.normalize("NFC", str(word)).lower()


def _word_set(items: Iterable[Any]) -> frozenset[str]:
    return frozenset(_norm_word(str(item)) for item in items)


def _word_map(mapping: Mapping[str, Iterable[Any]]) -> dict[str, str]:
    return {_norm_word(str(w)): canonical for canonical, words in mapping.items() for w in words}


def _key_tuple(phrase: str) -> tuple[str, ...]:
    return tuple(TOKEN_RE.findall(normalize_text(phrase)))


@dataclass(frozen=True)
class Lexicon:
    """Phrase vocabulary from `intake_lexicon.yaml`, normalised for matching."""

    unit_words: dict[str, str]
    form_words: dict[str, str]
    strength_unit_words: dict[str, str]
    name_markers: frozenset[str]
    name_connectors: frozenset[str]
    name_fillers: frozenset[str]
    relations: frozenset[str]
    area_after: tuple[tuple[str, ...], ...]
    area_before: tuple[tuple[str, ...], ...]
    places: dict[tuple[str, ...], str]
    city_words: frozenset[str]
    day_words: frozenset[str]
    period_words: frozenset[str]
    clock_words: frozenset[str]
    until_after: frozenset[str]
    until_before: frozenset[str]
    stopwords: frozenset[str]
    fillers: frozenset[str]
    hinglish: frozenset[str]
    english: frozenset[str]
    telugu_roman: frozenset[str]

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Lexicon:
        def phrases(key: str) -> tuple[tuple[str, ...], ...]:
            found = [tuple(_norm_word(w) for w in seq) for seq in data.get(key, [])]
            return tuple(sorted(found, key=len, reverse=True))

        return cls(
            unit_words=_word_map(data.get("units", {})),
            form_words=_word_map(data.get("forms", {})),
            strength_unit_words=_word_map(data.get("strength_units", {})),
            name_markers=_word_set(data.get("name_markers", [])),
            name_connectors=_word_set(data.get("name_connectors", [])),
            name_fillers=_word_set(data.get("name_fillers", [])),
            relations=_word_set(data.get("relations", [])),
            area_after=phrases("area_after"),
            area_before=phrases("area_before"),
            places={_key_tuple(k): str(v) for k, v in data.get("places", {}).items()},
            city_words=_word_set(data.get("city_words", [])),
            day_words=_word_set(data.get("time_days", [])),
            period_words=_word_set(data.get("time_periods", [])),
            clock_words=_word_set(data.get("time_clock", [])),
            until_after=_word_set(data.get("time_until_after", [])),
            until_before=_word_set(data.get("time_until_before", [])),
            stopwords=_word_set(data.get("stopwords", [])),
            fillers=_word_set(data.get("filler_words", [])),
            hinglish=_word_set(data.get("hinglish_markers", [])),
            english=_word_set(data.get("english_markers", [])),
            telugu_roman=_word_set(data.get("telugu_roman_markers", [])),
        )


# -- tokens ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tok:
    """A word or number in the input, with where it sits (for slicing the original text)."""

    text: str
    norm: str
    start: int
    end: int
    seg: int

    @property
    def is_digits(self) -> bool:
        return self.norm[:1].isdigit()


def tokenize_spans(text: str) -> list[Tok]:
    """Tokens with offsets; `seg` changes at every comma, full stop, danda or line break."""
    tokens: list[Tok] = []
    seg = 0
    previous_end = 0
    for match in TOKEN_RE.finditer(text):
        gap = text[previous_end : match.start()]
        if tokens and any(ch in SEGMENT_BREAKS for ch in gap):
            seg += 1
        raw = match.group()
        tokens.append(Tok(raw, normalize_text(raw), match.start(), match.end(), seg))
        previous_end = match.end()
    return tokens


def _in_range(char: str, low: int, high: int) -> bool:
    return low <= ord(char) <= high


def detect_language(text: str, lexicon: Lexicon, hint: str | None = None) -> str:
    """Script first (Telugu, Devanagari), then marker words for Latin-script text."""
    telugu = sum(1 for c in text if _in_range(c, 0x0C00, 0x0C7F))
    devanagari = sum(1 for c in text if _in_range(c, 0x0900, 0x097F))
    if telugu >= 3 and telugu >= devanagari:
        return "te-IN"
    if devanagari >= 3:
        return "hi-IN"
    words = [normalize_text(w) for w in TOKEN_RE.findall(text)]
    hindi = sum(1 for w in words if w in lexicon.hinglish)
    english = sum(1 for w in words if w in lexicon.english)
    telugu_roman = sum(1 for w in words if w in lexicon.telugu_roman)
    if telugu_roman > hindi and telugu_roman > english:
        return "te-IN"
    if hindi > 0 and hindi >= english:
        return "hi-IN"
    if english > 0:
        return "en-IN"
    if hint is not None and hint in LANGUAGES:
        return hint
    return "en-IN"


def _title(text: str) -> str:
    """Capitalise Latin words typed in lower case; leave other scripts and typed capitals alone."""
    return " ".join(w.capitalize() if w.isascii() and w.islower() else w for w in text.split())


def _format_number(value: float) -> str:
    return f"{value:g}"


# -- extraction ------------------------------------------------------------------------------


@dataclass
class Found:
    """Everything the rules recognised in one utterance (or in the previous request)."""

    medicine_ids: list[str] = field(default_factory=list)
    medicine_text: str | None = None
    medicine_conf: float = 0.0
    strength: str | None = None
    strength_conf: float = 0.0
    form: str | None = None
    quantity: int | None = None
    unit: str | None = None
    area: str | None = None
    area_conf: float = 0.0
    name: str | None = None
    name_conf: float = 0.0
    needed_text: str | None = None
    anchor: int | None = None  # first token of strength / quantity / form (for unknown medicines)
    # Not in the catalog: the user's own words are the name ("as_said"), or the LLM's copy ("llm").
    medicine_free: str | None = None

    def is_empty(self) -> bool:
        return not (
            self.medicine_ids
            or self.strength
            or self.form
            or self.quantity
            or self.unit
            or self.area
            or self.name
            or self.needed_text
        )


class IntakeParser:
    """Rule-based `POST /api/intake/parse` (API_CONTRACT.md section 3)."""

    def __init__(
        self,
        *,
        medicines: Mapping[str, Mapping[str, Any]],
        lexicon: Mapping[str, Any],
        lines: Mapping[str, Any],
        config: Mapping[str, Any],
        needed_by_rules: Mapping[str, Any] | None = None,
    ) -> None:
        self._medicines = medicines
        self._lex = Lexicon.from_data(lexicon)
        self._renderer = Renderer(lines)
        request_config = config.get("request", {})
        self._order: tuple[str, ...] = tuple(
            request_config.get("clarify_order", DEFAULT_CLARIFY_ORDER)
        )
        self._rules = dict(needed_by_rules) if needed_by_rules else None
        self._default_needed: dict[str, str] = {}
        for item in request_config.get("fields", []):
            if item.get("key") == "needed_by":
                self._default_needed = dict(item.get("default_text", {}))
        self._aliases: dict[tuple[str, ...], list[str]] = {}
        for medicine_id, medicine in medicines.items():
            for alias in medicine.get("aliases", []):
                ids = self._aliases.setdefault(_key_tuple(str(alias)), [])
                if medicine_id not in ids:
                    ids.append(medicine_id)
        self._alias_lengths = sorted({len(key) for key in self._aliases}, reverse=True)
        self._alias_words = frozenset(word for key in self._aliases for word in key)
        self._fuzzy_words = sorted(
            word
            for key in self._aliases
            if len(key) == 1
            for word in key
            if word.isascii() and len(word) >= 6
        )
        self._known = (
            self._lex.stopwords
            | self._lex.fillers
            | self._lex.relations
            | self._lex.city_words
            | self._lex.day_words
            | self._lex.period_words
            | self._lex.clock_words
            | self._lex.until_after
            | self._lex.until_before
            | self._lex.name_markers
            | self._lex.name_connectors
            | self._lex.name_fillers
            | frozenset(self._lex.unit_words)
            | frozenset(self._lex.form_words)
            | frozenset(self._lex.strength_unit_words)
            | self._alias_words
        )
        self._place_words = frozenset(word for key in self._lex.places for word in key)
        self.assist_prompt = ""  # intake_assist_prompt.md, set by from_playbook
        self._restricted_words = sorted(
            key[0]
            for key, ids in self._aliases.items()
            if len(key) == 1
            and key[0].isascii()
            and len(key[0]) >= 5
            and any(medicines[i].get("restricted") for i in ids)
        )

    @property
    def lexicon(self) -> Lexicon:
        return self._lex

    @classmethod
    def from_playbook(cls, playbook: Any) -> IntakeParser:
        parser = cls(
            medicines=playbook.medicines,
            lexicon=playbook.lexicon,
            lines=playbook.lines,
            config=playbook.config,
            needed_by_rules=playbook.needed_by_rules,
        )
        parser.assist_prompt = str(getattr(playbook, "intake_assist_prompt", "") or "")
        return parser

    # -- public ------------------------------------------------------------------------------

    def parse(
        self,
        text: str,
        *,
        language: str | None = None,
        previous: Mapping[str, Any] | None = None,
        now: datetime | None = None,
        assist: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Parse one utterance. Raises `RestrictedMedicineError` for restricted medicines.

        `assist` is a validated LLM extraction (app/core/intake_llm.py): it only fills fields the
        rules left empty, and its medicine still goes through the catalog and the restricted list.
        """
        clean = unicodedata.normalize("NFC", text).strip()
        tokens = tokenize_spans(clean)
        hint = language or (str(previous.get("language")) if previous else None)
        lang = detect_language(clean, self._lex, hint)
        base = self._found_from_request(previous) if previous else Found()
        has_medicine = bool(base.medicine_ids or base.medicine_free)
        found = self._extract(clean, tokens, bare_guess=not has_medicine)
        if assist:
            self._apply_assist(found, assist)
        if previous and found.is_empty():
            self._fill_pending(base, tokens)
            merged = base
        elif previous:
            merged = self._merge(base, found)
        else:
            merged = found
        return self._build(merged, lang, clean, now)

    # -- extraction --------------------------------------------------------------------------

    def _extract(self, text: str, tokens: Sequence[Tok], *, bare_guess: bool = True) -> Found:
        found = Found()
        claimed: set[int] = set()
        self._find_medicine(tokens, found, claimed)
        self._find_strength(tokens, found, claimed)
        self._find_quantity_and_unit(tokens, found, claimed)
        self._find_form(tokens, found, claimed)
        self._find_needed_by(text, tokens, found, claimed)
        self._find_area(tokens, found, claimed)
        self._find_name(tokens, found, claimed)
        if not found.medicine_ids:
            self._guess_unknown_medicine(tokens, found, claimed, bare=bare_guess)
        return found

    def _guess_unknown_medicine(
        self, tokens: Sequence[Tok], found: Found, claimed: set[int], *, bare: bool = True
    ) -> None:
        """A medicine that is not in the catalog, in the user's own words ("Xyzomab 20 mg").

        First the words just before a strength, quantity or form. Without one (and only when no
        medicine is known yet, `bare`), the first run of open words: "Xyzomab chahiye".
        """
        words: list[Tok] = []
        if found.anchor is not None:
            index = found.anchor - 1
            seg = tokens[found.anchor].seg
            while index >= 0 and len(words) < MAX_FREE_TEXT_TOKENS and tokens[index].seg == seg:
                if index in claimed or not self._is_free_word(tokens[index]):
                    break
                words.insert(0, tokens[index])
                index -= 1
        if not words and bare:
            # Only when the leftover words are one short run: "Xyzomab chahiye" is a name,
            # "hello can you help me" is not.
            free = [i for i, t in enumerate(tokens) if i not in claimed and self._is_free_word(t)]
            contiguous = all(
                b == a + 1 and tokens[a].seg == tokens[b].seg
                for a, b in zip(free, free[1:], strict=False)
            )
            if 1 <= len(free) <= MAX_FREE_TEXT_TOKENS and contiguous:
                words = [tokens[i] for i in free]
        if words:
            found.medicine_text = " ".join(t.text for t in words)
            found.medicine_free = "as_said"
            found.medicine_conf = 0.4
            claimed.update(tokens.index(t) for t in words)

    def _is_free_word(self, token: Tok) -> bool:
        """A word that can be part of a medicine name the catalog does not know."""
        return (
            self._is_open_word(token)
            and token.norm not in self._place_words
            and token.norm not in self._lex.hinglish
            and token.norm not in self._lex.english
            and token.norm not in self._lex.telugu_roman
        )

    def _find_medicine(self, tokens: Sequence[Tok], found: Found, claimed: set[int]) -> None:
        norms = [t.norm for t in tokens]
        ids: list[str] = []
        first_span: tuple[int, int] | None = None
        index = 0
        while index < len(tokens):
            matched = False
            for length in self._alias_lengths:
                if index + length > len(tokens):
                    continue
                key = tuple(norms[index : index + length])
                if key in self._aliases:
                    for medicine_id in self._aliases[key]:
                        if medicine_id not in ids:
                            ids.append(medicine_id)
                    first_span = first_span or (index, index + length)
                    claimed.update(range(index, index + length))
                    index += length
                    matched = True
                    break
            if not matched:
                index += 1
        if ids and first_span:
            start, end = first_span
            found.medicine_ids = ids
            found.medicine_text = _slice(tokens, start, end)
            found.medicine_conf = 0.95 if len(ids) == 1 else 0.5
            return
        self._fuzzy_medicine(tokens, found, claimed)

    def _fuzzy_medicine(self, tokens: Sequence[Tok], found: Found, claimed: set[int]) -> None:
        """Tolerate one-letter typos ("cisplatn") in long Latin medicine names."""
        for index, token in enumerate(tokens):
            word = token.norm
            if (
                not word.isascii()
                or not word.isalpha()
                or len(word) < 6
                or word in self._known
                or word in self._place_words
            ):
                continue
            close = difflib.get_close_matches(word, self._fuzzy_words, n=2, cutoff=FUZZY_CUTOFF)
            if not close:
                continue
            ids: list[str] = []
            for alias_word in close:
                for medicine_id in self._aliases.get((alias_word,), []):
                    if medicine_id not in ids:
                        ids.append(medicine_id)
            found.medicine_ids = ids
            found.medicine_text = token.text
            found.medicine_conf = 0.75 if len(ids) == 1 else 0.5
            claimed.add(index)
            return

    def _number_before(self, tokens: Sequence[Tok], end: int) -> tuple[float, int] | None:
        """The number spoken or typed immediately before `tokens[end]` as (value, start index)."""
        if end <= 0:
            return None
        seg = tokens[end - 1].seg
        best: tuple[float, int] | None = None
        for length in range(1, 5):
            start = end - length
            if start < 0 or tokens[start].seg != seg:
                break
            window = tokens[start:end]
            if length == 1 and window[0].is_digits:
                value = _safe_float(window[0].norm)
                return (value, start) if value is not None else None
            if any(t.is_digits for t in window):
                break  # digits stand alone: "450 do vial" is 2 vials, not 452
            numbers = parse_numbers(" ".join(t.norm for t in window))
            if len(numbers) == 1 and parse_numbers(window[0].norm):
                best = (float(numbers[0]), start)
            elif len(numbers) > 1 and best is not None:
                break
        return best

    def _find_strength(self, tokens: Sequence[Tok], found: Found, claimed: set[int]) -> None:
        for index, token in enumerate(tokens):
            unit = self._lex.strength_unit_words.get(token.norm)
            if unit is None or index in claimed:
                continue
            number = self._number_before(tokens, index)
            if number is None:
                continue
            value, start = number
            found.strength = f"{_format_number(value)} {unit}"
            found.strength_conf = 0.97
            found.anchor = start if found.anchor is None else min(found.anchor, start)
            claimed.update(range(start, index + 1))
            return
        # A bare number that equals one of the medicine's usual strengths: "Carbo 450".
        options = self._common_strengths(found.medicine_ids)
        if not options:
            return
        for index, token in enumerate(tokens):
            if not token.is_digits or index in claimed or self._is_clock_number(tokens, index):
                continue
            next_token = tokens[index + 1] if index + 1 < len(tokens) else None
            if next_token is not None and next_token.norm in self._lex.unit_words:
                continue
            for option in options:
                if _strength_value(option) == _safe_float(token.norm):
                    found.strength = option
                    found.strength_conf = 0.85
                    claimed.add(index)
                    return

    def _common_strengths(self, medicine_ids: Sequence[str]) -> list[str]:
        if len(medicine_ids) != 1:
            return []
        medicine = self._medicines.get(medicine_ids[0], {})
        return [str(item) for item in medicine.get("common_strengths", [])]

    def _is_clock_number(self, tokens: Sequence[Tok], index: int) -> bool:
        following = tokens[index + 1].norm if index + 1 < len(tokens) else ""
        return following in self._lex.clock_words

    def _find_quantity_and_unit(
        self, tokens: Sequence[Tok], found: Found, claimed: set[int]
    ) -> None:
        for index, token in enumerate(tokens):
            unit = self._lex.unit_words.get(token.norm)
            if unit is None or index in claimed:
                continue
            number = self._number_before(tokens, index)
            if number is not None and _is_count(number[0]):
                found.quantity = int(number[0])
                found.unit = unit
                found.anchor = number[1] if found.anchor is None else min(found.anchor, number[1])
                claimed.update(range(number[1], index + 1))
                return
            if found.unit is None:
                found.unit = unit
                claimed.add(index)
        if found.quantity is not None:
            return
        # "2 cisplatin 50 mg": a number right in front of the medicine name.
        start = min((i for i in claimed if tokens[i].norm in self._alias_words), default=None)
        if start is not None:
            number = self._number_before(tokens, start)
            if number is not None and _is_count(number[0]):
                found.quantity = int(number[0])
                claimed.update(range(number[1], start))

    def _find_form(self, tokens: Sequence[Tok], found: Found, claimed: set[int]) -> None:
        for index, token in enumerate(tokens):
            form = self._lex.form_words.get(token.norm)
            if form is not None and index not in claimed:
                found.form = form
                found.anchor = index if found.anchor is None else min(found.anchor, index)
                claimed.add(index)
                return

    def _find_needed_by(
        self, text: str, tokens: Sequence[Tok], found: Found, claimed: set[int]
    ) -> None:
        """The longest run of day, part-of-day, clock and "until" words, as the user said it."""
        lex = self._lex

        def is_number(index: int) -> bool:
            token = tokens[index]
            return token.is_digits or bool(parse_numbers(token.norm))

        def kind(index: int) -> str | None:
            norm = tokens[index].norm
            if norm in lex.day_words or norm in lex.period_words:
                return "core"
            if norm in lex.clock_words:
                # "9 baje", "5 pm": only after a number ("I am Ravi" is not a time).
                return "core" if index > 0 and is_number(index - 1) else None
            if index not in claimed and self._is_clock_number(tokens, index) and is_number(index):
                return "core"
            if norm in lex.until_after or norm in lex.until_before:
                return "link"
            return None

        kinds = [kind(i) for i in range(len(tokens))]
        best: tuple[int, int] | None = None
        index = 0
        while index < len(tokens):
            if kinds[index] is None:
                index += 1
                continue
            last = index
            while (
                last + 1 < len(tokens)
                and kinds[last + 1] is not None
                and tokens[last + 1].seg == tokens[index].seg
            ):
                last += 1
            lo, hi = index, last
            # "tak" may end a phrase and "by" may start one, but not the other way round.
            while lo <= hi and kinds[lo] == "link" and tokens[lo].norm not in lex.until_before:
                lo += 1
            while hi >= lo and kinds[hi] == "link" and tokens[hi].norm not in lex.until_after:
                hi -= 1
            has_core = any(kinds[k] == "core" for k in range(lo, hi + 1))
            longer = best is None or (hi - lo) > (best[1] - best[0])
            if lo <= hi and has_core and longer and not self._is_greeting(tokens, lo, hi):
                best = (lo, hi)
            index = last + 1
        if best is None:
            return
        first, last_index = best
        found.needed_text = text[tokens[first].start : tokens[last_index].end]
        claimed.update(range(first, last_index + 1))

    def _is_greeting(self, tokens: Sequence[Tok], lo: int, hi: int) -> bool:
        """ "Good morning," at the start of a message is a greeting, not a deadline."""
        if lo != hi or tokens[lo].norm not in self._lex.period_words:
            return False
        return lo > 0 and tokens[lo - 1].norm in ("good", "शुभ")

    def _find_area(self, tokens: Sequence[Tok], found: Found, claimed: set[int]) -> None:
        lex = self._lex
        norms = [t.norm for t in tokens]
        longest = max((len(key) for key in lex.places), default=1)
        for index in range(len(tokens)):
            for length in range(min(longest, len(tokens) - index), 0, -1):
                key = tuple(norms[index : index + length])
                if key in lex.places and not claimed.intersection(range(index, index + length)):
                    found.area = lex.places[key]
                    found.area_conf = 0.95
                    claimed.update(range(index, index + length))
                    self._claim_markers(norms, index, index + length, claimed)
                    return
        for marker in lex.area_after:
            for index in range(len(tokens) - len(marker) + 1):
                if tuple(norms[index : index + len(marker)]) != marker:
                    continue
                span = self._place_run(tokens, claimed, index - 1, step=-1)
                if span:
                    first, last = span
                    found.area = _title(_slice(tokens, first, last + 1))
                    found.area_conf = 0.8
                    claimed.update(range(first, index + len(marker)))
                    return
        for marker in lex.area_before:
            for index in range(len(tokens) - len(marker) + 1):
                if tuple(norms[index : index + len(marker)]) != marker:
                    continue
                span = self._place_run(tokens, claimed, index + len(marker), step=1)
                if span:
                    first, last = span
                    found.area = _title(_slice(tokens, first, last + 1))
                    found.area_conf = 0.8
                    claimed.update(range(index, last + 1))
                    return

    def _claim_markers(self, norms: list[str], start: int, end: int, claimed: set[int]) -> None:
        for marker in self._lex.area_after:
            if tuple(norms[end : end + len(marker)]) == marker:
                claimed.update(range(end, end + len(marker)))
                return
        for marker in self._lex.area_before:
            lo = start - len(marker)
            if lo >= 0 and tuple(norms[lo:start]) == marker:
                claimed.update(range(lo, start))
                return

    def _place_run(
        self, tokens: Sequence[Tok], claimed: set[int], start: int, *, step: int
    ) -> tuple[int, int] | None:
        """Up to three place-like words walking away from a marker, inside one segment."""
        collected: list[int] = []
        index = start
        while 0 <= index < len(tokens) and len(collected) < 3:
            token = tokens[index]
            if collected and token.seg != tokens[collected[0]].seg:
                break
            if index in claimed or not self._is_open_word(token):
                break
            collected.append(index)
            index += step
        if not collected:
            return None
        return (min(collected), max(collected))

    def _is_open_word(self, token: Tok) -> bool:
        """A word that is not number, function word, medicine, unit, relation or time word."""
        norm = token.norm
        if token.is_digits or len(norm) < 2 or norm in self._known:
            return False
        return not parse_numbers(norm)

    def _find_name(self, tokens: Sequence[Tok], found: Found, claimed: set[int]) -> None:
        lex = self._lex
        for index, token in enumerate(tokens):
            if token.norm not in lex.name_markers:
                continue
            before = tokens[index - 1] if index > 0 else None
            if before is not None and before.norm in lex.name_connectors and index >= 2:
                candidate_index = index - 2  # "Ravi ke naam pe"
            else:
                candidate_index = index + 1  # "naam Ravi", "my name is Ravi"
                while (
                    candidate_index < len(tokens)
                    and tokens[candidate_index].norm in lex.name_fillers
                    and candidate_index - index <= 3
                ):
                    candidate_index += 1
            if 0 <= candidate_index < len(tokens) and self._is_name(tokens[candidate_index]):
                found.name = _title(tokens[candidate_index].text)
                found.name_conf = 0.98
                claimed.update({index, candidate_index})
                return
        # Unmarked: the last short segment is a bare name ("..., Begumpet, Imran").
        last_seg = tokens[-1].seg if tokens else 0
        tail = [i for i, t in enumerate(tokens) if t.seg == last_seg and i not in claimed]
        has_earlier = any(t.seg < last_seg for t in tokens)
        if has_earlier and 1 <= len(tail) <= MAX_NAME_TOKENS:
            token = tokens[tail[0]]
            if self._is_name(token):
                found.name = _title(token.text)
                found.name_conf = 0.6
                claimed.add(tail[0])

    def _is_name(self, token: Tok) -> bool:
        norm = token.norm
        return (
            self._is_open_word(token)
            and norm not in self._place_words
            and len(norm) <= 30
            and _is_wordlike(token.text)
        )

    # -- merge with the previous request -----------------------------------------------------

    def _found_from_request(self, request: Mapping[str, Any]) -> Found:
        medicine = request.get("medicine") or {}
        needed = request.get("needed_by") or {}
        medicine_id = medicine.get("medicine_id")
        free_name = None if medicine_id else (medicine.get("display") or None)
        return Found(
            medicine_ids=[str(medicine_id)] if medicine_id else [],
            medicine_text=str(free_name) if free_name else medicine.get("query"),
            medicine_conf=0.95 if medicine_id else (0.4 if free_name else 0.0),
            medicine_free="as_said" if free_name else None,
            strength=medicine.get("strength"),
            strength_conf=0.97 if medicine.get("strength") else 0.0,
            form=medicine.get("form"),
            quantity=request.get("quantity"),
            unit=request.get("unit"),
            area=request.get("area"),
            area_conf=0.9 if request.get("area") else 0.0,
            name=request.get("requester_first_name"),
            name_conf=0.98 if request.get("requester_first_name") else 0.0,
            needed_text=needed.get("text"),
        )

    def _merge(self, base: Found, new: Found) -> Found:
        medicine_changed = bool(new.medicine_ids) and new.medicine_ids != base.medicine_ids
        free_changed = (
            not new.medicine_ids
            and bool(new.medicine_free and new.medicine_text)
            and not base.medicine_ids
            and new.medicine_text != base.medicine_text
        )
        if medicine_changed or free_changed:
            base.medicine_ids = new.medicine_ids
            base.medicine_text = new.medicine_text
            base.medicine_conf = new.medicine_conf
            base.medicine_free = new.medicine_free
            base.strength, base.strength_conf = None, 0.0
            base.form, base.unit = None, None
        if new.strength:
            base.strength, base.strength_conf = new.strength, new.strength_conf
        if new.form:
            base.form = new.form
        if new.quantity:
            base.quantity = new.quantity
        if new.unit:
            base.unit = new.unit
        if new.area:
            base.area, base.area_conf = new.area, new.area_conf
        if new.name:
            base.name, base.name_conf = new.name, new.name_conf
        if new.needed_text:
            base.needed_text = new.needed_text
        return base

    def _fill_pending(self, base: Found, tokens: Sequence[Tok]) -> None:
        """A bare answer ("Ameerpet", "Ravi", "50") fills the field that was just asked for."""
        pending = self._missing(base)
        if not pending or not tokens:
            return
        field_name = pending[0]
        if field_name == "area":
            run = [t for t in tokens if self._is_open_word(t)][:3]
            if run:
                base.area = _title(" ".join(t.text for t in run))
                base.area_conf = 0.7
        elif field_name == "requester_first_name":
            for token in tokens:
                if self._is_name(token):
                    base.name, base.name_conf = _title(token.text), 0.7
                    break
        elif field_name == "strength":
            options = self._common_strengths(base.medicine_ids)
            unit = options[0].split()[-1] if options else "mg"
            for token in tokens:
                parsed = parse_numbers(token.norm)
                spoken = float(parsed[0]) if parsed else None
                value = _safe_float(token.norm) if token.is_digits else spoken
                if value:
                    base.strength, base.strength_conf = f"{_format_number(value)} {unit}", 0.8
                    break

    # -- building the response ---------------------------------------------------------------

    def _missing(self, found: Found) -> list[str]:
        missing: list[str] = []
        for field_name in self._order:
            if field_name == "medicine" and len(found.medicine_ids) != 1:
                if not (found.medicine_free and found.medicine_text and not found.medicine_ids):
                    missing.append("medicine")
            elif (
                field_name == "strength"
                and len(found.medicine_ids) == 1
                and not found.strength
                and len(self._common_strengths(found.medicine_ids)) > 1
            ):
                missing.append("strength")
            elif field_name == "area" and not found.area:
                missing.append("area")
            elif field_name == "requester_first_name" and not found.name:
                missing.append("requester_first_name")
        return missing

    def _build(self, found: Found, lang: str, text: str, now: datetime | None) -> dict[str, Any]:
        medicine: Mapping[str, Any] = {}
        for candidate in found.medicine_ids:
            entry = self._medicines[candidate]
            if entry.get("restricted"):
                raise RestrictedMedicineError(
                    str(entry["id"]), str(entry["display"]), entry.get("restricted_reason")
                )
        if len(found.medicine_ids) == 1:
            medicine = self._medicines[found.medicine_ids[0]]
        free = bool(found.medicine_free and found.medicine_text and not found.medicine_ids)
        if free and found.medicine_text:
            hit = self.restricted_match(found.medicine_text)
            if hit is not None:
                raise RestrictedMedicineError(
                    str(hit["id"]), str(hit["display"]), hit.get("restricted_reason")
                )
        medicine_id = str(medicine["id"]) if medicine else None
        form = found.form
        if medicine and not form:
            forms = list(medicine.get("forms", []))
            form = str(forms[0]) if len(forms) == 1 else None
        unit = found.unit
        if medicine and not unit and medicine.get("units"):
            unit = str(medicine["units"][0])
        display = str(medicine["display"]) if medicine else None
        if free and found.medicine_text:
            display = _title(found.medicine_text)[:80]  # as said; the page asks to check spelling
            unit = unit or FREE_TEXT_UNIT
        query_parts = [found.medicine_text or display or "", found.strength or "", form or ""]
        needed_text = found.needed_text or self._default_needed_text(lang, text)
        needed_at = resolve_needed_by(needed_text, now or datetime.now().astimezone(), self._rules)
        request: dict[str, Any] = {
            "medicine": {
                "query": " ".join(part for part in query_parts if part).lower(),
                "medicine_id": medicine_id,
                "display": display,
                "strength": found.strength,
                "form": form,
            },
            "quantity": found.quantity,
            "unit": unit,
            "area": found.area,
            "needed_by": {
                "text": needed_text,
                "at": needed_at.isoformat() if needed_at else None,
            },
            "requester_first_name": found.name,
            "language": lang,
        }
        missing = self._missing(found)
        confidence: dict[str, float] = {}
        if medicine_id or free:
            confidence["medicine"] = found.medicine_conf
        if found.strength:
            confidence["strength"] = found.strength_conf
        if found.quantity:
            confidence["quantity"] = 0.99
        if found.area:
            confidence["area"] = found.area_conf
        if found.name:
            confidence["requester_first_name"] = found.name_conf
        clarify = self._clarify(missing[0], found, lang) if missing else None
        readback = None
        if not missing:
            render_request = dict(request)
            render_request["quantity"] = found.quantity or 1
            readback = self._renderer.readback(render_request, lang)
        return {
            "request": request,
            "confidence": confidence,
            "missing": missing,
            "clarify": clarify,
            "readback": readback,
            "parser": "rules+llm" if found.medicine_free == "llm" else "rules",
            "medicine_source": (
                "catalog" if medicine_id else (found.medicine_free if free else None)
            ),
        }

    def _default_needed_text(self, lang: str, text: str) -> str:
        devanagari = any(_in_range(c, 0x0900, 0x097F) for c in text)
        key = lang
        if lang == "hi-IN" and not devanagari:
            key = "hi-Latn"
        return self._default_needed.get(key) or self._default_needed.get("en-IN") or "today"

    def _clarify(self, field_name: str, found: Found, lang: str) -> dict[str, Any]:
        renderer = self._renderer
        options: list[dict[str, str]] | None = None
        if field_name == "medicine" and len(found.medicine_ids) > 1:
            labels = [str(self._medicines[i]["display"]) for i in found.medicine_ids]
            options = [
                {"label": lab, "value": i}
                for lab, i in zip(labels, found.medicine_ids, strict=True)
            ]
            head = ", ".join(labels[:-1])
            question = renderer.spoken(
                "user", "clarify_medicine", lang, lambda _v: {"a": head, "b": labels[-1]}
            )
        elif field_name == "medicine":
            question = renderer.spoken("user", "ask_medicine", lang, lambda _v: {})
        elif field_name == "strength":
            strengths = self._common_strengths(found.medicine_ids)
            options = [{"label": s, "value": s} for s in strengths]
            joined = " / ".join(strengths)
            question = renderer.spoken("user", "ask_strength", lang, lambda _v: {"options": joined})
        elif field_name == "area":
            question = renderer.spoken("user", "ask_area", lang, lambda _v: {})
        else:
            question = renderer.spoken("user", "ask_name", lang, lambda _v: {})
        return {"field": field_name, "question": question, "options": options}

    def restricted_match(self, text: str) -> Mapping[str, Any] | None:
        """The restricted entry a free-text name is, or is a near spelling of; else None."""
        tokens = tokenize_spans(unicodedata.normalize("NFC", text))
        norms = [t.norm for t in tokens]
        for length in self._alias_lengths:
            for start in range(len(norms) - length + 1):
                for medicine_id in self._aliases.get(tuple(norms[start : start + length]), []):
                    if self._medicines[medicine_id].get("restricted"):
                        return self._medicines[medicine_id]
        for word in norms:
            if len(word) < 5 or not word.isascii():
                continue
            close = difflib.get_close_matches(
                word, self._restricted_words, n=1, cutoff=RESTRICTED_FUZZY_CUTOFF
            )
            if close:
                return self._medicines[self._aliases[(close[0],)][0]]
        return None

    def _apply_assist(self, found: Found, assist: Mapping[str, Any]) -> None:
        """Fill what the rules left empty from a validated LLM extraction."""
        name = assist.get("medicine")
        if name and not found.medicine_ids:
            ids: list[str] = []
            words = TOKEN_RE.findall(normalize_text(str(name)))
            for length in self._alias_lengths:
                for start in range(len(words) - length + 1):
                    for medicine_id in self._aliases.get(tuple(words[start : start + length]), []):
                        if medicine_id not in ids:
                            ids.append(medicine_id)
                if ids:
                    break
            spans = tokenize_spans(unicodedata.normalize("NFC", str(name)))
            if ids:
                found.medicine_ids, found.medicine_conf = ids, 0.8 if len(ids) == 1 else 0.5
                found.medicine_text, found.medicine_free = str(name), None
            elif any(self._is_free_word(token) for token in spans):
                # Not in the catalogue: kept as said, and only if it is more than filler words.
                found.medicine_text, found.medicine_free = str(name), "llm"
                found.medicine_conf = 0.5
        if assist.get("strength") and not found.strength:
            found.strength, found.strength_conf = str(assist["strength"]), 0.7
        if assist.get("quantity") and not found.quantity:
            found.quantity = int(assist["quantity"])
        if assist.get("unit") and not found.unit:
            found.unit = str(assist["unit"])
        if assist.get("name") and str(assist["name"]).casefold() in self._lex.fillers:
            assist = {**assist, "name": None}
        if assist.get("name") and not found.name:
            found.name, found.name_conf = _title(str(assist["name"])), 0.7
        if assist.get("area") and not found.area:
            found.area, found.area_conf = _title(str(assist["area"])), 0.7

    def restricted_message(self, lang: str) -> dict[str, Any]:
        """The spoken refusal for restricted medicines (INV-7)."""
        return self._renderer.spoken("user", "restricted", lang, lambda _v: {})


# -- helpers ---------------------------------------------------------------------------------


def _slice(tokens: Sequence[Tok], first: int, stop: int) -> str:
    return " ".join(t.text for t in tokens[first:stop])


def _is_count(value: float) -> bool:
    """A plausible number of vials, strips or tablets."""
    return 1 <= value <= 99 and value == int(value)


def _is_wordlike(text: str) -> bool:
    """Letters and combining marks only (str.isalpha is False for Devanagari and Telugu marks)."""
    joiners = (chr(0x200C), chr(0x200D))
    return bool(text) and all(unicodedata.category(c)[0] in "LM" or c in joiners for c in text)


def _safe_float(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def _strength_value(strength: str) -> float | None:
    return _safe_float(strength.split()[0]) if strength.split() else None
