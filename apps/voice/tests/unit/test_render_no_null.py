"""No spoken or shown line may print a missing value: never "null", "None" or a "{placeholder}"."""

from __future__ import annotations

import string
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.core.intake_rules import IntakeParser
from app.core.playbook import load_playbook
from app.core.render import Renderer, fill_template
from app.settings import REPO_ROOT

LINES_PATH = REPO_ROOT / "playbooks" / "medicine_hunt" / "lines.yaml"
FORBIDDEN = ("null", "None", "{", "}")


def _templates() -> list[tuple[str, str, str, str]]:
    lines: dict[str, Any] = yaml.safe_load(Path(LINES_PATH).read_text(encoding="utf-8"))
    found: list[tuple[str, str, str, str]] = []
    for section, block in lines.items():
        if not isinstance(block, dict):
            continue
        for key, variants in block.items():
            if not isinstance(variants, dict):
                continue
            for variant, text in variants.items():
                if isinstance(text, str):
                    found.append((section, key, variant, text))
    return found


def _clean(text: str) -> None:
    for word in FORBIDDEN:
        assert word not in text, text


def test_fill_template_drops_missing_values_and_keeps_full_lines_identical() -> None:
    assert fill_template("ఏ మందు కావాలి?", {}) == "ఏ మందు కావాలి?"
    assert fill_template("{a} or {b}?", {"a": "Crocin", "b": None}) == "Crocin or?"
    assert fill_template("Need {n} {unit}.", {"n": 2, "unit": ""}) == "Need 2."
    assert fill_template("Need {n} {unit}.", {"n": 2, "unit": "strips"}) == "Need 2 strips."
    assert fill_template("{x}", {"x": "None"}) == ""


@pytest.mark.parametrize(("section", "key", "variant", "text"), _templates())
def test_every_line_renders_without_null_none_or_braces(
    section: str, key: str, variant: str, text: str
) -> None:
    del section, key, variant
    names = {name for _, name, _, _ in string.Formatter().parse(text) if name}
    _clean(fill_template(text, {}))  # every variable missing
    _clean(fill_template(text, dict.fromkeys(names, None)))
    _clean(fill_template(text, dict.fromkeys(names, "None")))


@pytest.mark.parametrize("language", ["hi-IN", "te-IN", "en-IN"])
@pytest.mark.parametrize(
    "utterance",
    ["", "Cisplatin", "Carbo", "cisplatin 50 mg", "Ameerpet", "naam Ravi", "kuch bhi"],
)
def test_clarify_questions_never_show_null(language: str, utterance: str) -> None:
    parser = IntakeParser.from_playbook(load_playbook(REPO_ROOT / "playbooks"))
    result = parser.parse(utterance or "chahiye", language=language)
    clarify = result["clarify"]
    if clarify is None:
        return
    question = clarify["question"]
    _clean(str(question["text"]))
    if question["display"] is not None:
        _clean(str(question["display"]))
    assert question["text"].strip()


def test_spoken_display_is_none_not_text_for_telugu() -> None:
    """Telugu has no display variant: `display` is JSON null; the page skips it, never prints it."""
    renderer = Renderer(yaml.safe_load(Path(LINES_PATH).read_text(encoding="utf-8")))
    spoken = renderer.spoken("user", "ask_medicine", "te-IN", lambda _v: {})
    assert spoken == {"text": "ఏ మందు కావాలి?", "language": "te-IN", "display": None}


def test_ask_name_lines_work_without_assuming_holds() -> None:
    """P1-6: ask_name asks for a first name to give the shop in EN, HI and TE."""
    renderer = Renderer(yaml.safe_load(Path(LINES_PATH).read_text(encoding="utf-8")))
    en = renderer.spoken("user", "ask_name", "en-IN", lambda _v: {})
    hi = renderer.spoken("user", "ask_name", "hi-IN", lambda _v: {})
    te = renderer.spoken("user", "ask_name", "te-IN", lambda _v: {})
    assert en["text"] == "What first name should I give the shop?"
    assert hi["text"] == "दुकान वाले को आपका कौन सा नाम बताऊँ? पहला नाम काफ़ी है।"
    assert hi["display"] == "Dukaan wale ko aapka kaun sa naam bataaun? Pehla naam kaafi hai."
    assert te["text"] == "షాపు వాళ్లకు మీ పేరు ఏమని చెప్పాలి? ఇంటిపేరు అవసరం లేదు."


def test_not_found_summary_is_honest_with_real_counts_and_drops_next_batch_when_unavailable() -> (
    None
):
    """A2: never claim shops don't have stock when they did not answer; drop next-batch ask."""
    renderer = Renderer(yaml.safe_load(Path(LINES_PATH).read_text(encoding="utf-8")))
    counts = {"no_stock": 2, "no_answer": 5, "needs_check": 1}

    hi = renderer.not_found(8, "Gandhi Medical Hall", "hi-IN", counts=counts, can_call_more=False)
    assert "8 दुकानों से स्टॉक की पुष्टि नहीं मिली" in hi["text"]
    assert "नहीं मिला" not in hi["text"]
    assert "2 में स्टॉक नहीं" in hi["text"]
    assert "5 ने फ़ोन नहीं उठाया" in hi["text"]
    assert "1 की जाँच ज़रूरी" in hi["text"]
    assert "अगली" not in hi["text"]
    assert hi["display"] is not None
    assert "nahi mila" not in hi["display"]
    assert "2 mein stock nahi" in hi["display"]
    assert "5 ne phone nahi uthaya" in hi["display"]
    assert "Agli" not in hi["display"]

    en = renderer.not_found(8, "Gandhi Medical Hall", "en-IN", counts=counts, can_call_more=False)
    assert "Stock was not confirmed at 8 shops." in en["text"]
    assert "Not found in" not in en["text"]
    assert "2 no stock, 5 no answer, 1 needs check." in en["text"]
    assert "Shall I call" not in en["text"]

    te = renderer.not_found(8, None, "te-IN", counts={"no_answer": 3, "declined": 2})
    assert "8 షాపులలో స్టాక్ నిర్ధారణ కాలేదు." in te["text"]
    assert "దొరకలేదు" not in te["text"]
    assert "3 ఫోన్ ఎత్తలేదు, 2 నిరాకరించాయి." in te["text"]
    assert "ఇంకో" not in te["text"]

    with_more = renderer.not_found(8, None, "en-IN", counts=counts, can_call_more=True)
    assert "Shall I call more shops nearby?" in with_more["text"]
