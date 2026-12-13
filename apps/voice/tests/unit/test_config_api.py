"""Unit tests for voice service M0.4 scaffold endpoints and settings."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_app
from app.settings import Settings


def _demo_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test.db"
    return Settings(
        _env_file=None,
        app_mode="demo",
        live_dial_enabled=False,
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        allowlist_path=str(tmp_path / "missing_allowlist.csv"),
        sarvam_api_key="test-sarvam-key",
        vobiz_auth_id="test-vobiz-id",
        vobiz_auth_token="test-vobiz-token",
        vobiz_from_number="+918064264631",
    )


async def test_healthz_returns_ok(tmp_path: Path) -> None:
    app = create_app(_demo_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_readyz_reports_vobiz_keys_and_db(tmp_path: Path) -> None:
    app = create_app(_demo_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/readyz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["checks"] == {
        "db": "ok",
        "playbooks": "ok",
        "allowlist": "0 loaded",
        "sarvam_key": "present",
        "vobiz_keys": "present",
    }


async def test_api_config_returns_demo_mode_and_scenarios(tmp_path: Path) -> None:
    app = create_app(_demo_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "demo"
    assert body["live_available"] is False
    assert "APP_MODE is demo" in body["live_reasons"]
    assert body["limits"] == {
        "max_parallel_calls": 8,
        "call_max_duration_s": 90,
        "ring_timeout_s": 20,
        "line_wait_max_s": 60,
    }
    assert body["call_window"]["start"] == "09:00"
    assert body["call_window"]["end"] == "21:30"
    assert body["call_window"]["tz"] == "Asia/Kolkata"
    assert body["languages"] == ["hi-IN", "te-IN", "en-IN"]
    assert any(pb["id"] == "medicine_hunt" for pb in body["playbooks"])
    scenario_ids = {s["id"] for s in body["demo_scenarios"]}
    assert scenario_ids == {"found", "not_found", "provider_down"}


def test_live_mode_refuses_startup_with_missing_keys(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        app_mode="live",
        allowlist_path=str(tmp_path / "missing.csv"),
    )
    with pytest.raises(RuntimeError, match="APP_MODE=live"):
        settings.validate_startup(allowlist_count=0)


def test_empty_call_backend_falls_back_to_vobiz(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALL_BACKEND", "")
    assert Settings(_env_file=None).call_backend == "vobiz"  # type: ignore[call-arg]
    monkeypatch.setenv("CALL_BACKEND", "   ")
    assert Settings(_env_file=None).call_backend == "vobiz"  # type: ignore[call-arg]
    monkeypatch.setenv("CALL_BACKEND", "sarvam")
    assert Settings(_env_file=None).call_backend == "sarvam"  # type: ignore[call-arg]
    monkeypatch.setenv("CALL_BACKEND", "unknown")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]
