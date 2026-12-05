"""Number extraction from Hindi, Telugu, Kannada and English speech transcripts.

Used by the deterministic verification rules (`verify_rules.py`) and the keyless intake parser.
Covers digits, number words (Devanagari, romanised Hindi, Telugu and Kannada script, English),
Indian fractions ("sawa sau", "dhai sau", "saadhe chaar sau"), thousands, lakhs and the shorthand
"four thirty".

`parse_numbers` never returns phone numbers (digit strings of 7 or more digits) and ignores the
"each" in "chaar sau bees ka ek".
"""

from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------------------------

_HINDI_0_100 = [
    "शून्य",
    "एक",
    "दो",
    "तीन",
    "चार",
    "पाँच",
    "छह",
    "सात",
    "आठ",
    "नौ",
    "दस",
    "ग्यारह",
    "बारह",
    "तेरह",
    "चौदह",
    "पंद्रह",
    "सोलह",
    "सत्रह",
    "अठारह",
    "उन्नीस",
    "बीस",
    "इक्कीस",
    "बाईस",
    "तेईस",
    "चौबीस",
    "पच्चीस",
    "छब्बीस",
    "सत्ताईस",
    "अट्ठाईस",
    "उनतीस",
    "तीस",
    "इकतीस",
    "बत्तीस",
    "तैंतीस",
    "चौंतीस",
    "पैंतीस",
    "छत्तीस",
    "सैंतीस",
    "अड़तीस",
    "उनतालीस",
    "चालीस",
    "इकतालीस",
    "बयालीस",
    "तैंतालीस",
    "चौवालीस",
    "पैंतालीस",
    "छियालीस",
    "सैंतालीस",
    "अड़तालीस",
    "उनचास",
    "पचास",
    "इक्यावन",
    "बावन",
    "तिरपन",
    "चौवन",
    "पचपन",
    "छप्पन",
    "सत्तावन",
    "अट्ठावन",
    "उनसठ",
    "साठ",
    "इकसठ",
    "बासठ",
    "तिरसठ",
    "चौंसठ",
    "पैंसठ",
    "छियासठ",
    "सड़सठ",
    "अड़सठ",
    "उनहत्तर",
    "सत्तर",
    "इकहत्तर",
    "बहत्तर",
    "तिहत्तर",
    "चौहत्तर",
    "पचहत्तर",
    "छिहत्तर",
    "सतहत्तर",
    "अठहत्तर",
    "उनासी",
    "अस्सी",
    "इक्यासी",
    "बयासी",
    "तिरासी",
    "चौरासी",
    "पचासी",
    "छियासी",
    "सत्तासी",
    "अट्ठासी",
    "नवासी",
    "नब्बे",
    "इक्यानवे",
    "बानवे",
    "तिरानवे",
    "चौरानवे",
    "पचानवे",
    "छियानवे",
    "सत्तानवे",
    "अट्ठानवे",
    "निन्यानवे",
]  # noqa: E501

# Spelling variants seen in ASR output.
_HINDI_VARIANTS: dict[str, int] = {
    "पांच": 5,
    "छः": 6,
    "छ": 6,
    "छे": 6,
    "छै": 6,
    "पन्द्रह": 15,
    "अठाईस": 28,
    "तेंतीस": 33,
    "उन्तालीस": 39,
    "तितालीस": 43,
    "चवालीस": 44,
    "तिरेपन": 53,
    "अठावन": 58,
    "उन्यासी": 79,
    "बानबे": 92,
    "निन्यानबे": 99,
    "इकत्तीस": 31,
    "बाइस": 22,
    "तेइस": 23,
    "चौबिस": 24,
    "पचीस": 25,
    "पच्चिस": 25,
    "पैतीस": 35,
    "पैंतालिस": 45,
    "चौवन": 54,
}

_HINDI_ROMAN: dict[str, int] = {
    "shunya": 0,
    "zero": 0,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "paach": 5,
    "chhe": 6,
    "chhah": 6,
    "chheh": 6,
    "cheh": 6,
    "saat": 7,
    "sat": 7,
    "aath": 8,
    "ath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "terah": 13,
    "chaudah": 14,
    "pandrah": 15,
    "solah": 16,
    "satrah": 17,
    "atharah": 18,
    "unnis": 19,
    "unees": 19,
    "bees": 20,
    "bis": 20,
    "ikkis": 21,
    "pachchis": 25,
    "pachis": 25,
    "pachees": 25,
    "tees": 30,
    "chaalis": 40,
    "chalis": 40,
    "pachaas": 50,
    "pachas": 50,
    "saath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
}

_TELUGU: dict[str, int] = {
    "సున్న": 0,
    "ఒకటి": 1,
    "ఒక": 1,
    "ఒక్క": 1,
    "రెండు": 2,
    "మూడు": 3,
    "నాలుగు": 4,
    "ఐదు": 5,
    "అయిదు": 5,
    "ఆరు": 6,
    "ఏడు": 7,
    "ఎనిమిది": 8,
    "తొమ్మిది": 9,
    "పది": 10,
    "పదకొండు": 11,
    "పన్నెండు": 12,
    "పదమూడు": 13,
    "పద్నాలుగు": 14,
    "పధ్నాలుగు": 14,
    "పదిహేను": 15,
    "పదహారు": 16,
    "పదిహేడు": 17,
    "పద్దెనిమిది": 18,
    "పంతొమ్మిది": 19,
    "ఇరవై": 20,
    "ముప్పై": 30,
    "నలభై": 40,
    "యాభై": 50,
    "అరవై": 60,
    "డెబ్బై": 70,
    "ఎనభై": 80,
    "తొంభై": 90,
}

_KANNADA: dict[str, int] = {
    "ಸೊನ್ನೆ": 0,
    "ಒಂದು": 1,
    "ಎರಡು": 2,
    "ಮೂರು": 3,
    "ನಾಲ್ಕು": 4,
    "ಐದು": 5,
    "ಆರು": 6,
    "ಏಳು": 7,
    "ಎಂಟು": 8,
    "ಒಂಬತ್ತು": 9,
    "ಹತ್ತು": 10,
    "ಹನ್ನೊಂದು": 11,
    "ಹನ್ನೆರಡು": 12,
    "ಹದಿಮೂರು": 13,
    "ಹದಿನಾಲ್ಕು": 14,
    "ಹದಿನೈದು": 15,
    "ಹದಿನಾರು": 16,
    "ಹದಿನೇಳು": 17,
    "ಹದಿನೆಂಟು": 18,
    "ಹತ್ತೊಂಬತ್ತು": 19,
    "ಇಪ್ಪತ್ತು": 20,
    "ಮೂವತ್ತು": 30,
    "ನಲವತ್ತು": 40,
    "ಐವತ್ತು": 50,
    "ಅರವತ್ತು": 60,
    "ಎಪ್ಪತ್ತು": 70,
    "ಎಂಬತ್ತು": 80,
    "ತೊಂಬತ್ತು": 90,
}

_ENGLISH: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_HUNDRED = {
    "सौ",
    "सो",
    "sau",
    "so",
    "hundred",
    "hundreds",
    "వంద",
    "వందల",
    "వందలు",
    "ನೂರು",
    "ನೂರ",
}
# Latin "so" is Hinglish for sau (100) only after a number ("do so" = 200). On its own it is the
# English word, which starts many English transcripts ("So 2 vials at 420, right?").
_AMBIGUOUS_LEADING_HUNDRED = frozenset({"so"})
_THOUSAND = {
    "हज़ार",
    "हजार",
    "hazaar",
    "hazar",
    "thousand",
    "వెయ్యి",
    "వేల",
    "వేలు",
    "ಸಾವಿರ",
}
_LAKH = {"लाख", "lakh", "lakhs", "లక్ష", "లక్షల", "ಲಕ್ಷ"}

_FRACTION_FIXED = {
    "सवा": 1.25,
    "sawa": 1.25,
    "sava": 1.25,
    "डेढ़": 1.5,
    "डेढ": 1.5,
    "dedh": 1.5,
    "derh": 1.5,
    "ढाई": 2.5,
    "dhai": 2.5,
    "adhai": 2.5,
}
_FRACTION_PLUS_HALF = {"साढ़े", "साढे", "saadhe", "sadhe", "saade"}
_FRACTION_MINUS_QUARTER = {"पौने", "paune", "pone"}

# "ek" directly after these words means "each" ("chaar sau bees ka ek"), not the number one.
_EACH_PREFIX = {"का", "की", "के", "ka", "ki", "ke", "కి", "ఒక్కొక్కటి", "ಒಂದಕ್ಕೆ"}

_JOINERS = {"and", "aur", "और"}
_ONE_WORDS = {"ek", "एक", "ఒక", "ఒకటి", "ಒಂದು"}

_DIGIT_TRANSLATION = str.maketrans(
    "०१२३४५६७८९౦౧౨౩౪౫౬౭౮౯೦೧೨೩೪೫೬೭೮೯",
    "012345678901234567890123456789",
)

# Word characters: Latin letters, Devanagari, Telugu and Kannada blocks, ZWJ/ZWNJ. Combining
# marks are inside the Indic blocks, which `\w` would otherwise split on.
_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|[A-Za-zऀ-ॣ०-ॿఀ-౿ಀ-೿‌‍]+")
TOKEN_RE = _TOKEN_RE  # public alias for other core modules (intake parser)
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d),(?=\d{2,3}(?!\d))")
_PHONE_DIGITS = 7


def _build_atoms() -> dict[str, int]:
    atoms: dict[str, int] = {}
    for value, word in enumerate(_HINDI_0_100):
        atoms[word] = value
    atoms.update(_HINDI_VARIANTS)
    atoms.update(_HINDI_ROMAN)
    atoms.update(_TELUGU)
    atoms.update(_KANNADA)
    atoms.update(_ENGLISH)
    return atoms


_ATOMS = _build_atoms()


def normalize_text(text: str) -> str:
    """NFC-normalise, lowercase Latin, map Indic digits to ASCII, drop thousands commas."""
    cleaned = unicodedata.normalize("NFC", text).lower().translate(_DIGIT_TRANSLATION)
    return _THOUSANDS_COMMA_RE.sub("", cleaned)


def tokenize(text: str) -> list[str]:
    """Split normalised text into digit and word tokens."""
    return _TOKEN_RE.findall(normalize_text(text))


def words(text: str) -> list[str]:
    """Word tokens only (no digit tokens), normalised."""
    return [t for t in tokenize(text) if not t[0].isdigit()]


def _is_digits(token: str) -> bool:
    return token[0].isdigit()


def _multiplier(token: str) -> int | None:
    if token in _HUNDRED:
        return 100
    if token in _THOUSAND:
        return 1000
    if token in _LAKH:
        return 100_000
    return None


def _atom_value(token: str) -> int | None:
    if _is_digits(token):
        if "." in token or len(token) >= _PHONE_DIGITS:
            return None
        return int(token)
    return _ATOMS.get(token)


def _parse_fraction(tokens: list[str], start: int) -> tuple[int, int] | None:
    """Parse sawa/dedh/dhai/saadhe/paune expressions. Returns (value, next_index)."""
    token = tokens[start]
    if token in _FRACTION_FIXED:
        mult_idx = start + 1
        if mult_idx < len(tokens):
            mult = _multiplier(tokens[mult_idx])
            if mult is not None:
                return int(_FRACTION_FIXED[token] * mult), mult_idx + 1
        return None
    if token in _FRACTION_PLUS_HALF or token in _FRACTION_MINUS_QUARTER:
        if start + 2 >= len(tokens):
            return None
        base = _atom_value(tokens[start + 1])
        mult = _multiplier(tokens[start + 2])
        if base is None or mult is None:
            return None
        delta = 0.5 if token in _FRACTION_PLUS_HALF else -0.25
        return int((base + delta) * mult), start + 3
    return None


def _parse_run(tokens: list[str], start: int) -> tuple[int, int] | None:
    """Parse one contiguous run of number tokens starting at `start`."""
    fraction = _parse_fraction(tokens, start)
    if fraction is not None:
        return fraction

    total = 0
    current = 0
    last_atom: int | None = None
    consumed = 0
    index = start
    while index < len(tokens):
        token = tokens[index]
        mult = _multiplier(token)
        if consumed == 0 and token in _AMBIGUOUS_LEADING_HUNDRED:
            break  # English "so" ("So 2 vials ...") is not "sau"; "do so" (200) still counts
        if mult is not None and (consumed > 0 or mult == 100):
            if mult == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * mult
                current = 0
            last_atom = None
            consumed += 1
            index += 1
            continue
        atom = _atom_value(token)
        if atom is None:
            if token in _JOINERS and consumed > 0 and index + 1 < len(tokens):
                lookahead = _atom_value(tokens[index + 1])
                if lookahead is not None:
                    index += 1
                    continue
            break
        # Price shorthand: "four thirty" is 430, "one twenty" is 120.
        if (
            last_atom is not None
            and 1 <= last_atom <= 9
            and current == last_atom
            and atom >= 10
            and atom % 10 == 0
            and atom < 100
        ):
            current = last_atom * 100 + atom
            last_atom = None
        elif last_atom is not None and last_atom >= 10 and atom >= 10:
            break
        else:
            current += atom
            last_atom = atom
        consumed += 1
        index += 1
    if consumed == 0:
        return None
    return total + current, index


def parse_numbers(text: str, lang: str | None = None) -> list[int]:
    """Return the integers spoken or written in `text`, in order.

    `lang` is accepted for API symmetry with the golden cases; all supported languages are
    recognised in every call because shop replies are often code-mixed.
    """
    del lang
    tokens = tokenize(text)
    results: list[int] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _is_digits(token) and ("." in token or len(token) >= _PHONE_DIGITS):
            index += 1
            continue
        if token in _ONE_WORDS and index > 0 and tokens[index - 1] in _EACH_PREFIX:
            index += 1
            continue
        parsed = _parse_run(tokens, index)
        if parsed is None:
            index += 1
            continue
        value, next_index = parsed
        results.append(value)
        index = max(next_index, index + 1)
    return results


def number_words(value: int, lang: str) -> str:
    """Spoken form of small quantities (1 to 10) for read-backs; digits above that."""
    table = _SMALL_WORDS.get(lang, _SMALL_WORDS["en-IN"])
    return table.get(value, str(value))


_SMALL_WORDS: dict[str, dict[int, str]] = {
    "hi-IN": {
        1: "एक",
        2: "दो",
        3: "तीन",
        4: "चार",
        5: "पाँच",
        6: "छह",
        7: "सात",
        8: "आठ",
        9: "नौ",
        10: "दस",
    },
    "hi-Latn": {
        1: "ek",
        2: "do",
        3: "teen",
        4: "chaar",
        5: "paanch",
        6: "chhah",
        7: "saat",
        8: "aath",
        9: "nau",
        10: "das",
    },
    "te-IN": {
        1: "ఒక",
        2: "రెండు",
        3: "మూడు",
        4: "నాలుగు",
        5: "ఐదు",
        6: "ఆరు",
        7: "ఏడు",
        8: "ఎనిమిది",
        9: "తొమ్మిది",
        10: "పది",
    },
    "kn-IN": {
        1: "ಒಂದು",
        2: "ಎರಡು",
        3: "ಮೂರು",
        4: "ನಾಲ್ಕು",
        5: "ಐದು",
        6: "ಆರು",
        7: "ಏಳು",
        8: "ಎಂಟು",
        9: "ಒಂಬತ್ತು",
        10: "ಹತ್ತು",
    },
    "en-IN": {
        1: "one",
        2: "two",
        3: "three",
        4: "four",
        5: "five",
        6: "six",
        7: "seven",
        8: "eight",
        9: "nine",
        10: "ten",
    },
}
