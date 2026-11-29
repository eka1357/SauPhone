"""Structured loguru setup with phone-number and secret masking (INV-5)."""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

from loguru import logger

_PHONE_RE = re.compile(r"\+(\d{1,3})(\d{4,10})(\d{4})\b")
_SECRET_KV_RE = re.compile(
    r"(?i)(?:\b(token|authorization|sig|api[_-]?key|auth[_-]?token|secret|x-live-code)\s*([=:])|([?&]code)(=))\s*([^\s,&\"']+)"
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

    def _redact_secret(match: re.Match[str]) -> str:
        key = match.group(1) or match.group(3) or ""
        sep = match.group(2) or match.group(4) or "="
        return f"{key}{sep}[REDACTED]"

    redacted = _PHONE_RE.sub(_mask_match, text)
    redacted = _SECRET_KV_RE.sub(_redact_secret, redacted)
    return redacted


def _patch_record(record: Any) -> None:
    record["message"] = redact_text(str(record["message"]))


def _privacy_log_filter(record: Any) -> bool:
    """Suppress Pipecat DEBUG/TRACE logs that can include transcripts or frame text (INV-5).

    MetricsLogObserver logs only numeric metrics and stays permitted.
    """
    name = str(record.get("name") or "")
    if name.startswith("pipecat."):
        if name == "pipecat.observers.loggers.metrics_log_observer":
            return True
        if record["level"].no < 20:  # below INFO
            return False
    return True


class AccessLogRedactor(logging.Filter):
    """uvicorn's access log prints the full request path, and with it the `?token=` of the event
    stream. Redact secret values in every string argument before the line is formatted (INV-5)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_text(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        return True


def _redact_uvicorn_access_log() -> None:
    # uvicorn.access prints every request path. uvicorn.error prints the path of each accepted
    # WebSocket, and the Vobiz media stream carries its signature there (&sig=).
    for name in ("uvicorn.access", "uvicorn.error"):
        log = logging.getLogger(name)
        if not any(isinstance(item, AccessLogRedactor) for item in log.filters):
            log.addFilter(AccessLogRedactor())


def configure_logging(level: str = "INFO", log_format: str = "pretty") -> None:
    """Configure loguru with redaction."""
    logger.remove()
    logger.configure(patcher=_patch_record)
    _redact_uvicorn_access_log()
    if log_format == "json":
        logger.add(
            sys.stdout,
            level=level.upper(),
            filter=_privacy_log_filter,
            serialize=True,
            backtrace=False,
            diagnose=False,
        )
    else:
        logger.add(
            sys.stdout,
            level=level.upper(),
            filter=_privacy_log_filter,
            format=(
                "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
                "<level>{level: <8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
                "<level>{message}</level>"
            ),
            backtrace=False,
            diagnose=False,
        )
