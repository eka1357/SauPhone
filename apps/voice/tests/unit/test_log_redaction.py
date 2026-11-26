"""Unit tests for phone-number masking and secret log redaction (INV-5)."""

from __future__ import annotations

from app.services.logging import mask_phone, redact_text


def test_mask_phone_hides_middle_digits() -> None:
    assert mask_phone("+919876543210") == "+91******3210"
    assert mask_phone("+14155551234") == "+1******1234"
    assert mask_phone("short") == "***"


def test_redact_text_masks_numbers_and_secrets() -> None:
    raw = "Dialing +919876543210 with sig=abcdef123456 and auth_token=mysecret999"
    redacted = redact_text(raw)
    assert "+919876543210" not in redacted
    assert "3210" in redacted
    assert "abcdef123456" not in redacted
    assert "mysecret999" not in redacted
    assert "[REDACTED]" in redacted
