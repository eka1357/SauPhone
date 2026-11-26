"""FastAPI application factory for the Sau Phone voice service."""

from __future__ import annotations

import csv
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.api.config import router as config_router
from app.services.logging import configure_logging
from app.settings import Settings


def _count_allowlist_rows(settings: Settings) -> int:
    path = settings.allowlist_file
    if not path.exists():
        return 0
    with path.open("r", encoding="utf-8", newline="") as handle:
        return sum(1 for row in csv.DictReader(handle) if any(row.values()))


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the voice service FastAPI app."""
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(level=cfg.log_level, log_format=cfg.log_format)
        allowlist_count = _count_allowlist_rows(cfg)
        app.state.allowlist_count = allowlist_count
        cfg.validate_startup(allowlist_count=allowlist_count)
        logger.info(
            "Voice service starting (mode={}, allowlist_rows={})",
            cfg.app_mode,
            allowlist_count,
        )
        yield
        logger.info("Voice service shutting down")

    app = FastAPI(
        title="Sau Phone Voice Service",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.allowlist_count = _count_allowlist_rows(cfg)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[cfg.web_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Live-Code", "Last-Event-ID"],
    )

    app.include_router(config_router)
    return app
