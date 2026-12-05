"""FastAPI application factory for the Sau Phone voice service."""

from __future__ import annotations

import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from loguru import logger

from app.api.config import router as config_router
from app.api.errors import install_error_handlers
from app.api.hunts import router as hunts_router
from app.api.intake import router as intake_router
from app.api.sarvam_webhooks import router as sarvam_router
from app.api.shops import router as shops_router
from app.core.intake_rules import IntakeParser
from app.core.playbook import Playbook, load_playbook
from app.services.allowlist import load_allowlist_file
from app.services.hunts import HuntManager
from app.services.logging import configure_logging
from app.settings import Settings

STATIC_DIR = Path(__file__).parent / "static"


def _pin_static_types() -> None:
    """Pin the file types the page needs, so it renders the same on every OS.

    Windows reads file types from the registry, where .js is sometimes "text/plain", and browsers
    then refuse to run the page's ES modules.
    """
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/javascript", ".mjs")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("font/woff2", ".woff2")


def _load_allowlist_count(settings: Settings) -> int:
    result = load_allowlist_file(
        settings.allowlist_file,
        allow_non_indian_test_numbers=settings.allow_non_indian_test_numbers,
    )
    return len(result.shops)


def _load_playbook(settings: Settings) -> Playbook | None:
    try:
        return load_playbook(settings.playbooks_dir)
    except (OSError, KeyError, ValueError) as exc:
        logger.error("playbook failed to load from {}: {}", settings.playbooks_dir, exc)
        return None


def _include_live_routes(fastapi_app: FastAPI, settings: Settings) -> None:
    """Vobiz webhooks need the pipecat stack; the keyless demo runs without it.

    In live mode a missing stack must stop the start-up: a live session without its phone routes
    would answer Vobiz with 404 and the failure would be easy to miss.
    """
    try:
        from app.api.vobiz_webhooks import router as vobiz_router
    except Exception as exc:  # a missing package or a missing system library
        if settings.app_mode == "live":
            raise
        logger.warning("live telephony routes are disabled: {}", exc)
        return
    fastapi_app.include_router(vobiz_router)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the voice service FastAPI app."""
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(level=cfg.log_level, log_format=cfg.log_format)
        allowlist = load_allowlist_file(
            cfg.allowlist_file,
            allow_non_indian_test_numbers=cfg.allow_non_indian_test_numbers,
        )
        allowlist_count = len(allowlist.shops)
        app.state.allowlist = allowlist
        app.state.allowlist_count = allowlist_count
        cfg.validate_startup(allowlist_count=allowlist_count)
        logger.info(
            "Voice service starting (mode={}, allowlist_loaded={}, allowlist_rejected={})",
            cfg.app_mode,
            allowlist_count,
            len(allowlist.rejected),
        )
        yield
        logger.info("Voice service shutting down")
        manager: HuntManager | None = app.state.hunts
        if manager is not None:
            await manager.shutdown()

    app = FastAPI(
        title="Sau Phone Voice Service",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.allowlist_count = _load_allowlist_count(cfg)
    playbook = _load_playbook(cfg)
    app.state.playbook = playbook
    app.state.hunts = HuntManager(cfg, playbook) if playbook else None
    app.state.intake = IntakeParser.from_playbook(playbook) if playbook else None

    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[cfg.web_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Live-Code", "Last-Event-ID"],
    )

    app.include_router(config_router)
    app.include_router(intake_router)
    app.include_router(hunts_router)
    app.include_router(shops_router)
    app.include_router(sarvam_router)  # ADR-021; needs no voice stack
    _include_live_routes(app, cfg)

    # The demo page is served by the same process so one container is the whole product.
    # Mounted last: every API route above takes precedence.
    if (STATIC_DIR / "index.html").exists():
        _pin_static_types()
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web")
    return app
