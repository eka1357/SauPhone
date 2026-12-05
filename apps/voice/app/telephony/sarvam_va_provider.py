"""Sarvam Voice Agents provider: instant outbound calls by the hosted "Sau Phone shop caller" agent.

ADR-021. INV-1: this is the ONLY file in the repository that calls the Sarvam outbounds endpoint.
Workers reach it only after the dial guard has allowed the number.

The hosted agent speaks the AI disclosure and consent opening itself (docs/SARVAM_AGENT.md), so no
`initial_bot_message` is sent. Sarvam has no API to end a running call: early stop only prevents
new calls (see SarvamCallWorker).

Sarvam does not sign its webhooks, so every call carries `sig = HMAC-SHA256(APP_SECRET,
hunt_id + ":" + call_id)` in `webhook_config.metadata`, checked in constant time on arrival.
Logs carry the status code and the last 4 digits of a number only, never the API key.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
from loguru import logger

from app.services.logging import mask_phone
from app.settings import Settings

SARVAM_VA_BASE = "https://apps.sarvam.ai/api/outbounds/v1"
WEBHOOK_PATH = "/sarvam/webhook"
LANGUAGE_NAMES: Mapping[str, str] = {
    "hi-IN": "Hindi",
    "te-IN": "Telugu",
    "kn-IN": "Kannada",
    "en-IN": "English",
}
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_MAX_ATTEMPTS = 3
_BACKOFF_S = 0.5
_ERROR_DETAIL_MAX = 500
_LONG_DIGITS = re.compile(r"[+]?[0-9]{7,}")


def sign_webhook(app_secret: str, hunt_id: str, call_id: str) -> str:
    """Hex HMAC-SHA256(APP_SECRET, f"{hunt_id}:{call_id}")."""
    return hmac.new(
        app_secret.encode("utf-8"), f"{hunt_id}:{call_id}".encode(), hashlib.sha256
    ).hexdigest()


def verify_webhook_sig(app_secret: str, hunt_id: str, call_id: str, sig: str) -> bool:
    """Constant-time check; fails closed on any missing value."""
    if not app_secret or not hunt_id or not call_id or not sig:
        return False
    return hmac.compare_digest(sign_webhook(app_secret, hunt_id, call_id), sig)


def _mask_digits(text: str) -> str:
    return _LONG_DIGITS.sub(lambda m: mask_phone(m.group(0)), text)


class SarvamVAError(RuntimeError):
    """The outbound request failed. The message holds the status and Sarvam's reply, masked."""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = _mask_digits(detail)[:_ERROR_DETAIL_MAX]
        super().__init__(f"Sarvam outbound failed with HTTP {status_code}: {self.detail}")


@dataclass(frozen=True)
class OutboundCall:
    """Everything one outbound call needs. `agent_variables` values are strings."""

    hunt_id: str
    call_id: str
    to_e164: str
    language: str
    agent_variables: Mapping[str, str] = field(default_factory=dict)


def agent_variables(
    request: Mapping[str, Any], *, shop_name: str, allow_holds: bool
) -> dict[str, str]:
    """The agent's input variables (docs/SARVAM_AGENT.md). Only the first name, never a number."""
    medicine = request.get("medicine") or {}
    display = str(medicine.get("display") or medicine.get("query") or "").strip()
    quantity = request.get("quantity") or 1
    return {
        "medicine": display,
        "strength": str(medicine.get("strength") or "").strip(),
        "quantity": str(int(quantity)),
        "unit": str(request.get("unit") or "").strip(),
        "area": str(request.get("area") or "").strip(),
        "customer_first_name": str(request.get("requester_first_name") or "").strip(),
        "allow_holds": "true" if allow_holds else "false",
        "shop_name": shop_name,
    }


class SarvamVAProvider:
    """Places instant outbound calls through Sarvam Voice Agents."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        backoff_s: float = _BACKOFF_S,
    ) -> None:
        self._settings = settings
        self._client = client
        self._backoff_s = backoff_s

    @property
    def outbound_url(self) -> str:
        s = self._settings
        return (
            f"{SARVAM_VA_BASE}/orgs/{s.sarvam_va_org_id.strip()}"
            f"/workspaces/{s.sarvam_va_workspace_id.strip()}/outbounds"
        )

    def build_body(self, call: OutboundCall) -> dict[str, Any]:
        s = self._settings
        version = s.sarvam_va_app_version.strip()
        webhook_url = s.public_base_url.strip().rstrip("/") + WEBHOOK_PATH
        return {
            "app_config": {
                "app_id": s.sarvam_va_app_id.strip(),
                "app_version": int(version) if version.isdigit() else version,
                "app_type": "agent",
                "connection_config": {
                    "connection_id": s.sarvam_va_connection_id.strip(),
                    "agent_phone_number": s.sarvam_va_agent_number.strip(),
                },
                "agent_variables": dict(call.agent_variables),
                "app_overrides": {
                    "initial_language_name": LANGUAGE_NAMES.get(call.language, "Hindi"),
                },
            },
            "user_config": {"user_phone_number": call.to_e164},
            "webhook_config": {
                "url": webhook_url,
                "metadata": {
                    "hunt_id": call.hunt_id,
                    "call_id": call.call_id,
                    "sig": sign_webhook(s.app_secret, call.hunt_id, call.call_id),
                },
            },
        }

    async def place_call(self, call: OutboundCall) -> str:
        """POST the outbound call and return Sarvam's attempt_id. Retries only on 5xx."""
        body = self.build_body(call)
        headers = {
            "Content-Type": "application/json",
            "X-API-Key": self._settings.sarvam_va_api_key.strip(),
        }
        client = self._client or httpx.AsyncClient(timeout=_TIMEOUT)
        try:
            for attempt in range(1, _MAX_ATTEMPTS + 1):
                response = await client.post(self.outbound_url, json=body, headers=headers)
                if response.status_code >= 500 and attempt < _MAX_ATTEMPTS:
                    logger.warning(
                        "Sarvam outbound HTTP {} (call_id={}, attempt {}), retrying",
                        response.status_code,
                        call.call_id,
                        attempt,
                    )
                    await asyncio.sleep(self._backoff_s * attempt)
                    continue
                if response.status_code >= 400:
                    raise SarvamVAError(response.status_code, response.text)
                attempt_id = _attempt_id(response)
                logger.info(
                    "Sarvam outbound placed (call_id={}, to={}, attempt_id={})",
                    call.call_id,
                    mask_phone(call.to_e164),
                    attempt_id,
                )
                return attempt_id
            raise SarvamVAError(503, "no attempt left")  # pragma: no cover
        finally:
            if self._client is None:
                await client.aclose()


def _attempt_id(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError as exc:
        raise SarvamVAError(response.status_code, "reply was not JSON") from exc
    attempt_id = data.get("attempt_id") if isinstance(data, dict) else None
    if not isinstance(attempt_id, str) or not attempt_id:
        raise SarvamVAError(response.status_code, "reply had no attempt_id")
    return attempt_id
