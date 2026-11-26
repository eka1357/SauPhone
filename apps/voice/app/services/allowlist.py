"""Allowlist file loader wrapping the pure CSV parser in app.core.dial_guard."""

from __future__ import annotations

from pathlib import Path

from app.core.dial_guard import AllowlistLoadResult, parse_allowlist_csv


def load_allowlist_file(
    path: Path,
    *,
    allow_non_indian_test_numbers: bool = False,
) -> AllowlistLoadResult:
    """Read and validate an allowlist CSV file from disk."""
    if not path.exists():
        return AllowlistLoadResult(shops={}, rejected=())
    text = path.read_text(encoding="utf-8")
    return parse_allowlist_csv(
        text,
        allow_non_indian_test_numbers=allow_non_indian_test_numbers,
    )
