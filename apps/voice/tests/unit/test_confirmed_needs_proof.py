"""INV-3 / FR-VE-2: a hold is CONFIRMED only with non-empty, speaker-matched transcript evidence.

CODEXSU section 5, P0 "Green without the specified proof": a two-vial, 420 rupee read-back
followed by "Yes" used to return `confirmed` with `evidence=[]` and no verifier.
"""

from __future__ import annotations

from typing import Any

from app.core.transcript_evidence import transcript_evidence
from app.core.verify_rules import DECISION_CONFIRMED, DECISION_NEEDS_CHECK, decide

READBACK = (
    "To Cisplatin 50 mg, 2 vials, 420 rupees each, in Ananya's name, until 9 tomorrow. Correct?"
)


def _record(**changes: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "in_stock": "yes",
        "quantity_available": 2,
        "price_inr": 420,
        "hold_agreed": "yes",
        "hold_quantity": 2,
        "readback_text": READBACK,
        "readback_confirmed": True,
    }
    record.update(changes)
    return record


def _captions(*after: tuple[str, str]) -> list[dict[str, Any]]:
    turns = [("agent", "Namaste, I am an AI assistant."), ("agent", READBACK), *after]
    return [{"speaker": speaker, "text": text} for speaker, text in turns]


def test_the_codexsu_case_absent_verifier_and_no_evidence_is_not_green() -> None:
    result = decide(_record(), _captions(("shop", "Yes")), None, verifier_provider="none")
    assert result["decision"] == DECISION_NEEDS_CHECK
    assert "evidence_missing" in result["reasons"]


def test_a_verifier_that_agrees_but_quotes_nothing_is_not_green() -> None:
    verifier = {"agrees": True, "evidence": []}
    result = decide(_record(), _captions(("shop", "Yes")), verifier, verifier_provider="sarvam")
    assert result["decision"] == DECISION_NEEDS_CHECK
    assert "evidence_missing" in result["reasons"]


def test_the_same_call_with_transcript_proof_is_green() -> None:
    captions = _captions(("shop", "Yes, correct."))
    proof = transcript_evidence(_record(), captions)
    assert proof is not None and proof["evidence"]
    result = decide(_record(), captions, proof, verifier_provider="none")
    assert result["decision"] == DECISION_CONFIRMED


def test_absent_price_is_not_green() -> None:
    readback = "To Cisplatin 50 mg, 2 vials, in Ananya's name. Correct?"
    record = _record(price_inr=None, readback_text=readback)
    captions = [{"speaker": "agent", "text": readback}, {"speaker": "shop", "text": "Yes"}]
    quote = {"agrees": True, "evidence": [{"field": "in_stock", "speaker": "shop", "quote": "Yes"}]}
    result = decide(record, captions, quote, verifier_provider="sarvam")
    assert result["decision"] == DECISION_NEEDS_CHECK
    assert "price_missing" in result["reasons"]
    assert transcript_evidence(record, captions) is None


def test_a_yes_to_an_intervening_question_does_not_confirm_the_readback() -> None:
    captions = _captions(("agent", "Do you also have it in 100 mg?"), ("shop", "Yes"))
    # Even a verifier quoting the shop's "Yes" cannot make it an answer to the read-back.
    quote = {"agrees": True, "evidence": [{"field": "in_stock", "speaker": "shop", "quote": "Yes"}]}
    result = decide(_record(), captions, quote, verifier_provider="sarvam")
    assert result["decision"] == DECISION_NEEDS_CHECK
    assert "readback_not_affirmed" in result["reasons"]
    assert transcript_evidence(_record(), captions) is None


def test_a_quote_said_by_the_agent_cannot_stand_in_for_the_shop() -> None:
    captions = _captions(("shop", "Haan ji"))
    # "Correct?" exists only in the agent's line; citing it as the shop's words fails.
    wrong = {
        "agrees": True,
        "evidence": [{"field": "hold", "speaker": "shop", "quote": "Correct?"}],
    }
    assert decide(_record(), captions, wrong, verifier_provider="sarvam")["decision"] == (
        DECISION_NEEDS_CHECK
    )
    # Agent quotes only (true, but not the shop's words) are not proof of a hold either.
    agent_only = {
        "agrees": True,
        "evidence": [{"field": "readback", "speaker": "agent", "quote": "Correct?"}],
    }
    assert decide(_record(), captions, agent_only, verifier_provider="sarvam")["decision"] == (
        DECISION_NEEDS_CHECK
    )
    # A quote with no speaker is not speaker-matched.
    anonymous = {"agrees": True, "evidence": [{"field": "hold", "quote": "Haan ji"}]}
    assert decide(_record(), captions, anonymous, verifier_provider="sarvam")["decision"] == (
        DECISION_NEEDS_CHECK
    )


def test_a_disagreeing_verifier_still_blocks_with_transcript_proof() -> None:
    captions = _captions(("shop", "Yes, correct."))
    proof = transcript_evidence(_record(), captions)
    assert proof is not None
    blocked = {**proof, "agrees": False}
    result = decide(_record(), captions, blocked, verifier_provider="sarvam")
    assert result["decision"] == DECISION_NEEDS_CHECK
    assert "verifier_disagrees" in result["reasons"]


def test_the_hybrid_hunt_uses_transcript_evidence() -> None:
    """The live tile in a hybrid hunt has no verifier model: its proof must come from its words."""
    import inspect

    from app.services import hunts

    source = inspect.getsource(hunts.build_hybrid_run)
    assert "use_transcript_evidence=True" in source


def test_transcript_evidence_returns_server_matched_readback_pair() -> None:
    """P0-2: transcript_evidence returns both readback (agent) and readback_reply (shop),
    and returns None when no read-back was spoken (City Chemist case)."""
    captions = _captions(("shop", "Yes, correct."))
    proof = transcript_evidence(_record(), captions)
    assert proof is not None
    fields = {(item["field"], item["speaker"]): item["quote"] for item in proof["evidence"]}
    assert fields[("readback", "agent")] == READBACK
    assert fields[("readback_reply", "shop")] == "Yes, correct."

    # City Chemist case: no read-back was spoken, only an early uncertain shop turn.
    city_captions = [
        {"speaker": "agent", "text": "Do you have Rabies immunoglobulin?"},
        {"speaker": "shop", "text": "Haan hai shayad... kitne..."},
    ]
    city_record = {"in_stock": "yes", "hold_agreed": "unknown", "readback_confirmed": False}
    assert transcript_evidence(city_record, city_captions) is None


def test_spoken_price_says_unit_price_not_confirmed_when_basis_missing() -> None:
    """P0-2: Sarvam omits price_basis; never speak 'each' unless price_basis is 'per_unit'."""
    from app.core.playbook import load_playbook
    from app.core.render import Renderer
    from app.settings import REPO_ROOT

    renderer = Renderer(load_playbook(REPO_ROOT / "playbooks").lines)
    shop = {"name": "Sai Medicals", "address": "Ameerpet"}
    per_unit = renderer.available_reserve(
        shop, {"price_inr": 420, "price_basis": "per_unit"}, "en-IN"
    )
    assert "420 rupees each" in per_unit["text"]

    missing_basis = renderer.available_reserve(
        shop, {"price_inr": 420, "price_basis": None}, "en-IN"
    )
    assert "each" not in missing_basis["text"].lower()
    assert "unit price not confirmed" in missing_basis["text"].lower()

    missing_hi = renderer.available_reserve(shop, {"price_inr": 420}, "hi-IN")
    assert "रुपये एक" not in missing_hi["text"]
    assert "unit price not confirmed" in (missing_hi["display"] or "").lower()

    req = {"needed_by": {"text": "tomorrow 9 am"}}
    found_missing = renderer.found(
        req,
        shop,
        {"hold_quantity": 2, "unit": "vial", "price_inr": 420, "price_basis": None},
        "en-IN",
    )
    assert "each" not in found_missing["text"].lower()
    assert "unit price not confirmed" in found_missing["text"].lower()
