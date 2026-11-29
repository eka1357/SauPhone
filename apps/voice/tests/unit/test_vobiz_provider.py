"""Unit tests for VobizProvider Make Call, DELETE hangup, and V3/V2 signature verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import httpx
import pytest
import respx
from loguru import logger

from app.settings import Settings
from app.telephony.vobiz_provider import (
    VobizProvider,
    build_answer_xml,
    build_public_base_url,
    sign_call_id,
    verify_call_sig,
    verify_vobiz_callback_headers,
)


def _independent_v3(token: str, base_url: str, nonce: str) -> str:
    mac = hmac.new(token.encode(), f"{base_url}.{nonce}".encode(), hashlib.sha256).digest()
    return base64.b64encode(mac).decode()


def _independent_v2(token: str, base_url: str, nonce: str) -> str:
    mac = hmac.new(token.encode(), f"{base_url}{nonce}".encode(), hashlib.sha256).digest()
    return base64.b64encode(mac).decode()


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_mode": "live",
        "live_dial_enabled": True,
        "app_secret": "test-app-secret-value",
        "public_base_url": "https://demo-tunnel.trycloudflare.com/",
        "vobiz_auth_id": "MA_TEST_ID",
        "vobiz_auth_token": "super-secret-vobiz-token",
        "vobiz_from_number": "+918064264631",
        "call_ring_timeout_s": 20,
        "call_max_duration_s": 90,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


async def test_place_call_sends_expected_vobiz_request() -> None:
    settings = _settings()
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post("https://api.vobiz.ai/api/v1/Account/MA_TEST_ID/Call/").mock(
            return_value=httpx.Response(201, json={"request_uuid": "vobiz-uuid-123"})
        )
        async with httpx.AsyncClient() as client:
            provider = VobizProvider(settings, http_client=client)
            call_uuid = await provider.place_call("01TESTCALLID", "+919876543210")

    assert call_uuid == "vobiz-uuid-123"
    req = route.calls[0].request
    assert req.headers["X-Auth-ID"] == "MA_TEST_ID"
    assert req.headers["X-Auth-Token"] == "super-secret-vobiz-token"
    payload = json.loads(req.content)
    expected_sig = sign_call_id("test-app-secret-value", "01TESTCALLID")
    assert payload["from"] == "918064264631"
    assert payload["to"] == "+919876543210"
    assert payload["answer_url"] == (
        f"https://demo-tunnel.trycloudflare.com/vobiz/answer"
        f"?call_id=01TESTCALLID&sig={expected_sig}"
    )
    assert payload["answer_method"] == "POST"
    assert payload["ring_url"] == (
        "https://demo-tunnel.trycloudflare.com/vobiz/ring?call_id=01TESTCALLID"
    )
    assert payload["hangup_url"] == (
        "https://demo-tunnel.trycloudflare.com/vobiz/hangup?call_id=01TESTCALLID"
    )
    assert payload["ring_timeout"] == 20
    assert "hangup_on_ring" not in payload
    assert payload["time_limit"] == 105
    assert payload["machine_detection"] == "false"


@pytest.mark.parametrize("status_code", [204, 404])
async def test_hangup_call_handles_204_and_404(status_code: int) -> None:
    settings = _settings()
    with respx.mock(assert_all_called=True) as mock:
        route = mock.delete(
            "https://api.vobiz.ai/api/v1/Account/MA_TEST_ID/Call/vobiz-uuid-123/"
        ).mock(return_value=httpx.Response(status_code))
        async with httpx.AsyncClient() as client:
            provider = VobizProvider(settings, http_client=client)
            await provider.complete_call("vobiz-uuid-123")

    req = route.calls[0].request
    assert req.headers["X-Auth-ID"] == "MA_TEST_ID"
    assert req.headers["X-Auth-Token"] == "super-secret-vobiz-token"


async def test_hangup_call_raises_on_500() -> None:
    settings = _settings()
    with respx.mock(assert_all_called=True) as mock:
        mock.delete("https://api.vobiz.ai/api/v1/Account/MA_TEST_ID/Call/vobiz-uuid-123/").mock(
            return_value=httpx.Response(500, text="server error")
        )
        async with httpx.AsyncClient() as client:
            provider = VobizProvider(settings, http_client=client)
            with pytest.raises(httpx.HTTPStatusError, match="status=500.*server error"):
                await provider.cancel_call("vobiz-uuid-123")


async def test_place_call_400_logs_and_surfaces_body_snippet_without_headers() -> None:
    settings = _settings()
    long_body = '{"error":"invalid from number","detail":"' + ("x" * 600) + '"}'
    expected_snippet = long_body[:500]
    captured: list[str] = []
    sink_id = logger.add(lambda msg: captured.append(str(msg)), level="ERROR")
    try:
        with respx.mock(assert_all_called=True) as mock:
            mock.post("https://api.vobiz.ai/api/v1/Account/MA_TEST_ID/Call/").mock(
                return_value=httpx.Response(400, text=long_body)
            )
            async with httpx.AsyncClient() as client:
                provider = VobizProvider(settings, http_client=client)
                with pytest.raises(httpx.HTTPStatusError) as exc_info:
                    await provider.place_call("01TEST400", "+919876543210")
    finally:
        logger.remove(sink_id)

    err_msg = str(exc_info.value)
    logged = "\n".join(captured)
    assert "status=400" in err_msg
    assert expected_snippet in err_msg
    assert long_body not in err_msg
    assert "status=400" in logged
    assert expected_snippet in logged
    assert "X-Auth-Token" not in logged
    assert "super-secret-vobiz-token" not in logged
    assert "super-secret-vobiz-token" not in err_msg


async def test_hangup_call_400_logs_and_surfaces_body_snippet_without_headers() -> None:
    settings = _settings()
    body = '{"error":"bad call_uuid"}'
    captured: list[str] = []
    sink_id = logger.add(lambda msg: captured.append(str(msg)), level="ERROR")
    try:
        with respx.mock(assert_all_called=True) as mock:
            mock.delete("https://api.vobiz.ai/api/v1/Account/MA_TEST_ID/Call/bad-uuid/").mock(
                return_value=httpx.Response(400, text=body)
            )
            async with httpx.AsyncClient() as client:
                provider = VobizProvider(settings, http_client=client)
                with pytest.raises(httpx.HTTPStatusError) as exc_info:
                    await provider.hangup_call("bad-uuid")
    finally:
        logger.remove(sink_id)

    err_msg = str(exc_info.value)
    logged = "\n".join(captured)
    assert "status=400" in err_msg
    assert body in err_msg
    assert "status=400" in logged
    assert body in logged
    assert "X-Auth-Token" not in logged
    assert "super-secret-vobiz-token" not in logged


def test_build_answer_xml_uses_public_base_url_and_escapes_amp() -> None:
    xml = build_answer_xml("https://demo-tunnel.trycloudflare.com/", "call-1", "deadbeef")
    assert 'bidirectional="true"' in xml
    assert 'audioTrack="inbound"' in xml
    assert 'keepCallAlive="true"' in xml
    assert 'contentType="audio/x-mulaw;rate=8000"' in xml
    assert "wss://demo-tunnel.trycloudflare.com/vobiz/media?call_id=call-1&amp;sig=deadbeef" in xml
    assert "<Record" not in xml


def test_build_public_base_url_strips_trailing_slash_and_query() -> None:
    assert (
        build_public_base_url("https://example.trycloudflare.com/", "/vobiz/answer?call_id=1")
        == "https://example.trycloudflare.com/vobiz/answer"
    )
    assert build_public_base_url("", "/vobiz/answer") == ""


def test_verify_call_sig_roundtrip_and_fail_closed() -> None:
    sig = sign_call_id("secret-k", "call-42")
    tampered = sig[:-1] + ("1" if sig[-1] == "0" else "0")
    assert verify_call_sig("secret-k", "call-42", sig) is True
    assert verify_call_sig("secret-k", "call-42", tampered) is False
    assert verify_call_sig("", "call-42", sig) is False
    assert verify_call_sig("secret-k", "", sig) is False
    assert verify_call_sig("secret-k", "call-42", "") is False


def test_verify_vobiz_callback_v3_and_v2_matrix() -> None:
    token = "vobiz-auth-token-xyz"
    base_url = "https://demo-tunnel.trycloudflare.com/vobiz/answer"
    nonce = "1732620000123"
    valid_v3 = _independent_v3(token, base_url, nonce)
    valid_v2 = _independent_v2(token, base_url, nonce)

    # Valid V3
    assert verify_vobiz_callback_headers(
        token,
        base_url,
        {"X-Vobiz-Signature-V3": valid_v3, "X-Vobiz-Signature-V3-Nonce": nonce},
    ) == (True, "v3")

    # Valid V2 fallback when V3 absent
    assert verify_vobiz_callback_headers(
        token,
        base_url,
        {"X-Vobiz-Signature-V2": valid_v2, "X-Vobiz-Signature-V2-Nonce": nonce},
    ) == (True, "v2")

    # Missing signature headers -> fails closed
    assert verify_vobiz_callback_headers(token, base_url, {}) == (False, "missing")

    # Wrong V3 nonce -> fails closed
    assert verify_vobiz_callback_headers(
        token,
        base_url,
        {"X-Vobiz-Signature-V3": valid_v3, "X-Vobiz-Signature-V3-Nonce": "wrong-nonce"},
    ) == (False, "v3")

    # Missing V3 nonce -> fails closed
    assert verify_vobiz_callback_headers(
        token,
        base_url,
        {"X-Vobiz-Signature-V3": valid_v3},
    ) == (False, "v3")

    # Invalid V3 must NOT fall back to valid V2 (fail closed)
    assert verify_vobiz_callback_headers(
        token,
        base_url,
        {
            "X-Vobiz-Signature-V3": "tampered",
            "X-Vobiz-Signature-V3-Nonce": nonce,
            "X-Vobiz-Signature-V2": valid_v2,
            "X-Vobiz-Signature-V2-Nonce": nonce,
        },
    ) == (False, "v3")

    # Wrong V2 nonce -> fails closed
    assert verify_vobiz_callback_headers(
        token,
        base_url,
        {"X-Vobiz-Signature-V2": valid_v2, "X-Vobiz-Signature-V2-Nonce": "wrong-nonce"},
    ) == (False, "v2")

    # Mismatched base URL -> fails closed
    assert verify_vobiz_callback_headers(
        token,
        "https://other.trycloudflare.com/vobiz/answer",
        {"X-Vobiz-Signature-V3": valid_v3, "X-Vobiz-Signature-V3-Nonce": nonce},
    ) == (False, "v3")


def test_failed_signature_logs_metadata_without_token_or_sig_value() -> None:
    token = "never-log-this-token-999"
    bad_sig = "never-log-this-sig-value-888"
    base_url = "https://demo-tunnel.trycloudflare.com/vobiz/ring"
    captured: list[str] = []
    sink_id = logger.add(lambda msg: captured.append(str(msg)), level="WARNING")
    try:
        valid, version = verify_vobiz_callback_headers(
            token,
            base_url,
            {"X-Vobiz-Signature-V3": bad_sig, "X-Vobiz-Signature-V3-Nonce": "12345"},
        )
    finally:
        logger.remove(sink_id)

    assert valid is False
    assert version == "v3"
    joined = "\n".join(captured)
    assert "version=v3" in joined
    assert "x-vobiz-signature-v3" in joined
    assert "x-vobiz-signature-v3-nonce" in joined
    assert base_url in joined
    assert token not in joined
    assert bad_sig not in joined
