"""FastAPI application factory for the Sau Phone voice service."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.api.config import router as config_router
from app.api.vobiz_webhooks import router as vobiz_router
from app.services.allowlist import load_allowlist_file
from app.services.logging import configure_logging
from app.settings import Settings


def _load_allowlist_count(settings: Settings) -> int:
    result = load_allowlist_file(
        settings.allowlist_file,
        allow_non_indian_test_numbers=settings.allow_non_indian_test_numbers,
    )
    return len(result.shops)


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

    app = FastAPI(
        title="Sau Phone Voice Service",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.allowlist_count = _load_allowlist_count(cfg)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[cfg.web_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Live-Code", "Last-Event-ID"],
    )

    app.include_router(config_router)
    app.include_router(vobiz_router)
    return app
