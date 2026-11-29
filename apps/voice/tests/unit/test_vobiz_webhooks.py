"""Tests for Vobiz callback routes (/vobiz/answer, /ring, /hangup) and WS /vobiz/media."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from loguru import logger
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.settings import Settings
from app.telephony.vobiz_provider import sign_call_id
from app.voice import context as voice_context
from app.voice import pipeline as voice_pipeline

PUBLIC_BASE = "https://spike-tunnel.trycloudflare.com"
AUTH_TOKEN = "vobiz-webhook-secret-token"
APP_SECRET = "sau-phone-app-secret"

_START_EVENT = {
    "event": "start",
    "start": {
        "streamId": "stream-123",
        "callId": "vobiz-call-999",
        "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000},
    },
}


def _v3_headers(path: str, nonce: str = "nonce-123") -> dict[str, str]:
    base_url = f"{PUBLIC_BASE}{path}"
    digest = hmac.new(
        AUTH_TOKEN.encode(),
        f"{base_url}.{nonce}".encode(),
        hashlib.sha256,
    ).digest()
    return {
        "X-Vobiz-Signature-V3": base64.b64encode(digest).decode(),
        "X-Vobiz-Signature-V3-Nonce": nonce,
    }


def _v2_headers(path: str, nonce: str = "nonce-456") -> dict[str, str]:
    base_url = f"{PUBLIC_BASE}{path}"
    digest = hmac.new(
        AUTH_TOKEN.encode(),
        f"{base_url}{nonce}".encode(),
        hashlib.sha256,
    ).digest()
    return {
        "X-Vobiz-Signature-V2": base64.b64encode(digest).decode(),
        "X-Vobiz-Signature-V2-Nonce": nonce,
    }


def _make_client(tmp_path: Path, **overrides: object) -> TestClient:
    base: dict[str, object] = {
        "app_mode": "demo",
        "live_dial_enabled": False,
        "app_secret": APP_SECRET,
        "public_base_url": f"{PUBLIC_BASE}/",
        "vobiz_auth_id": "MA_TEST",
        "vobiz_auth_token": AUTH_TOKEN,
        "vobiz_from_number": "+918064264631",
        "allowlist_path": str(tmp_path / "missing.csv"),
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
    }
    base.update(overrides)
    settings = Settings(_env_file=None, **base)  # type: ignore[arg-type]
    return TestClient(create_app(settings))


def test_vobiz_answer_valid_v3_returns_xml_from_public_base_url(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    call_id = "01TESTCALL1"
    sig = sign_call_id(APP_SECRET, call_id)
    headers = _v3_headers("/vobiz/answer")
    headers["Host"] = "spoofed-host.attacker.example"

    resp = client.post(
        f"/vobiz/answer?call_id={call_id}&sig={sig}",
        data={"CallUUID": "vobiz-uuid-1", "Event": "StartApp"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/xml")
    body = resp.text
    assert 'bidirectional="true"' in body
    assert 'audioTrack="inbound"' in body
    assert 'contentType="audio/x-mulaw;rate=8000"' in body
    expected_wss = (
        f"wss://spike-tunnel.trycloudflare.com/vobiz/media?call_id={call_id}&amp;sig={sig}"
    )
    assert expected_wss in body
    assert "spoofed-host.attacker.example" not in body
    assert "<Record" not in body


def test_vobiz_answer_valid_v2_fallback_succeeds(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    call_id = "01TESTCALL2"
    sig = sign_call_id(APP_SECRET, call_id)
    resp = client.post(
        f"/vobiz/answer?call_id={call_id}&sig={sig}",
        data={"CallUUID": "vobiz-uuid-2"},
        headers=_v2_headers("/vobiz/answer"),
    )
    assert resp.status_code == 200
    assert "<Stream " in resp.text


@pytest.mark.parametrize(
    ("headers", "sig_override"),
    [
        ({}, None),
        ({"X-Vobiz-Signature-V3": "bad", "X-Vobiz-Signature-V3-Nonce": "n"}, None),
        (_v3_headers("/vobiz/answer"), "wrong-call-sig"),
        (_v3_headers("/vobiz/answer"), ""),
    ],
)
def test_vobiz_answer_rejects_bad_signatures_with_403(
    tmp_path: Path,
    headers: dict[str, str],
    sig_override: str | None,
) -> None:
    client = _make_client(tmp_path)
    call_id = "01TESTCALL3"
    sig = sign_call_id(APP_SECRET, call_id) if sig_override is None else sig_override
    resp = client.post(
        f"/vobiz/answer?call_id={call_id}&sig={sig}",
        data={"CallUUID": "vobiz-uuid-3"},
        headers=headers,
    )
    assert resp.status_code == 403


@pytest.mark.parametrize("endpoint", ["/vobiz/ring", "/vobiz/hangup"])
def test_vobiz_ring_and_hangup_verify_signature(tmp_path: Path, endpoint: str) -> None:
    client = _make_client(tmp_path)
    ok_v3 = client.post(
        f"{endpoint}?call_id=01CALL",
        data={"CallUUID": "uuid-1", "Event": "Ring", "CallStatus": "ringing"},
        headers=_v3_headers(endpoint),
    )
    assert ok_v3.status_code == 200

    ok_v2 = client.post(
        f"{endpoint}?call_id=01CALL",
        data={"CallUUID": "uuid-1", "Event": "Hangup", "HangupCause": "NORMAL_CLEARING"},
        headers=_v2_headers(endpoint),
    )
    assert ok_v2.status_code == 200

    missing = client.post(f"{endpoint}?call_id=01CALL", data={"CallUUID": "uuid-1"})
    assert missing.status_code == 403

    bad_nonce = _v3_headers(endpoint, nonce="nonce-a")
    bad_nonce["X-Vobiz-Signature-V3-Nonce"] = "nonce-b"
    wrong = client.post(
        f"{endpoint}?call_id=01CALL",
        data={"CallUUID": "uuid-1"},
        headers=bad_nonce,
    )
    assert wrong.status_code == 403


def test_vobiz_media_ws_closes_1008_on_invalid_sig(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    with (
        client.websocket_connect("/vobiz/media?call_id=01CALL&sig=invalid") as ws,
        pytest.raises(WebSocketDisconnect) as exc_info,
    ):
        ws.receive_text()
    assert exc_info.value.code == 1008


def test_vobiz_media_ws_closes_1011_in_demo_mode(tmp_path: Path) -> None:
    client = _make_client(tmp_path, app_mode="demo", sarvam_api_key="fake-key")
    call_id = "01DEMOCALL"
    sig = sign_call_id(APP_SECRET, call_id)
    with (
        client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
        pytest.raises(WebSocketDisconnect) as exc_info,
    ):
        ws.send_text(json.dumps(_START_EVENT))
        ws.receive_text()
    assert exc_info.value.code == 1011


def test_vobiz_media_ws_closes_1011_when_sarvam_key_missing(tmp_path: Path) -> None:
    client = _make_client(tmp_path, app_mode="live", sarvam_api_key="")
    call_id = "01NOKEYCALL"
    sig = sign_call_id(APP_SECRET, call_id)
    with (
        client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
        pytest.raises(WebSocketDisconnect) as exc_info,
    ):
        ws.send_text(json.dumps(_START_EVENT))
        ws.receive_text()
    assert exc_info.value.code == 1011


def test_vobiz_media_ws_closes_1011_when_voice_missing(tmp_path: Path) -> None:
    client = _make_client(
        tmp_path,
        app_mode="live",
        sarvam_api_key="fake-sarvam-key",
        sarvam_tts_voice_hi="",
    )
    call_id = "01NOVOICECALL"
    sig = sign_call_id(APP_SECRET, call_id)
    with (
        client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
        pytest.raises(WebSocketDisconnect) as exc_info,
    ):
        ws.send_text(json.dumps(_START_EVENT))
        ws.receive_text()
    assert exc_info.value.code == 1011


def test_vobiz_media_ws_uses_test_context_when_unregistered(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    voice_context.clear_call_contexts()
    captured: dict[str, Any] = {}
    logs: list[str] = []
    sink_id = logger.add(lambda msg: logs.append(str(msg)), level="INFO")

    async def _fake_live_call(
        websocket: Any,
        *,
        call_id: str,
        start: dict[str, object],
        settings: Settings,
        context: voice_context.CallContext,
        on_caption: Any = None,
    ) -> None:
        del settings, on_caption
        captured["call_id"] = call_id
        captured["start"] = start
        captured["context"] = context
        await websocket.close(code=1000)

    monkeypatch.setattr(voice_pipeline, "run_live_call", _fake_live_call)

    client = _make_client(
        tmp_path,
        app_mode="live",
        sarvam_api_key="fake-sarvam-key",
        sarvam_tts_voice_hi="aparna_hi_customer",
    )
    call_id = "01LIVECALL"
    sig = sign_call_id(APP_SECRET, call_id)
    try:
        with (
            client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
            pytest.raises(WebSocketDisconnect) as exc_info,
        ):
            ws.send_text(json.dumps(_START_EVENT))
            ws.receive_text()
    finally:
        logger.remove(sink_id)

    assert exc_info.value.code == 1000
    assert captured["call_id"] == call_id
    assert captured["start"] == {
        "stream_id": "stream-123",
        "call_id": "vobiz-call-999",
        "encoding": "audio/x-mulaw",
        "sample_rate": 8000,
    }
    ctx: voice_context.CallContext = captured["context"]
    assert ctx.shop_name == "Sai Medicals"
    assert ctx.shop_area == "Ameerpet"
    assert ctx.medicine_display == "Cisplatin"
    assert ctx.strength == "50 mg"
    assert ctx.quantity == 2
    assert ctx.unit == "vial"
    assert ctx.first_name == "Ravi"
    assert ctx.language == "hi-IN"
    assert any("call_context=test" in line for line in logs)


def test_vobiz_media_ws_uses_registered_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    voice_context.clear_call_contexts()
    custom_ctx = voice_context.CallContext(
        shop_name="Arogya Pharmacy",
        shop_area="Begumpet",
        language="en-IN",
        medicine_display="Carboplatin",
        strength="150 mg",
        form="injection",
        quantity=1,
        unit="vial",
        first_name="Meera",
        needed_by_spoken="today evening",
        seconds_left=90,
    )
    call_id = "01REGCTX"
    voice_context.register_call_context(call_id, custom_ctx)
    captured: dict[str, Any] = {}

    async def _fake_live_call(
        websocket: Any,
        *,
        call_id: str,
        start: dict[str, object],
        settings: Settings,
        context: voice_context.CallContext,
        on_caption: Any = None,
    ) -> None:
        del start, settings, on_caption
        captured["call_id"] = call_id
        captured["context"] = context
        await websocket.close(code=1000)

    monkeypatch.setattr(voice_pipeline, "run_live_call", _fake_live_call)

    client = _make_client(
        tmp_path,
        app_mode="live",
        sarvam_api_key="fake-sarvam-key",
        sarvam_tts_voice="simran_en_customer",
    )
    sig = sign_call_id(APP_SECRET, call_id)
    try:
        with (
            client.websocket_connect(f"/vobiz/media?call_id={call_id}&sig={sig}") as ws,
            pytest.raises(WebSocketDisconnect) as exc_info,
        ):
            ws.send_text(json.dumps(_START_EVENT))
            ws.receive_text()
    finally:
        voice_context.clear_call_contexts()

    assert exc_info.value.code == 1000
    assert captured["context"] == custom_ctx
