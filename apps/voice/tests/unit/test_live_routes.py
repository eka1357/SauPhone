"""The phone routes are optional in demo mode and mandatory in live mode."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI

from app.main import create_app
from app.settings import Settings


def _settings(tmp_path: Path, mode: str) -> Settings:
    return Settings(
        _env_file=None,
        app_mode=mode,  # type: ignore[arg-type]
        live_dial_enabled=False,
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        allowlist_path=str(tmp_path / "missing_allowlist.csv"),
    )


def _paths(app: FastAPI) -> set[str]:
    return set(app.openapi()["paths"])


def test_demo_mode_starts_without_the_phone_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "app.api.vobiz_webhooks", None)  # import now fails
    app = create_app(_settings(tmp_path, "demo"))
    assert "/healthz" in _paths(app)
    assert "/vobiz/answer" not in _paths(app)


def test_live_mode_refuses_to_start_without_the_phone_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "app.api.vobiz_webhooks", None)
    with pytest.raises(ImportError):
        create_app(_settings(tmp_path, "live"))


def test_phone_routes_are_present_when_the_stack_is_installed(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, "demo"))
    assert "/vobiz/answer" in _paths(app)
