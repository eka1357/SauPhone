"""Kannada (kn-IN) end to end: numbers, read-back lexicon, fixed lines, voice and prompt."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.numbers import number_words, parse_numbers
from app.core.transcript_evidence import transcript_evidence
from app.core.verify_rules import AFFIRMATIVE, NEGATIVE, decide, readback_affirmed
from app.settings import Settings
from app.voice.context import CallContext, render_call_prompt
from app.voice.lines import early_stop_for, goodbye_for, greeting_for

READBACK_KN = "Cisplatin 50 mg ಇಂಜೆಕ್ಷನ್, ಎರಡು ವಯಲ್‌ಗಳು, ಒಂದಕ್ಕೆ 450 ರೂಪಾಯಿ, Ravi ಹೆಸರಲ್ಲಿ. ಸರಿನಾ?"


def _kn_context() -> CallContext:
    return CallContext(
        shop_name="Sri Raghavendra Medicals",
        shop_area="Jayanagar",
        language="kn-IN",
        medicine_display="Cisplatin",
        strength="50 mg",
        form="injection",
        quantity=2,
        unit="vial",
        first_name="Ravi",
        needed_by_spoken="ನಾಳೆ",
    )


@pytest.mark.parametrize("reply", ["ಹೌದು", "ಓಕೆ", "ಹೌದು ಸರ್", "ಸರಿ", "ಆಯ್ತು", "houdu", "ಇದೆ"])
def test_kannada_yes_affirms_readback(reply: str) -> None:
    assert readback_affirmed(reply, parse_numbers(READBACK_KN))


@pytest.mark.parametrize("reply", ["ಇಲ್ಲ", "ಬೇಡ", "ನೋ", "ಹೌದು... ಇಲ್ಲ", "illa", "beda"])
def test_kannada_no_blocks_readback(reply: str) -> None:
    assert not readback_affirmed(reply, parse_numbers(READBACK_KN))


def test_kannada_yes_with_a_different_number_is_a_correction() -> None:
    assert not readback_affirmed("ಹೌದು, ಆದರೆ 500", parse_numbers(READBACK_KN))


def test_existing_devanagari_and_telugu_yes_no_are_kept() -> None:
    for word in ("यस", "ओके", "हाँ", "ఎస్", "ఓకే", "అవును"):
        assert word in AFFIRMATIVE
    for word in ("नो", "नहीं", "నో", "లేదు"):
        assert word in NEGATIVE


def test_kannada_numbers_parse_words_digits_and_each() -> None:
    assert parse_numbers(READBACK_KN) == [50, 2, 450]
    assert parse_numbers("ಎರಡು ವಯಲ್, ಒಂದಕ್ಕೆ ನಾಲ್ಕು ನೂರು ಐವತ್ತು") == [2, 450]
    assert parse_numbers("೪೫೦ ರೂಪಾಯಿ") == [450]
    assert parse_numbers("ಒಂದು ಸಾವಿರ ಎರಡು ನೂರು") == [1200]
    assert number_words(2, "kn-IN") == "ಎರಡು"


def _kn_captions(reply: str) -> list[dict[str, Any]]:
    return [
        {"speaker": "agent", "text": READBACK_KN},
        {"speaker": "shop", "text": reply},
    ]


def _hold_record() -> dict[str, Any]:
    return {
        "in_stock": "yes",
        "quantity_available": 2,
        "price_inr": 450,
        "hold_agreed": "yes",
        "hold_quantity": 2,
        "readback_text": READBACK_KN,
        "readback_confirmed": True,
    }


@pytest.mark.parametrize("reply", ["ಹೌದು", "ಓಕೆ"])
def test_kannada_affirmed_readback_can_confirm_inv3(reply: str) -> None:
    record, captions = _hold_record(), _kn_captions(reply)
    proof = transcript_evidence(record, captions)
    result = decide(record, captions, proof, verifier_provider="sarvam")
    assert result["decision"] == "confirmed"


def test_kannada_illa_keeps_the_call_out_of_green_inv3() -> None:
    result = decide(_hold_record(), _kn_captions("ಇಲ್ಲ"), None, verifier_provider="sarvam")
    assert result["decision"] == "needs_check"
    assert "readback_not_affirmed" in result["reasons"]


def test_kannada_fixed_lines_and_prompt_render() -> None:
    ctx = _kn_context()
    greeting = greeting_for(ctx)
    assert "AI" in greeting
    assert "Cisplatin 50 mg ಇಂಜೆಕ್ಷನ್" in greeting
    assert "ಎರಡು ವಯಲ್‌ಗಳು" in greeting
    assert goodbye_for(ctx)
    assert early_stop_for(ctx)
    prompt = render_call_prompt(ctx)
    assert "Kannada (kn-IN)" in prompt


def test_kannada_tts_voice_setting() -> None:
    settings = Settings(_env_file=None, sarvam_tts_voice_kn="kn_voice_id")  # type: ignore[call-arg]
    assert settings.tts_voice_for("kn-IN") == "kn_voice_id"
    empty = Settings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="SARVAM_TTS_VOICE_KN"):
        empty.tts_voice_for("kn-IN")


def test_kannada_pipeline_language_enum() -> None:
    from pipecat.transcriptions.language import Language

    from app.voice.pipeline import _language_enum

    assert _language_enum("kn-IN") == Language.KN_IN
