"""Telephony provider interface (ADR-003, ADR-018)."""

from __future__ import annotations

from typing import Protocol


class TelephonyProvider(Protocol):
    """Minimal outbound telephony contract."""

    async def place_call(self, call_id: str, to_e164: str) -> str: ...

    async def cancel_call(self, sid: str) -> None: ...

    async def complete_call(self, sid: str) -> None: ...

    def validate_webhook(self, url: str, params: dict[str, str], signature: str) -> bool: ...
