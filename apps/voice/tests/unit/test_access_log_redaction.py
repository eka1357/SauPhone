"""The event-stream token must not reach the access log (INV-5)."""

from __future__ import annotations

import logging

from app.services.logging import AccessLogRedactor, configure_logging


def _access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:5000", "GET", path, "1.1", 200),
        exc_info=None,
    )


def test_stream_token_is_redacted_in_access_log_lines() -> None:
    record = _access_record("/api/hunts/01HUNT/events?token=abcDEF123_secret&after=4")
    assert AccessLogRedactor().filter(record) is True
    line = record.getMessage()
    assert "abcDEF123_secret" not in line
    assert "token=[REDACTED]" in line
    assert "/api/hunts/01HUNT/events" in line and "after=4" in line and " 200" in line


def test_configure_logging_installs_the_filter_once() -> None:
    configure_logging()
    configure_logging()
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(item, AccessLogRedactor) for item in access.filters) == 1
