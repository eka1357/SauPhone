"""Hunt endpoints: start, read, stream events, cancel and share a search (API_CONTRACT.md)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from sse_starlette.sse import EventSourceResponse

from app.api.errors import ApiError
from app.core.hunt import HuntRun
from app.services.hunts import CreateHuntBody, HuntManager, NearbyLocateBody

router = APIRouter(tags=["hunts"])

PING_SECONDS = 15


def manager_of(request: Request) -> HuntManager:
    manager: HuntManager | None = getattr(request.app.state, "hunts", None)
    if manager is None:
        raise ApiError(
            503, "internal", "Playbook unavailable", "The medicine playbook failed to load."
        )
    return manager


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/api/hunts", status_code=201)
async def create_hunt(
    body: CreateHuntBody,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    live_code: Annotated[str | None, Header(alias="X-Live-Code")] = None,
) -> dict[str, Any]:
    """Start a hunt. Demo hunts replay a recorded scenario; live hunts need keys and guards."""
    if idempotency_key is not None and not 8 <= len(idempotency_key) <= 64:
        raise ApiError(400, "invalid_request", "Invalid Idempotency-Key", "Use 8 to 64 characters.")
    return await manager_of(request).create(
        body,
        client_ip=client_ip(request),
        idempotency_key=idempotency_key,
        live_code=live_code,
    )


@router.post("/api/nearby/locate")
async def nearby_locate(
    body: NearbyLocateBody,
    request: Request,
    live_code: Annotated[str | None, Header(alias="X-Live-Code")] = None,
) -> dict[str, Any]:
    """nearby-live: resolve the location and preview which pharmacies would be called."""
    if body.location is None and not (body.area or "").strip():
        raise ApiError(400, "invalid_request", "Location required", "Send location or area.")
    return await manager_of(request).locate(body, live_code=live_code)


@router.get("/api/hunts/{hunt_id}")
async def get_hunt(hunt_id: str, request: Request, token: str | None = None) -> dict[str, Any]:
    """The full current state (same shape as the `hunt.snapshot` event data)."""
    return manager_of(request).get(hunt_id, token).snapshot()


@router.post("/api/hunts/{hunt_id}/cancel", status_code=202)
async def cancel_hunt(hunt_id: str, request: Request, token: str | None = None) -> dict[str, str]:
    await manager_of(request).cancel(hunt_id, token)
    return {"status": "cancelling"}


@router.get("/api/hunts/{hunt_id}/events")
async def hunt_events(
    hunt_id: str,
    request: Request,
    token: str | None = None,
    after: int | None = None,
) -> EventSourceResponse:
    """Server-Sent Events: a snapshot first, then every event; resumable with Last-Event-ID."""
    run = manager_of(request).get(hunt_id, token)
    resume_from = after
    header = request.headers.get("last-event-id", "").strip()
    if header.isdigit():
        resume_from = int(header)
    return EventSourceResponse(
        _stream(run, resume_from),
        ping=PING_SECONDS,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/share/{share_id}")
async def share(share_id: str, request: Request) -> dict[str, Any]:
    """Redacted replay of a finished hunt for the public share page."""
    return manager_of(request).share(share_id)


def frame(event: dict[str, Any]) -> dict[str, str]:
    """One SSE message: `id` is the event `seq`, `event` its type, `data` the envelope."""
    return {
        "id": str(event["seq"]),
        "event": str(event["type"]),
        "data": json.dumps(event, ensure_ascii=False, separators=(",", ":")),
    }


async def _stream(run: HuntRun, resume_from: int | None) -> AsyncIterator[dict[str, str]]:
    # Subscribe and read the log in one step (no await in between), so no event is missed or
    # repeated: everything after this instant arrives through the subscription queue.
    subscription = run.subscribe()
    already_finished = run.finished
    if resume_from is None:
        backlog = [run.snapshot_event(datetime.now(UTC))]
    else:
        backlog = run.events_after(resume_from)
    try:
        for event in backlog:
            yield frame(event)
        if already_finished:
            return
        while True:
            item = await subscription.queue.get()
            if item is None:
                return
            yield frame(item)
    finally:
        run.unsubscribe(subscription)
