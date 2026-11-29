"""Demo shops of a scenario (public view, never a phone number)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.api.errors import ApiError
from app.core.playbook import Playbook

router = APIRouter(tags=["shops"])


@router.get("/api/shops")
async def list_shops(request: Request, scenario: str = "found") -> dict[str, Any]:
    playbook: Playbook | None = getattr(request.app.state, "playbook", None)
    if playbook is None:
        raise ApiError(503, "internal", "Playbook unavailable", "The playbook failed to load.")
    data = playbook.scenarios.get(scenario)
    if data is None:
        raise ApiError(404, "not_found", "Unknown demo scenario", scenario)
    shops = [playbook.public_shop(call["shop_id"]) for call in data["calls"]]
    return {"scenario": scenario, "shops": shops}
