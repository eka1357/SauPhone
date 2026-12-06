"""Catalogue intake: filler words, free-text names with a spelling chip, the Sarvam LLM assist.

The six cases from the request, then the assist's guarantees: it runs only when the rules found
no medicine, it may only return words the user said, and any failure falls back to the rules.
No network: the Sarvam call is faked with httpx.MockTransport or monkeypatched.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

import app.api.intake as intake_api
from app.core.intake_llm import SARVAM_CHAT_URL, assist_extract, parse_reply, validate_assist
from app.core.intake_rules import IntakeParser, RestrictedMedicineError
from app.core.playbook import load_playbook
from app.main import create_app
from app.services.live_request import resolve_live_request
from app.settings import REPO_ROOT, Settings

FILLERS = ["hello", "namaste", "నాకు", "mujhe", "please"]


@pytest.fixture(scope="module")
def parser() -> IntakeParser:
    return IntakeParser.from_playbook(load_playbook(REPO_ROOT / "playbooks"))


def _medicine(result: dict[str, Any]) -> dict[str, Any]:
    medicine: dict[str, Any] = result["request"]["medicine"]
    return medicine


# -- the six requested cases --------------------------------------------------------------------


def test_dolo_650_one_strip_named_ravi(parser: IntakeParser) -> None:
    result = parser.parse("Dolo 650 ek strip chahiye, naam Ravi")
    assert _medicine(result)["medicine_id"] == "dolo"
    assert _medicine(result)["strength"] == "650 mg"
    assert result["request"]["quantity"] == 1
    assert result["request"]["unit"] == "strip"
    assert result["request"]["requester_first_name"] == "Ravi"
    assert result["request"]["language"] == "hi-IN"
    assert result["medicine_source"] == "catalog"


def test_saridon_alone_is_a_catalogue_medicine(parser: IntakeParser) -> None:
    result = parser.parse("Saridon")
    assert _medicine(result)["medicine_id"] == "saridon"
    assert result["medicine_source"] == "catalog"
    assert result["clarify"]["field"] != "medicine"


def test_telugu_dolo_650_one_strip_named_ravi(parser: IntakeParser) -> None:
    result = parser.parse("Dolo 650 ఒక స్ట్రిప్ కావాలి, పేరు రవి")
    assert _medicine(result)["medicine_id"] == "dolo"
    assert _medicine(result)["strength"] == "650 mg"
    assert result["request"]["quantity"] == 1
    assert result["request"]["unit"] == "strip"
    assert result["request"]["requester_first_name"] == "రవి"
    assert result["request"]["language"] == "te-IN"


@pytest.mark.parametrize(
    "text",
    [
        "hello",
        *FILLERS[1:],
        "hello can you help me",
        "namaste ji, mujhe please",
        "నాకు ఒక మందు కావాలి",
    ],
)
def test_filler_words_alone_ask_which_medicine(parser: IntakeParser, text: str) -> None:
    result = parser.parse(text)
    assert _medicine(result)["medicine_id"] is None
    assert _medicine(result)["display"] is None
    assert result["medicine_source"] is None
    assert "medicine" in result["missing"]
    assert result["clarify"]["field"] == "medicine"
    assert result["request"]["requester_first_name"] is None


def test_unknown_xyzomab_20_mg_is_kept_as_said(parser: IntakeParser) -> None:
    result = parser.parse("Xyzomab 20 mg")
    assert _medicine(result)["medicine_id"] is None
    assert _medicine(result)["display"] == "Xyzomab"
    assert _medicine(result)["strength"] == "20 mg"
    assert result["request"]["unit"] == "strip"  # not said, so a strip
    assert result["medicine_source"] == "as_said"  # the page shows the spelling chip
    assert "medicine" not in result["missing"]


@pytest.mark.parametrize("text", ["hello, Xyzomab please", "namaste, mujhe Xyzomab chahiye"])
def test_fillers_around_an_unknown_name_are_not_part_of_it(parser: IntakeParser, text: str) -> None:
    result = parser.parse(text)
    assert _medicine(result)["display"] == "Xyzomab"
    assert result["medicine_source"] == "as_said"


@pytest.mark.parametrize("text", ["Restyl chahiye", "Alprax 0.5 do strip", "Rivotrill please"])
def test_a_restricted_drug_is_refused(parser: IntakeParser, text: str) -> None:
    with pytest.raises(RestrictedMedicineError):
        parser.parse(text)


def test_a_free_text_live_request_dials_with_the_name_as_said_and_a_strip() -> None:
    playbook = load_playbook(REPO_ROOT / "playbooks")
    resolved = resolve_live_request(
        {
            "medicine": {"medicine_id": None, "display": "Xyzomab", "strength": "20 mg"},
            "requester_first_name": "Ravi",
            "language": "en-IN",
        },
        playbook,
        require_area=False,
        units=frozenset(playbook.lexicon["units"]),
    )
    assert resolved["medicine"]["display"] == "Xyzomab"
    assert resolved["unit"] == "strip"
    assert resolved["quantity"] == 1


def test_a_near_spelling_of_a_restricted_name_is_refused_for_live_calls(
    parser: IntakeParser,
) -> None:
    playbook = load_playbook(REPO_ROOT / "playbooks")
    with pytest.raises(Exception) as caught:
        resolve_live_request(
            {
                "medicine": {"medicine_id": None, "display": "Rivotrill"},
                "requester_first_name": "Ravi",
                "language": "en-IN",
            },
            playbook,
            require_area=False,
            units=frozenset(playbook.lexicon["units"]),
            restricted_match=parser.restricted_match,
        )
    assert getattr(caught.value, "status", None) == 422


# -- the assist only keeps the user's own words -------------------------------------------------


def test_validate_assist_drops_anything_the_user_did_not_say() -> None:
    text = "mere papa ke liye vo pet dard wali Xyzomab 20 mg do pack, naam Ravi"
    raw = {
        "medicine": "Xyzomab",
        "strength": "20 mg",
        "quantity": 2,
        "unit": "box",
        "name": "Ravi",
        "area": "Banjara Hills",  # never said
        "extra": "ignored",
    }
    assert validate_assist(raw, text) == {
        "medicine": "Xyzomab",
        "strength": "20 mg",
        "quantity": 2,
        "unit": "box",
        "name": "Ravi",
    }


@pytest.mark.parametrize(
    "raw",
    [
        {"medicine": "Paracetamol"},  # a substitute the user never named
        {"medicine": "Dolo", "strength": "650 mg"},  # strength number never said
        {"quantity": 5},  # number never said
        {"quantity": True},
        {"unit": "crate"},
        {"medicine": "pet dard wali Xyzomab 20 mg"},  # too long to be a name
        [],
        "Xyzomab",
    ],
)
def test_validate_assist_rejects_invented_or_malformed_values(raw: Any) -> None:
    text = "pet dard wali Xyzomab 20 mg chahiye"
    kept = validate_assist(raw, text)
    assert "medicine" not in kept or kept["medicine"] == "Xyzomab"
    assert kept.get("medicine") != "Paracetamol"
    assert "quantity" not in kept and "unit" not in kept
    if isinstance(raw, dict) and raw.get("strength") == "650 mg":
        assert "strength" not in kept


def test_parse_reply_reads_fenced_json_and_rejects_prose() -> None:
    assert parse_reply('```json\n{"medicine": "Xyzomab"}\n```') == {"medicine": "Xyzomab"}
    assert parse_reply("Sorry, I cannot help with that.") is None
    assert parse_reply("{not json}") is None


def test_an_assist_filler_name_never_becomes_a_medicine(parser: IntakeParser) -> None:
    result = parser.parse("hello please", assist={"medicine": "hello", "name": "please"})
    assert _medicine(result)["display"] is None
    assert result["medicine_source"] is None
    assert result["request"]["requester_first_name"] is None


def test_an_assist_name_maps_to_the_catalogue_and_the_restricted_list(
    parser: IntakeParser,
) -> None:
    mapped = parser.parse("pet dard ke liye vo Saridon wali", assist={"medicine": "Saridon"})
    assert _medicine(mapped)["medicine_id"] == "saridon"
    with pytest.raises(RestrictedMedicineError):
        parser.parse("neend ke liye vo Restyl wali", assist={"medicine": "Restyl"})


async def test_assist_extract_sends_the_prompt_and_validates_the_reply() -> None:
    seen: dict[str, Any] = {}

    def reply(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("api-subscription-key")
        seen["body"] = json.loads(request.content)
        content = json.dumps({"medicine": "Xyzomab", "area": "Kukatpally", "quantity": 9})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        got = await assist_extract(
            "Xyzomab chahiye", api_key="k-test", model="m", prompt="P", client=client
        )
    assert got == {"medicine": "Xyzomab"}  # area and quantity were never said
    assert seen["url"] == SARVAM_CHAT_URL
    assert seen["key"] == "k-test"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "P"}
    assert seen["body"]["temperature"] == 0


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(500, json={"error": "down"}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, text="not json"),
    ],
)
async def test_assist_extract_failure_means_no_assist(reply: httpx.Response) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: reply)) as client:
        assert await assist_extract("x", api_key="k", model="m", prompt="P", client=client) == {}


async def test_assist_extract_without_a_key_makes_no_call() -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("no call without a key")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        assert await assist_extract("x", api_key=" ", model="m", prompt="P", client=client) == {}


# -- the API asks the LLM only when the rules found no medicine ----------------------------------


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "app_mode": "demo",
        "live_dial_enabled": False,
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        "allowlist_path": str(tmp_path / "missing_allowlist.csv"),
        "sarvam_api_key": "k-test",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    async def fake(text: str, **_kwargs: Any) -> dict[str, Any]:
        seen.append(text)
        return validate_assist({"medicine": "Zentoxa", "name": "Ravi"}, text)

    monkeypatch.setattr(intake_api, "assist_extract", fake)
    return seen


async def _client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    await app.state.hunts.shutdown()


async def _parse(settings: Settings, text: str) -> dict[str, Any]:
    async for http in _client(settings):
        response = await http.post("/api/intake/parse", json={"text": text})
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body
    raise AssertionError("no client")


async def test_api_skips_the_assist_when_the_rules_found_the_medicine(
    tmp_path: Path, calls: list[str]
) -> None:
    body = await _parse(_settings(tmp_path), "Dolo 650 ek strip chahiye, naam Ravi")
    assert body["medicine_source"] == "catalog"
    assert calls == []


async def test_api_uses_the_assist_when_the_rules_found_nothing(
    tmp_path: Path, calls: list[str]
) -> None:
    text = "mere papa ke liye vo Zentoxa wali goli lana, naam Ravi"  # too loose for the rules
    body = await _parse(_settings(tmp_path), text)
    assert calls == [text]
    assert _medicine(body)["medicine_id"] is None
    assert _medicine(body)["display"] == "Zentoxa"
    assert body["medicine_source"] == "llm"  # the page shows the spelling chip
    assert body["parser"] == "rules+llm"


async def test_api_assist_fills_a_name_only_from_the_users_words(
    tmp_path: Path, calls: list[str]
) -> None:
    body = await _parse(_settings(tmp_path), "hello please")
    assert calls == ["hello please"]
    assert _medicine(body)["display"] is None  # "Zentoxa" was never said
    assert body["medicine_source"] is None


async def test_api_never_asks_without_a_key_or_when_disabled(
    tmp_path: Path, calls: list[str]
) -> None:
    await _parse(_settings(tmp_path, sarvam_api_key=""), "hello please")
    await _parse(_settings(tmp_path, intake_llm_enabled=False), "hello please")
    assert calls == []
