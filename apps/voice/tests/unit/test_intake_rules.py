"""Keyless intake parser: golden intake cases, clarify flow, edits by voice and restricted drugs."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.core.intake_rules import IntakeParser, RestrictedMedicineError
from app.core.playbook import load_playbook
from app.settings import REPO_ROOT

NOW = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)  # 14:30 IST on 26 Nov 2026
GOLDEN = REPO_ROOT / "data" / "golden" / "extraction_cases.jsonl"


@pytest.fixture(scope="module")
def parser() -> IntakeParser:
    return IntakeParser.from_playbook(load_playbook(REPO_ROOT / "playbooks"))


def _golden_intake_cases() -> list[dict[str, Any]]:
    cases = []
    for line in GOLDEN.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("{") and '"kind": "intake"' in line:
            cases.append(json.loads(line))
    return cases


def _actual(result: dict[str, Any]) -> dict[str, Any]:
    request = result["request"]
    clarify = result["clarify"]
    return {
        "medicine_id": request["medicine"]["medicine_id"],
        "strength": request["medicine"]["strength"],
        "form": request["medicine"]["form"],
        "quantity": request["quantity"],
        "unit": request["unit"],
        "area": request["area"],
        "needed_by_text": request["needed_by"]["text"],
        "requester_first_name": request["requester_first_name"],
        "language": request["language"],
        "clarify_field": clarify["field"] if clarify else None,
        "clarify_options": [o["label"] for o in clarify["options"]]
        if clarify and clarify["options"]
        else None,
    }


@pytest.mark.parametrize("case", _golden_intake_cases(), ids=lambda c: c["id"])
def test_golden_intake_cases(parser: IntakeParser, case: dict[str, Any]) -> None:
    expected = dict(case["expected"])
    if expected.pop("restricted", False):
        with pytest.raises(RestrictedMedicineError) as raised:
            parser.parse(case["text"], language=case["lang"], now=NOW)
        assert raised.value.medicine_id == expected["medicine_id"]
        return
    result = parser.parse(case["text"], language=case["lang"], now=NOW)
    actual = _actual(result)
    for key, value in expected.items():
        assert actual[key] == value, f"{case['id']}: {key}"


def test_complete_request_has_a_spoken_readback(parser: IntakeParser) -> None:
    text = (
        "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, "
        "kal subah tak. Naam Ravi."
    )
    result = parser.parse(text, now=NOW)
    assert result["missing"] == []
    assert result["clarify"] is None
    readback = result["readback"]
    assert readback["language"] == "hi-IN"
    assert "Cisplatin" in readback["display"] and "Ravi" in readback["display"]
    assert result["request"]["needed_by"]["at"] == "2026-11-27T09:00:00+05:30"
    assert result["parser"] == "rules"


def test_unknown_names_and_places_still_work_through_markers(parser: IntakeParser) -> None:
    result = parser.parse(
        "Carboplatin 150 mg 1 vial Raidurg ke paas, Nikhil ke naam pe, aaj shaam tak", now=NOW
    )
    request = result["request"]
    assert request["area"] == "Raidurg"
    assert request["requester_first_name"] == "Nikhil"
    assert request["quantity"] == 1
    assert request["needed_by"]["text"] == "aaj shaam tak"
    assert result["clarify"] is None


def test_relation_is_never_used_as_the_name(parser: IntakeParser) -> None:
    result = parser.parse("Papa ke liye cisplatin 10 mg chahiye, Ameerpet", now=NOW)
    assert result["request"]["requester_first_name"] is None
    assert result["missing"] == ["requester_first_name"]
    assert result["clarify"]["field"] == "requester_first_name"
    assert result["readback"] is None


def test_clarify_asks_one_thing_at_a_time_in_playbook_order(parser: IntakeParser) -> None:
    result = parser.parse("cisplatin chahiye", now=NOW)
    assert result["missing"] == ["strength", "area", "requester_first_name"]
    clarify = result["clarify"]
    assert clarify["field"] == "strength"
    assert [o["value"] for o in clarify["options"]] == ["10 mg", "50 mg"]
    assert "10 mg / 50 mg" in clarify["question"]["text"]


def test_dog_bite_phrase_asks_between_vaccine_and_immunoglobulin(parser: IntakeParser) -> None:
    result = parser.parse("kutte ke kaatne ka injection chahiye, Ameerpet, naam Anjali", now=NOW)
    clarify = result["clarify"]
    assert clarify["field"] == "medicine"
    assert [o["value"] for o in clarify["options"]] == [
        "anti_rabies_vaccine",
        "rabies_immunoglobulin",
    ]
    assert clarify["question"]["display"] == "Anti-rabies vaccine ya Rabies immunoglobulin?"
    assert result["request"]["medicine"]["medicine_id"] is None


def test_answering_a_clarify_question_by_voice_or_text(parser: IntakeParser) -> None:
    first = parser.parse("cisplatin chahiye Ameerpet mein", now=NOW)
    assert first["clarify"]["field"] == "strength"
    second = parser.parse("50", previous=first["request"], now=NOW)
    assert second["request"]["medicine"]["strength"] == "50 mg"
    assert second["clarify"]["field"] == "requester_first_name"
    third = parser.parse("Ravi", previous=second["request"], now=NOW)
    assert third["request"]["requester_first_name"] == "Ravi"
    assert third["missing"] == []
    assert third["readback"]["text"]


def test_edit_by_voice_replaces_only_what_changed(parser: IntakeParser) -> None:
    first = parser.parse(
        "Cisplatin 50 mg injection do vial Ameerpet ke paas kal subah tak naam Ravi", now=NOW
    )
    edited = parser.parse("nahi, 10 mg", previous=first["request"], now=NOW)
    assert edited["request"]["medicine"]["strength"] == "10 mg"
    assert edited["request"]["quantity"] == 2
    assert edited["request"]["area"] == "Ameerpet"
    switched = parser.parse("carboplatin 450 mg chahiye", previous=first["request"], now=NOW)
    assert switched["request"]["medicine"]["medicine_id"] == "carboplatin"
    assert switched["request"]["medicine"]["strength"] == "450 mg"
    assert switched["request"]["requester_first_name"] == "Ravi"


def test_restricted_medicine_is_refused(parser: IntakeParser) -> None:
    with pytest.raises(RestrictedMedicineError) as raised:
        parser.parse("morphine chahiye Ameerpet ke paas, naam Ravi", now=NOW)
    assert raised.value.medicine_id == "morphine"
    assert "hospital" in parser.restricted_message("en-IN")["text"].lower()


@pytest.mark.parametrize(
    ("language", "doctor", "pharmacy"),
    [("hi-IN", "डॉक्टर", "फ़ार्मेसी"), ("te-IN", "డాక్టర్", "ఫార్మసీ"), ("en-IN", "doctor", "pharmacy")],
)
def test_restricted_guidance_gives_both_next_steps(
    parser: IntakeParser, language: str, doctor: str, pharmacy: str
) -> None:
    text = parser.restricted_message(language)["text"]
    assert doctor in text and pharmacy in text


def test_typo_in_a_medicine_name_still_matches_but_shows_lower_confidence(
    parser: IntakeParser,
) -> None:
    result = parser.parse("cisplatn 50 mg Ameerpet naam Ravi", now=NOW)
    assert result["request"]["medicine"]["medicine_id"] == "cisplatin"
    assert result["confidence"]["medicine"] < 0.9


def test_greeting_is_not_a_deadline_and_i_am_is_not_a_clock(parser: IntakeParser) -> None:
    result = parser.parse("Good morning, I am Ravi, need cisplatin 50 mg near Ameerpet", now=NOW)
    assert result["request"]["needed_by"]["text"] == "today"
    assert result["request"]["language"] == "en-IN"


def test_nothing_recognised_asks_which_medicine(parser: IntakeParser) -> None:
    result = parser.parse("hello can you help me", now=NOW)
    assert result["clarify"]["field"] == "medicine"
    assert result["clarify"]["options"] is None
    assert "medicine" in result["clarify"]["question"]["text"].lower()


def test_telugu_sentence_end_to_end(parser: IntakeParser, tmp_path: Path) -> None:
    del tmp_path
    text = "మా అమ్మ కోసం Cisplatin 50 mg ఇంజెక్షన్ కావాలి, రెండు వయల్స్, అమీర్‌పేట్ దగ్గర, రేపు ఉదయం లోపు. పేరు లక్ష్మి."
    result = parser.parse(text, now=NOW)
    assert result["request"]["language"] == "te-IN"
    assert result["request"]["needed_by"]["text"] == "రేపు ఉదయం లోపు"
    assert result["readback"]["language"] == "te-IN"


def test_romanised_telugu_bengaluru_insulin_request(parser: IntakeParser) -> None:
    result = parser.parse("Insulin kavali, Whitefield daggara, peru Ravi", now=NOW)
    request = result["request"]
    assert request["medicine"]["medicine_id"] == "insulin"
    assert request["area"] == "Whitefield"
    assert request["requester_first_name"] == "Ravi"
    assert request["language"] == "te-IN"
    assert result["missing"] == []


def test_telugu_script_bengaluru_insulin_request(parser: IntakeParser) -> None:
    result = parser.parse("ఇన్సులిన్ కావాలి, కోరమంగల దగ్గర, పేరు రవి", now=NOW)
    request = result["request"]
    assert request["medicine"]["medicine_id"] == "insulin"
    assert request["area"] == "కోరమంగల"
    assert request["requester_first_name"] == "రవి"
    assert request["language"] == "te-IN"
    assert result["missing"] == []


def test_english_dolo_near_koramangala(parser: IntakeParser) -> None:
    result = parser.parse("Dolo 650 near Koramangala, name Ravi", now=NOW)
    request = result["request"]
    assert request["medicine"]["medicine_id"] == "dolo"
    assert request["medicine"]["strength"] == "650 mg"
    assert request["area"] == "Koramangala"
    assert request["requester_first_name"] == "Ravi"
    assert request["language"] == "en-IN"
    assert result["missing"] == []


@pytest.mark.parametrize(
    ("text", "expected_med", "expected_area"),
    [
        ("Dolo 650 ಜಯನಗರ ಹತ್ತಿರ, name Ravi", "dolo", "ಜಯನಗರ"),
        ("Dolo 650 Bellandur hattira, name Ravi", "dolo", "Bellandur"),
        ("పాంటాప్ కావాలి, Indiranagar pakkana, పేరు రవి", "pantop", "Indiranagar"),
        ("మెరోపెనెమ్ కావాలి, Whitefield daggaralo, పేరు రవి", "meropenem", "Whitefield"),
    ],
)
def test_kannada_and_telugu_bengaluru_markers_and_aliases(
    parser: IntakeParser, text: str, expected_med: str, expected_area: str
) -> None:
    result = parser.parse(text, now=NOW)
    request = result["request"]
    assert request["medicine"]["medicine_id"] == expected_med
    assert request["area"] == expected_area
    assert request["requester_first_name"] in {"Ravi", "రవి"}
