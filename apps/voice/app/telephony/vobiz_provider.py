"""Vobiz telephony provider, callback signature verification, and Stream XML builder.

INV-1: This is the ONLY file in the repository permitted to invoke the Vobiz Make Call endpoint.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from collections.abc import Mapping
from typing import NoReturn
from urllib.parse import urlencode, urlparse
from xml.sax.saxutils import escape

import httpx
from loguru import logger

from app.services.logging import mask_phone
from app.settings import Settings

VOBIZ_API_BASE = "https://api.vobiz.ai/api/v1"


def sign_call_id(app_secret: str, call_id: str) -> str:
    """Compute hex HMAC-SHA256(APP_SECRET, call_id) for answer and media stream URLs."""
    return hmac.new(
        app_secret.encode("utf-8"),
        call_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_call_sig(app_secret: str, call_id: str, sig: str) -> bool:
    """Verify query-parameter HMAC sig in constant time; fail closed on missing values."""
    if not app_secret or not call_id or not sig:
        return False
    expected = sign_call_id(app_secret, call_id)
    return hmac.compare_digest(expected, sig)


def build_public_base_url(public_base_url: str, path: str) -> str:
    """Build clean base URL without query params from PUBLIC_BASE_URL + path."""
    base = public_base_url.strip().rstrip("/")
    if not base:
        return ""
    clean_path = path.split("?", 1)[0]
    if not clean_path.startswith("/"):
        clean_path = f"/{clean_path}"
    return f"{base}{clean_path}"


def build_wss_media_url(public_base_url: str, call_id: str, sig: str) -> str:
    """Build the Vobiz bidirectional media WebSocket URL strictly from PUBLIC_BASE_URL."""
    base = public_base_url.strip().rstrip("/")
    if not base:
        raise ValueError("PUBLIC_BASE_URL is required to build the Vobiz media URL")
    parsed = urlparse(base)
    if parsed.scheme == "https":
        ws_scheme = "wss"
    elif parsed.scheme == "http":
        ws_scheme = "ws"
    else:
        raise ValueError(f"Unsupported PUBLIC_BASE_URL scheme: {parsed.scheme!r}")
    if not parsed.netloc:
        raise ValueError("PUBLIC_BASE_URL must include a hostname")
    base_path = parsed.path.rstrip("/")
    query = urlencode({"call_id": call_id, "sig": sig})
    return f"{ws_scheme}://{parsed.netloc}{base_path}/vobiz/media?{query}"


def build_answer_xml(public_base_url: str, call_id: str, sig: str) -> str:
    """Build Vobiz bidirectional Stream XML (8 kHz mu-law, inbound, no Record).

    keepCallAlive holds the call open while the stream runs. Without it Vobiz starts the stream,
    reaches the end of the XML and hangs up about a second after the shop answers.
    """
    wss_url = build_wss_media_url(public_base_url, call_id, sig)
    escaped_url = escape(wss_url)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        '  <Stream bidirectional="true" keepCallAlive="true" audioTrack="inbound" '
        f'contentType="audio/x-mulaw;rate=8000">{escaped_url}</Stream>\n'
        "</Response>\n"
    )


def compute_vobiz_signature_v3(auth_token: str, base_url: str, nonce: str) -> str:
    """Compute Vobiz V3 callback signature: base64(HMAC-SHA256(token, f'{base_url}.{nonce}'))."""
    digest = hmac.new(
        auth_token.encode("utf-8"),
        f"{base_url}.{nonce}".encode(),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def compute_vobiz_signature_v2(auth_token: str, base_url: str, nonce: str) -> str:
    """Compute Vobiz V2 callback signature: base64(HMAC-SHA256(token, f'{base_url}{nonce}'))."""
    digest = hmac.new(
        auth_token.encode("utf-8"),
        f"{base_url}{nonce}".encode(),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def verify_vobiz_callback_headers(
    auth_token: str,
    base_url: str,
    headers: Mapping[str, str],
) -> tuple[bool, str]:
    """Verify X-Vobiz-Signature-V3, falling back to V2 when V3 headers are absent.

    Returns (is_valid, version_or_reason). Fails closed on missing config, missing headers,
    missing nonce, or invalid signature. Logs only version, present signature header names,
    and base URL (never token or signature values).
    """
    lowered = {k.lower(): v for k, v in headers.items()}
    sig_header_names = sorted(k for k in lowered if k.startswith("x-vobiz-signature"))

    if not auth_token.strip() or not base_url.strip():
        logger.warning(
            "Vobiz callback signature failed (version=config_missing, "
            "present_headers={}, base_url={})",
            sig_header_names,
            base_url,
        )
        return False, "config_missing"

    v3_sig = lowered.get("x-vobiz-signature-v3", "").strip()
    v3_nonce = lowered.get("x-vobiz-signature-v3-nonce", "").strip()
    if v3_sig or v3_nonce:
        if not v3_sig or not v3_nonce:
            logger.warning(
                "Vobiz callback signature failed (version=v3, present_headers={}, base_url={})",
                sig_header_names,
                base_url,
            )
            return False, "v3"
        expected_v3 = compute_vobiz_signature_v3(auth_token, base_url, v3_nonce)
        if hmac.compare_digest(expected_v3, v3_sig):
            return True, "v3"
        logger.warning(
            "Vobiz callback signature failed (version=v3, present_headers={}, base_url={})",
            sig_header_names,
            base_url,
        )
        return False, "v3"

    v2_sig = lowered.get("x-vobiz-signature-v2", "").strip()
    v2_nonce = lowered.get("x-vobiz-signature-v2-nonce", "").strip()
    if v2_sig or v2_nonce:
        if not v2_sig or not v2_nonce:
            logger.warning(
                "Vobiz callback signature failed (version=v2, present_headers={}, base_url={})",
                sig_header_names,
                base_url,
            )
            return False, "v2"
        expected_v2 = compute_vobiz_signature_v2(auth_token, base_url, v2_nonce)
        if hmac.compare_digest(expected_v2, v2_sig):
            return True, "v2"
        logger.warning(
            "Vobiz callback signature failed (version=v2, present_headers={}, base_url={})",
            sig_header_names,
            base_url,
        )
        return False, "v2"

    logger.warning(
        "Vobiz callback signature failed (version=missing, present_headers={}, base_url={})",
        sig_header_names,
        base_url,
    )
    return False, "missing"


class VobizProvider:
    """Async Vobiz Voice REST client implementing TelephonyProvider."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        from_strip_plus: bool = True,
    ) -> None:
        self._settings = settings
        self._http_client = http_client
        self._from_strip_plus = from_strip_plus

    def _auth_headers(self) -> dict[str, str]:
        return {
            "X-Auth-ID": self._settings.vobiz_auth_id,
            "X-Auth-Token": self._settings.vobiz_auth_token,
            "Content-Type": "application/json",
        }

    def _format_from_number(self) -> str:
        raw = self._settings.vobiz_from_number.strip()
        return raw.lstrip("+") if self._from_strip_plus else raw

    def _raise_vobiz_error(self, operation: str, resp: httpx.Response) -> NoReturn:
        body_snippet = resp.text[:500]
        message = f"Vobiz {operation} failed (status={resp.status_code}): {body_snippet}"
        logger.error("{}", message)
        raise httpx.HTTPStatusError(message, request=resp.request, response=resp)

    async def place_call(self, call_id: str, to_e164: str) -> str:
        """Initiate an outbound Vobiz call and return the Vobiz request_uuid.

        Callers MUST verify app.core.dial_guard.can_dial before invoking this method.
        """
        base = self._settings.public_base_url.strip().rstrip("/")
        if not base:
            raise RuntimeError("PUBLIC_BASE_URL is required before placing a Vobiz call")
        if not self._settings.app_secret.strip():
            raise RuntimeError("APP_SECRET is required before placing a Vobiz call")

        sig = sign_call_id(self._settings.app_secret, call_id)
        url = f"{VOBIZ_API_BASE}/Account/{self._settings.vobiz_auth_id}/Call/"
        payload = {
            "from": self._format_from_number(),
            "to": to_e164.strip(),
            "answer_url": f"{base}/vobiz/answer?{urlencode({'call_id': call_id, 'sig': sig})}",
            "answer_method": "POST",
            "ring_url": f"{base}/vobiz/ring?{urlencode({'call_id': call_id})}",
            "hangup_url": f"{base}/vobiz/hangup?{urlencode({'call_id': call_id})}",
            # ring_timeout only limits an unanswered ring. hangup_on_ring would cut even an
            # answered call that many seconds after it started ringing.
            "ring_timeout": self._settings.call_ring_timeout_s,
            "time_limit": self._settings.call_max_duration_s + 15,
            "machine_detection": "false",
        }

        logger.info(
            "Placing Vobiz call (call_id={}, to={}, ring_timeout_s={}, time_limit={})",
            call_id,
            mask_phone(to_e164),
            self._settings.call_ring_timeout_s,
            self._settings.call_max_duration_s + 15,
        )

        if self._http_client is not None:
            resp = await self._http_client.post(
                url, headers=self._auth_headers(), json=payload, timeout=10.0
            )
        else:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    url, headers=self._auth_headers(), json=payload, timeout=10.0
                )

        if not resp.is_success:
            self._raise_vobiz_error("Make Call", resp)
        body = resp.json()
        request_uuid = body.get("request_uuid")
        if not isinstance(request_uuid, str) or not request_uuid.strip():
            raise RuntimeError(f"Vobiz Make Call response missing request_uuid: {body!r}")
        return request_uuid

    async def hangup_call(self, call_uuid: str) -> None:
        """Hang up an active call or cancel a ringing call via Vobiz DELETE Call endpoint."""
        if not call_uuid.strip():
            return
        url = f"{VOBIZ_API_BASE}/Account/{self._settings.vobiz_auth_id}/Call/{call_uuid}/"
        if self._http_client is not None:
            resp = await self._http_client.delete(url, headers=self._auth_headers(), timeout=5.0)
        else:
            async with httpx.AsyncClient() as client:
                resp = await client.delete(url, headers=self._auth_headers(), timeout=5.0)

        if resp.status_code in (204, 404):
            logger.info(
                "Vobiz hangup complete (call_uuid={}, status={})", call_uuid, resp.status_code
            )
            return
        if not resp.is_success:
            self._raise_vobiz_error("hangup", resp)

    async def cancel_call(self, sid: str) -> None:
        """Cancel a queued or ringing call."""
        await self.hangup_call(sid)

    async def complete_call(self, sid: str) -> None:
        """End an active call."""
        await self.hangup_call(sid)

    def validate_webhook(self, url: str, params: dict[str, str], signature: str) -> bool:
        """Validate a Vobiz V3/V2 callback signature given base_url and header map."""
        base_url = url.split("?", 1)[0]
        headers = dict(params)
        if signature and "x-vobiz-signature-v3" not in {k.lower() for k in headers}:
            headers["X-Vobiz-Signature-V3"] = signature
        valid, _ = verify_vobiz_callback_headers(
            self._settings.vobiz_auth_token,
            base_url,
            headers,
        )
        return valid
