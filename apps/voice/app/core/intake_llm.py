"""Optional Sarvam LLM assist for intake, used only when the keyless rules found no medicine.

The model is asked for {medicine, strength, quantity, unit, name, area} as JSON
(`playbooks/medicine_hunt/intake_assist_prompt.md`). Nothing it says is trusted: `validate_assist`
keeps a value only if it is made of words the user actually said, so the model can never invent a
medicine, a name or a place. The parser then maps the medicine to the catalogue and applies the
restricted list as for any other input. Any failure (no key, timeout, bad JSON) means no assist.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping
from typing import Any, Final

import httpx
from loguru import logger

from app.core.numbers import parse_numbers

SARVAM_CHAT_URL: Final = "https://api.sarvam.ai/v2/chat/completions"
TIMEOUT_S: Final = 4.0
MAX_WORDS: Final = 4
MAX_QUANTITY: Final = 50
ALLOWED_UNITS: Final = frozenset(
    {"strip", "tablet", "bottle", "vial", "inhaler", "tube", "sachet", "pen", "dose", "box"}
)
_WORD: Final = re.compile(r"[^\W_]+", re.UNICODE)
_STRENGTH: Final = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(mg|mcg|ml|iu|gm|g|%)\s*$", re.IGNORECASE)
_FENCE: Final = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def _said(value: str, text: str) -> bool:
    """Every word of `value` appears, in order and next to each other, in what the user said."""
    wanted = _words(value)
    said = _words(text)
    if not wanted or len(wanted) > MAX_WORDS:
        return False
    return any(said[i : i + len(wanted)] == wanted for i in range(len(said) - len(wanted) + 1))


def _text(raw: Mapping[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value or None


def validate_assist(raw: Any, text: str) -> dict[str, Any]:
    """Keep only fields the user's own words support. Unknown keys and invented values drop."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, Any] = {}
    for key in ("medicine", "name", "area"):
        value = _text(raw, key)
        if value is not None and _said(value, text):
            out[key] = value
    strength = _text(raw, "strength")
    if strength is not None:
        match = _STRENGTH.match(strength)
        if match and match.group(1) in re.findall(r"\d+(?:\.\d+)?", text):
            out["strength"] = f"{match.group(1)} {match.group(2).lower()}"
    quantity = raw.get("quantity")
    if (
        isinstance(quantity, int)
        and not isinstance(quantity, bool)
        and 1 <= quantity <= MAX_QUANTITY
        and quantity in parse_numbers(text)
    ):
        out["quantity"] = quantity
    unit = _text(raw, "unit")
    if unit is not None and unit.lower() in ALLOWED_UNITS:
        out["unit"] = unit.lower()
    return out


def parse_reply(content: str) -> Any:
    """The JSON object in the model's reply, or None."""
    cleaned = _FENCE.sub("", content.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(cleaned[start : end + 1])
    except ValueError:
        return None


async def assist_extract(
    text: str,
    *,
    api_key: str,
    model: str,
    prompt: str,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Ask the Sarvam LLM, then validate. Returns {} on any failure; never raises."""
    if not api_key.strip() or not prompt.strip() or not text.strip():
        return {}
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
        "temperature": 0,
        "max_tokens": 200,
    }
    headers = {"api-subscription-key": api_key, "Authorization": f"Bearer {api_key}"}
    owns = client is None
    http = client or httpx.AsyncClient(timeout=TIMEOUT_S)
    try:
        response = await http.post(
            SARVAM_CHAT_URL, json=payload, headers=headers, timeout=TIMEOUT_S
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    except Exception as exc:  # the assist is optional: rules alone still work
        logger.warning("intake assist unavailable ({})", type(exc).__name__)
        return {}
    finally:
        if owns:
            await http.aclose()
    return validate_assist(parse_reply(str(content or "")), text)
