"""India-specific facts for nearby-live: states, call languages, STD codes and phone numbers.

Pure functions only (no I/O). Used by the shop finder to turn a map listing into something safe to
dial: a normalised +91 number, whether it is a mobile, a landline (with its STD code) or toll-free,
and which language a shop in that state should be greeted in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal

PhoneKind = Literal["mobile", "landline", "toll_free"]

# Default call language by state (nearby-live). English is always available as a switch; Hindi is
# the default everywhere else.
_STATE_LANGUAGE: Final[dict[str, str]] = {
    "andhra pradesh": "te-IN",
    "telangana": "te-IN",
    "karnataka": "kn-IN",
}

INDIAN_STATES: Final[tuple[str, ...]] = (
    "Andaman and Nicobar Islands",
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chandigarh",
    "Chhattisgarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Ladakh",
    "Lakshadweep",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
)

# A small table of local STD codes. A city that is not here means "accept any landline".
_CITY_STD: Final[dict[str, str]] = {
    "tirupati": "0877",
    "tirupathi": "0877",
    "hyderabad": "040",
    "secunderabad": "040",
    "bengaluru": "080",
    "bangalore": "080",
    "chennai": "044",
    "mumbai": "022",
    "navi mumbai": "022",
    "delhi": "011",
    "new delhi": "011",
    "kolkata": "033",
    "pune": "020",
    "ahmedabad": "079",
    "vijayawada": "0866",
    "visakhapatnam": "0891",
    "vizag": "0891",
    "guntur": "0863",
    "nellore": "0861",
    "kakinada": "0884",
    "rajahmundry": "0883",
    "rajamahendravaram": "0883",
    "warangal": "0870",
    "mysuru": "0821",
    "mysore": "0821",
    "mangaluru": "0824",
    "mangalore": "0824",
    "hubballi": "0836",
    "hubli": "0836",
    "jaipur": "0141",
    "lucknow": "0522",
    "chandigarh": "0172",
    "nagpur": "0712",
    "indore": "0731",
    "bhopal": "0755",
    "patna": "0612",
    "kochi": "0484",
    "thiruvananthapuram": "0471",
    "coimbatore": "0422",
    "madurai": "0452",
    "noida": "0120",
    "gurugram": "0124",
    "gurgaon": "0124",
}
KNOWN_STD_CODES: Final[frozenset[str]] = frozenset(_CITY_STD.values())

_TOLL_FREE_PREFIXES: Final = ("1800", "1860")
_DIGITS_RE: Final = re.compile(r"\d+")
_PIN_RE: Final = re.compile(r"\b\d{6}\b")
_SPLIT_RE: Final = re.compile(r"[;,/]|\s+or\s+")


@dataclass(frozen=True, slots=True)
class PhoneInfo:
    """A normalised Indian phone number."""

    e164: str
    kind: PhoneKind
    std_code: str | None = None


def default_language_for_state(state: str | None) -> str:
    """Telugu for Andhra Pradesh and Telangana, Kannada for Karnataka, Hindi elsewhere."""
    if not state:
        return "hi-IN"
    return _STATE_LANGUAGE.get(state.strip().lower(), "hi-IN")


def std_code_for_city(city: str | None) -> str | None:
    """Local STD code for a known city, or None (meaning: accept any landline)."""
    if not city:
        return None
    return _CITY_STD.get(" ".join(city.strip().lower().split()))


def match_state(text: str) -> str | None:
    """The Indian state named at the start of `text` (for example "Andhra Pradesh 517501")."""
    cleaned = " ".join(_PIN_RE.sub("", text).strip().lower().split())
    for state in sorted(INDIAN_STATES, key=len, reverse=True):
        if cleaned == state.lower() or cleaned.startswith(state.lower() + " "):
            return state
    if cleaned in ("nct of delhi", "national capital territory of delhi"):
        return "Delhi"
    return None


def parse_city_state(formatted_address: str) -> tuple[str | None, str | None]:
    """(city, state) from an Indian address: "..., Tirupati, Andhra Pradesh 517501, India"."""
    parts = [part.strip() for part in formatted_address.split(",") if part.strip()]
    if parts and parts[-1].lower() == "india":
        parts = parts[:-1]
    for index in range(len(parts) - 1, -1, -1):
        state = match_state(parts[index])
        if state is not None:
            city = _PIN_RE.sub("", parts[index - 1]).strip() if index > 0 else ""
            return city or None, state
    return None, None


def _strip_country_and_trunk(raw: str) -> tuple[list[str], bool] | None:
    """Digit groups of the national number, and whether a trunk 0 was written. None if foreign."""
    text = raw.strip()
    groups = _DIGITS_RE.findall(text)
    if not groups:
        return None
    if text.startswith("+"):
        if not groups[0].startswith("91"):
            return None
        groups[0] = groups[0][2:]
    elif groups[0].startswith("0091"):
        groups[0] = groups[0][4:]
    elif groups[0] == "91" and len(groups) > 1:
        groups[0] = ""
    elif groups[0].startswith("91") and len("".join(groups)) == 12:
        groups[0] = groups[0][2:]
    groups = [group for group in groups if group]
    trunk = False
    if groups and groups[0].startswith("0"):
        trunk = True
        groups[0] = groups[0][1:]
        groups = [group for group in groups if group]
    return groups, trunk


def _longest_known_std(national: str) -> str | None:
    for length in (4, 3, 2):
        candidate = "0" + national[:length]
        if candidate in KNOWN_STD_CODES:
            return candidate
    return None


def parse_indian_phone(raw: str, *, local_std: str | None = None) -> PhoneInfo | None:
    """Normalise one written phone number to E.164 +91, or None if it is not a valid Indian number.

    Mobile or landline is decided from the written grouping when there is one ("+91 98480 12345"
    is a mobile, "+91 877 222 3344" a Tirupati landline), because some STD codes (079, 080, 08xx)
    start with the same digits as mobiles.
    """
    stripped = _strip_country_and_trunk(raw)
    if stripped is None:
        return None
    groups, trunk = stripped
    if not groups:
        return None
    national = "".join(groups)
    if national.startswith(_TOLL_FREE_PREFIXES):
        return PhoneInfo(e164=f"+91{national}", kind="toll_free")
    if len(national) != 10 or national[0] == "0":
        return None
    e164 = f"+91{national}"
    first = groups[0]
    grouped_as_landline = len(groups) >= 2 and 2 <= len(first) <= 4
    if national[0] in "6789":
        std = "0" + first if grouped_as_landline else None
        if std is not None and std in KNOWN_STD_CODES:
            return PhoneInfo(e164=e164, kind="landline", std_code=std)
        if (
            std is None
            and len(groups) == 1
            and trunk
            and local_std is not None
            and local_std[1] in "6789"
            and national.startswith(local_std[1:])
        ):
            return PhoneInfo(e164=e164, kind="landline", std_code=local_std)
        return PhoneInfo(e164=e164, kind="mobile")
    std_code = "0" + first if grouped_as_landline else _longest_known_std(national)
    return PhoneInfo(e164=e164, kind="landline", std_code=std_code)


def parse_phone_field(raw: str, *, local_std: str | None = None) -> list[PhoneInfo]:
    """Every valid number in a free-text phone field ("0877 222 3344; 98480 12345")."""
    out: list[PhoneInfo] = []
    for piece in _SPLIT_RE.split(raw):
        info = parse_indian_phone(piece, local_std=local_std) if piece.strip() else None
        if info is not None and all(item.e164 != info.e164 for item in out):
            out.append(info)
    return out


def mask_phone(e164: str) -> str:
    """Log-safe form: last 4 digits only (INV-5)."""
    digits = "".join(ch for ch in e164 if ch.isdigit())
    return f"***{digits[-4:]}" if len(digits) >= 4 else "***"
