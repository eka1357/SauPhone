"""The TTS voices are female: Hindi agent lines never use masculine first-person verb forms."""

from __future__ import annotations

import re
from dataclasses import replace

import yaml

from app.settings import REPO_ROOT
from app.voice.context import build_test_context
from app.voice.lines import consent_opening_for, consent_repeat_for

LINES = REPO_ROOT / "playbooks" / "medicine_hunt" / "lines.yaml"
# "<verb> रहा हूँ", "सकता हूँ", "करता हूँ", "चाहता हूँ", "गया हूँ": masculine, speaker is "मैं".
MASCULINE_FIRST_PERSON = re.compile(r"(रहा|सकता|ता|गया)\s+(हूँ|हूं)")


def test_hindi_agent_lines_use_feminine_first_person() -> None:
    agent = yaml.safe_load(LINES.read_text(encoding="utf-8"))["agent"]
    for key, by_lang in agent.items():
        text = by_lang.get("hi-IN", "")
        assert not MASCULINE_FIRST_PERSON.search(text), f"{key}: {text}"


def test_consent_lines_are_feminine() -> None:
    ctx = replace(build_test_context(language="hi-IN"), consent_required=True)
    opening = consent_opening_for(ctx)
    assert "कर रही हूँ" in opening and "पूछ सकती हूँ" in opening
    assert "पूछ सकती हूँ" in consent_repeat_for(ctx)
