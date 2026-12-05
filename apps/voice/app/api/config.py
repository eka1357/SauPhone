"""Health, readiness and safe public config endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.settings import Settings

router = APIRouter(tags=["config"])


class HealthResponse(BaseModel):
    status: str


class ReadyChecks(BaseModel):
    db: str
    playbooks: str
    allowlist: str
    sarvam_key: str
    vobiz_keys: str


class ReadyResponse(BaseModel):
    status: str
    checks: ReadyChecks


class LimitsConfig(BaseModel):
    max_parallel_calls: int
    call_max_duration_s: int
    ring_timeout_s: int
    line_wait_max_s: int


class CallWindowConfig(BaseModel):
    start: str
    end: str
    tz: str
    open_now: bool


class PlaybookSummary(BaseModel):
    id: str
    title: str


class DemoScenarioSummary(BaseModel):
    id: str
    playbook: str
    title: str
    # Extension for the keyless web page: a sentence to say or type, and the medicine it asks for.
    sample_utterance: str | None = None
    medicine_id: str | None = None
    # The request the recording was made for, so the page can say what the replay is about.
    request: dict[str, Any] | None = None


class CapabilitiesConfig(BaseModel):
    """What the server can do without the browser's help (extension of API_CONTRACT.md)."""

    server_stt: bool = False
    server_tts: bool = False
    parser: str = "rules"


class PublicConfigResponse(BaseModel):
    mode: str
    live_available: bool
    live_reasons: list[str]
    hybrid_live: bool = False
    # nearby-live (ADR-020): real nearby pharmacies, consent asked on every call.
    nearby_live: bool = False
    allow_holds: bool = False
    # Which live mode the page should present: "demo", "hybrid" or "nearby".
    live_mode: str = "demo"
    # Who places live calls (ADR-021): "vobiz" (live captions) or "sarvam" (transcript at the end).
    call_backend: str = "vobiz"
    limits: LimitsConfig
    call_window: CallWindowConfig
    languages: list[str]
    playbooks: list[PlaybookSummary]
    demo_scenarios: list[DemoScenarioSummary]
    capabilities: CapabilitiesConfig = CapabilitiesConfig()


def load_playbook_metadata(
    playbooks_dir: Path,
) -> tuple[list[PlaybookSummary], list[DemoScenarioSummary], list[str]]:
    """Read playbook titles, supported languages and demo scenarios from playbooks/*/."""
    playbooks: list[PlaybookSummary] = []
    scenarios: list[DemoScenarioSummary] = []
    languages: list[str] = []

    if not playbooks_dir.exists():
        return playbooks, scenarios, languages

    for pb_file in sorted(playbooks_dir.glob("*/playbook.yaml")):
        raw = yaml.safe_load(pb_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            continue
        pb_id = str(raw.get("id", pb_file.parent.name))
        title_field = raw.get("title", {})
        if isinstance(title_field, dict):
            title = str(title_field.get("en-IN") or next(iter(title_field.values()), pb_id))
        else:
            title = str(title_field or pb_id)
        playbooks.append(PlaybookSummary(id=pb_id, title=title))

        for lang in raw.get("languages", []):
            lang_str = str(lang)
            if lang_str not in languages:
                languages.append(lang_str)

        files_section = raw.get("files", {})
        demo_map = (
            files_section.get("demo_scenarios", {}) if isinstance(files_section, dict) else {}
        )
        if isinstance(demo_map, dict):
            for scenario_key, rel_path in demo_map.items():
                scenario_path = (pb_file.parent / str(rel_path)).resolve()
                if not scenario_path.exists():
                    continue
                scenario_data = json.loads(scenario_path.read_text(encoding="utf-8"))
                scenarios.append(
                    DemoScenarioSummary(
                        id=str(scenario_data.get("id", scenario_key)),
                        playbook=str(scenario_data.get("playbook", pb_id)),
                        title=str(scenario_data.get("title", scenario_key)),
                        sample_utterance=scenario_data.get("sample_utterance"),
                        medicine_id=(
                            scenario_data.get("request", {}).get("medicine", {}).get("medicine_id")
                        ),
                        request=scenario_data.get("request"),
                    )
                )

    return playbooks, scenarios, languages


async def _check_db(settings: Settings) -> bool:
    engine = create_async_engine(settings.effective_database_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
    finally:
        await engine.dispose()


def _get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _get_allowlist_count(request: Request) -> int:
    count: int = getattr(request.app.state, "allowlist_count", 0)
    return count


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    """Process liveness check without external dependencies."""
    return HealthResponse(status="ok")


@router.get("/readyz", response_model=ReadyResponse)
async def readyz(request: Request) -> JSONResponse:
    """Readiness check verifying DB connectivity and playbook availability."""
    settings = _get_settings(request)
    db_ok = await _check_db(settings)
    playbooks, _, _ = load_playbook_metadata(settings.playbooks_dir)
    playbooks_ok = len(playbooks) > 0
    allowlist_count = _get_allowlist_count(request)

    checks = ReadyChecks(
        db="ok" if db_ok else "error",
        playbooks="ok" if playbooks_ok else "missing",
        allowlist=f"{allowlist_count} loaded",
        sarvam_key="present" if settings.has_sarvam_key else "missing",
        vobiz_keys="present" if settings.has_vobiz_keys else "missing",
    )
    ready = db_ok and playbooks_ok
    payload = ReadyResponse(status="ready" if ready else "not_ready", checks=checks)
    return JSONResponse(status_code=200 if ready else 503, content=payload.model_dump())


@router.get("/api/config", response_model=PublicConfigResponse)
async def api_config(request: Request) -> PublicConfigResponse:
    """Expose safe non-secret configuration to the web client."""
    settings = _get_settings(request)
    allowlist_count = _get_allowlist_count(request)
    reasons = settings.live_reasons(allowlist_count=allowlist_count)
    playbooks, demo_scenarios, languages = load_playbook_metadata(settings.playbooks_dir)
    window_open = settings.is_call_window_open()
    manager = getattr(request.app.state, "hunts", None)
    nearby = settings.nearby_live_enabled and not reasons and manager is not None
    hybrid_shop, _ = (
        manager.evaluate_hybrid_live()
        if manager is not None and not settings.nearby_live_enabled
        else (None, "unavailable")
    )
    live_mode = "nearby" if nearby else ("hybrid" if hybrid_shop is not None else "demo")

    return PublicConfigResponse(
        mode=settings.app_mode,
        live_available=len(reasons) == 0,
        live_reasons=reasons,
        hybrid_live=hybrid_shop is not None,
        nearby_live=nearby,
        allow_holds=settings.allow_holds,
        live_mode=live_mode,
        call_backend=settings.call_backend,
        limits=LimitsConfig(
            max_parallel_calls=settings.max_parallel_calls,
            call_max_duration_s=settings.call_max_duration_s,
            ring_timeout_s=settings.call_ring_timeout_s,
            line_wait_max_s=settings.line_wait_max_s,
        ),
        call_window=CallWindowConfig(
            start=settings.call_window_start,
            end=settings.call_window_end,
            tz=settings.tz_name,
            open_now=window_open,
        ),
        languages=languages,
        playbooks=playbooks,
        demo_scenarios=demo_scenarios,
        capabilities=CapabilitiesConfig(),
    )
