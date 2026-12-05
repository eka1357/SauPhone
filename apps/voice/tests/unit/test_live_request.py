"""CODEXSU P0: live (nearby and hybrid) hunts never inherit demo scenario defaults.

The request is resolved from the user's words and the reviewed catalogue at creation; an incomplete
or inconsistent request is refused before any dial.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.errors import ApiError
from app.core.playbook import Playbook, load_playbook
from app.main import create_app
from app.services.hunts import HuntManager
from app.services.live_request import resolve_live_request
from app.settings import REPO_ROOT
from tests.unit.test_live_hybrid import OPEN_WINDOW_IST, _FakeProvider, _live_settings

UNITS = frozenset({"vial", "strip", "tablet", "bottle", "dose", "box"})


@pytest.fixture(scope="module")
def playbook() -> Iterator[Playbook]:
    yield load_playbook(REPO_ROOT / "playbooks")


def _raw(**changes: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "medicine": {"query": "carboplatin", "medicine_id": "carboplatin", "display": "x",
                     "strength": None, "form": None},
        "quantity": 3,
        "unit": None,
        "area": "Kukatpally",
        "needed_by": None,
        "requester_first_name": "Sita",
        "language": "te-IN",
    }  # fmt: skip
    raw.update(changes)
    return raw


def _resolve(playbook: Playbook, raw: Any, *, area: bool = True) -> dict[str, Any]:
    return resolve_live_request(raw, playbook, require_area=area, units=UNITS)


def test_identity_display_and_unit_come_from_the_catalogue_not_the_scenario(
    playbook: Playbook,
) -> None:
    out = _resolve(playbook, _raw())
    demo = playbook.scenarios["found"]["request"]
    medicine = out["medicine"]
    assert medicine["medicine_id"] == "carboplatin"
    assert medicine["display"] == playbook.medicines["carboplatin"]["display"]  # not "x"
    assert out["unit"] == playbook.medicines["carboplatin"]["units"][0]
    assert out["quantity"] == 3 and out["requester_first_name"] == "Sita"
    assert out["area"] == "Kukatpally" and out["needed_by"] is None
    # Nothing leaks from the demo scenario (Cisplatin, Ravi, Ameerpet, kal subah 9 baje tak).
    for field in ("requester_first_name", "area", "needed_by"):
        assert out[field] != demo[field]
    assert medicine["medicine_id"] != demo["medicine"]["medicine_id"]


def test_missing_quantity_is_one_not_the_demo_two(playbook: Playbook) -> None:
    raw = _raw()
    del raw["quantity"]
    assert _resolve(playbook, raw)["quantity"] == 1


def test_strength_is_matched_to_the_catalogue(playbook: Playbook) -> None:
    raw = _raw(medicine={"query": "cisplatin 50mg", "medicine_id": "cisplatin",
                         "display": "Cisplatin", "strength": "50MG", "form": None})  # fmt: skip
    out = _resolve(playbook, raw)
    assert out["medicine"]["strength"] == "50 mg"
    assert out["medicine"]["form"] == "injection"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"medicine": None}, "medicine"),
        ({"medicine": {"query": "", "display": "", "medicine_id": None}}, "medicine"),
        ({"medicine": {"query": "x", "display": "x", "medicine_id": "no_such_medicine"}},
         "catalogue"),
        ({"medicine": {"query": "cisplatin 5000 mg", "medicine_id": "cisplatin",
                       "display": "Cisplatin", "strength": "5000 mg"}}, "strength"),
        ({"medicine": {"query": "cisplatin", "medicine_id": "cisplatin", "display": "Cisplatin",
                       "form": "syrup"}}, "syrup"),
        ({"requester_first_name": None}, "first name"),
        ({"requester_first_name": "  "}, "first name"),
        ({"language": "fr-FR"}, "language"),
        ({"quantity": 0}, "Quantity"),
        ({"quantity": 99}, "Quantity"),
        ({"quantity": "2"}, "Quantity"),
        ({"unit": "crate"}, "unit"),
        ({"area": None}, "area"),
    ],
)  # fmt: skip
def test_incomplete_or_inconsistent_requests_are_refused(
    playbook: Playbook, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(ApiError) as caught:
        _resolve(playbook, _raw(**change))
    assert caught.value.status == 400 and caught.value.code == "invalid_request"
    assert message in caught.value.detail


def test_nearby_does_not_need_an_area(playbook: Playbook) -> None:
    assert _resolve(playbook, _raw(area=None), area=False)["area"] is None


def test_no_request_at_all_is_refused(playbook: Playbook) -> None:
    with pytest.raises(ApiError):
        _resolve(playbook, None)


def test_a_restricted_medicine_is_refused_by_id_and_by_name(playbook: Playbook) -> None:
    restricted = next(i for i, e in playbook.medicines.items() if e.get("restricted"))
    entry = playbook.medicines[restricted]
    by_id = _raw(medicine={"query": "x", "medicine_id": restricted, "display": "x"})
    by_name = _raw(medicine={"query": f"{entry['display']} 2 strips", "medicine_id": None,
                             "display": entry["display"]})  # fmt: skip
    for raw in (by_id, by_name):
        with pytest.raises(ApiError) as caught:
            _resolve(playbook, raw)
        assert caught.value.status == 422 and caught.value.code == "restricted_medicine"


def test_a_name_not_in_the_catalogue_is_kept_as_said(playbook: Playbook) -> None:
    raw = _raw(medicine={"query": "xyzomab 20 mg", "medicine_id": None, "display": "Xyzomab",
                         "strength": "20 mg", "form": None})  # fmt: skip
    out = _resolve(playbook, raw)
    assert out["medicine"] == {"query": "xyzomab 20 mg", "medicine_id": None,
                               "display": "Xyzomab", "strength": "20 mg", "form": None}  # fmt: skip
    assert out["unit"] == "strip"


async def test_an_incomplete_hybrid_request_is_refused_before_any_dial(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    app = create_app(settings)
    provider = _FakeProvider()
    app.state.hunts = HuntManager(
        settings,
        app.state.playbook,
        provider_factory=lambda _s: provider,  # type: ignore[arg-type,return-value]
        now_fn=lambda: OPEN_WINDOW_IST,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        # No request: formerly the demo's Cisplatin for "Ravi" near Ameerpet was dialled.
        bare = await http.post("/api/hunts", json={"mode": "live", "scenario": "found"})
        no_name = await http.post(
            "/api/hunts",
            json={"mode": "live", "scenario": "found",
                  "request": _raw(requester_first_name=None, medicine={
                      "query": "cisplatin", "medicine_id": "cisplatin", "display": "Cisplatin"})},
        )  # fmt: skip
    assert bare.status_code == no_name.status_code == 400
    assert bare.json()["code"] == "invalid_request"
    assert provider.placed == []
    await app.state.hunts.shutdown()
