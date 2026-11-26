"""Unit tests for app.tools.dial_test safety checks and hangup-on-interrupt behavior."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

import app.tools.dial_test as dial_test
from app.settings import Settings

IST = ZoneInfo("Asia/Kolkata")


def _write_allowlist(tmp_path: Path) -> Path:
    csv_path = tmp_path / "allowlist.csv"
    header = (
        "shop_id,name,area,address,lat,lng,languages,"
        "phone_e164,consent_by,consent_at,consent_note\n"
    )
    row = (
        "vol-01,Volunteer One,Ameerpet,Table A,17.4,78.4,hi-IN,"
        "+919876543210,Owner,2026-11-26T10:00:00+05:30,ok\n"
    )
    csv_path.write_text(header + row, encoding="utf-8")
    return csv_path


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_mode": "live",
        "live_dial_enabled": True,
        "app_secret": "test-secret",
        "public_base_url": "https://demo.trycloudflare.com",
        "vobiz_auth_id": "MA_TEST",
        "vobiz_auth_token": "tok",
        "vobiz_from_number": "+918064264631",
        "allowlist_path": str(_write_allowlist(tmp_path)),
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


async def test_dial_test_refuses_unknown_shop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _settings(tmp_path)
    monkeypatch.setattr(dial_test, "Settings", lambda: cfg)
    code = await dial_test._run_dial("unknown-shop", from_with_plus=False)
    assert code == 1


async def test_dial_test_refuses_demo_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _settings(tmp_path, app_mode="demo", live_dial_enabled=False)
    monkeypatch.setattr(dial_test, "Settings", lambda: cfg)
    code = await dial_test._run_dial("vol-01", from_with_plus=False)
    assert code == 1


async def test_dial_test_aborts_on_wrong_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _settings(tmp_path)
    monkeypatch.setattr(dial_test, "Settings", lambda: cfg)

    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime(2026, 11, 26, 14, 0, tzinfo=IST)

    monkeypatch.setattr(dial_test, "datetime", _FakeDatetime)
    monkeypatch.setattr("builtins.input", lambda _prompt: "nope")

    called = False

    async def _never_call(*args: Any, **kwargs: Any) -> str:
        nonlocal called
        called = True
        return "uuid"

    monkeypatch.setattr(dial_test.VobizProvider, "place_call", _never_call)
    code = await dial_test._run_dial("vol-01", from_with_plus=False)
    assert code == 1
    assert called is False


async def test_dial_test_hangs_up_on_ctrl_c(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg = _settings(tmp_path)
    monkeypatch.setattr(dial_test, "Settings", lambda: cfg)

    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime(2026, 11, 26, 14, 0, tzinfo=IST)

    monkeypatch.setattr(dial_test, "datetime", _FakeDatetime)
    monkeypatch.setattr("builtins.input", lambda _prompt: "DIAL vol-01")

    hung_up: list[str] = []

    async def _fake_place_call(self: Any, call_id: str, to_e164: str) -> str:
        return "vobiz-uuid-ctrlc"

    async def _fake_hangup(self: Any, call_uuid: str) -> None:
        hung_up.append(call_uuid)

    async def _raise_cancel(_secs: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(dial_test.VobizProvider, "place_call", _fake_place_call)
    monkeypatch.setattr(dial_test.VobizProvider, "hangup_call", _fake_hangup)
    monkeypatch.setattr(dial_test.asyncio, "sleep", _raise_cancel)

    code = await dial_test._run_dial("vol-01", from_with_plus=False)
    out = capsys.readouterr().out
    assert code == 130
    assert "vobiz-uuid-ctrlc" in out
    assert hung_up == ["vobiz-uuid-ctrlc"]
