"""Structured loguru setup with phone-number and secret masking (INV-5)."""

from __future__ import annotations

import re
import sys
from typing import Any

from loguru import logger

_PHONE_RE = re.compile(r"\+(\d{1,3})(\d{4,10})(\d{4})\b")
_SECRET_KV_RE = re.compile(
    r"(?i)\b(token|authorization|sig|api[_-]?key|auth[_-]?token|secret)\s*([=:])\s*([^\s,&\"']+)"
)


def mask_phone(phone: str) -> str:
    """Mask an E.164 phone number as +<cc>******<last4>."""
    cleaned = phone.strip()
    if len(cleaned) >= 8 and cleaned.startswith("+"):
        prefix = cleaned[:3] if cleaned.startswith("+91") else cleaned[:2]
        last4 = cleaned[-4:]
        stars = "*" * max(4, len(cleaned) - len(prefix) - 4)
        return f"{prefix}{stars}{last4}"
    return "***"


def redact_text(text: str) -> str:
    """Mask E.164 phone numbers and secret query/header values in log text."""

    def _mask_match(match: re.Match[str]) -> str:
        return f"+{match.group(1)}{'*' * len(match.group(2))}{match.group(3)}"

    redacted = _PHONE_RE.sub(_mask_match, text)
    redacted = _SECRET_KV_RE.sub(r"\1\2[REDACTED]", redacted)
    return redacted


def _patch_record(record: Any) -> None:
    record["message"] = redact_text(str(record["message"]))


def configure_logging(level: str = "INFO", log_format: str = "pretty") -> None:
    """Configure loguru with redaction."""
    logger.remove()
    logger.configure(patcher=_patch_record)
    if log_format == "json":
        logger.add(sys.stdout, level=level.upper(), serialize=True, backtrace=False, diagnose=False)
    else:
        logger.add(
            sys.stdout,
            level=level.upper(),
            format=(
                "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
                "<level>{level: <8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
                "<level>{message}</level>"
            ),
            backtrace=False,
            diagnose=False,
        )
