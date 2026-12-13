"""Hosted call failures on the hunt clock. No provider or network connections."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.clock import VirtualClock
from app.core.dial_guard import DialDecision, ShopRecord
from app.core.hunt import CallState, HuntRun
from app.core.orchestrator import HuntOrchestrator
from app.core.playbook import load_playbook
from app.core.states import CALL_NO_ANSWER, END_NO_ANSWER
from app.settings import REPO_ROOT, Settings
from app.workers.sarvam import SarvamCallWorker, clear_sarvam_workers, get_sarvam_worker

BOOK = load_playbook(REPO_ROOT / "playbooks")
REQUEST = BOOK.scenarios["found"]["request"]
NOW = datetime(2026, 12, 13, 6, tzinfo=UTC)


def _answer(*, medicine: str = "Cisplatin", consent: bool = True) -> dict[str, Any]:
    readback = f"{medicine} 50 mg, 2 vials at 420 rupees each, correct?"
    return {
        "status": "connected",
        "final_agent_variables": {
            "consent_given": consent,
            "in_stock": True,
            "quantity_available": 2,
            "price_inr": 420,
            "price_basis": "per_unit",
            "readback_text": readback,
            "readback_confirmed": True,
        },
        "interaction_transcript": [
            {"role": "agent", "en_text": readback},
            {"role": "user", "en_text": "Yes, correct."},
        ],
    }


class HostedRun:
    def __init__(self, count: int = 1, *, timeout: int = 150, language: str = "en-IN"):
        self.clock = VirtualClock(NOW)
        self.run = HuntRun(
            id="hunt",
            view_token_hash="",
            share_id="",
            playbook=BOOK.id,
            mode="live",
            scenario=None,
            request={**REQUEST, "language": language},
            requested_quantity=2,
            created_at=NOW,
        )
        self.hooks = HuntOrchestrator(
            self.run,
            clock=self.clock,
            playbook=BOOK,
            verifier_provider="none",
            hunt_max_duration_s=300,
            use_transcript_evidence=True,
            stop_on_available=True,
        )
        self.released = Mock()
        self.outcomes = Mock()
        self.provider = Mock()
        self.provider.place_call = AsyncMock(return_value="attempt")
        self.workers = []
        for index in range(count):
            shop = BOOK.public_shop(BOOK.scenarios["found"]["calls"][index]["shop_id"])
            shop["is_demo"] = False
            call = CallState(str(index), index + 1, shop, "live", language)
            self.run.calls.append(call)
            worker = SarvamCallWorker(
                call_id=call.id,
                hunt_id=self.run.id,
                shop=Mock(spec=ShopRecord, phone_e164=""),
                display_shop_name=shop["name"],
                language=language,
                request=self.run.request,
                settings=Settings(_env_file=None, call_result_timeout_s=timeout),
                hooks=self.hooks,
                interrupt=call.interrupt,
                clock=self.clock,
                provider=self.provider,
                allow_holds=False,
                pre_dial=AsyncMock(return_value=DialDecision(True, "test")),
                on_finished=self.released,
                on_outcome=self.outcomes,
            )
            self.workers.append(worker)


@pytest.fixture(autouse=True)
def _clear_workers() -> None:
    clear_sarvam_workers()


async def test_timeout_runs_from_placement_not_queue_or_talking() -> None:
    assert Settings(_env_file=None).call_result_timeout_s == 150
    case = HostedRun()

    async def delayed(_: Any) -> str:
        await case.clock.sleep_until(9000)
        return "late"

    case.provider.place_call.side_effect = delayed
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle(limit_ms=158999)
    call = case.run.calls[0]
    assert call.status == "talking"
    await case.clock.run_until_idle()
    assert case.run.finished and case.run.status == "exhausted"
    assert (call.status, call.end_reason) == ("no_result", "timeout")
    assert call.ended_at and call.dialed_at
    assert (call.ended_at - call.dialed_at).total_seconds() == 150
    assert not call.result and not case.run.winner_call_id
    assert case.run.summary and "1" in case.run.summary["spoken"]["text"]
    assert case.run.held_quantity == 0
    case.released.assert_called_once()


async def test_shorter_than_talking_estimate_and_late_evidence_only() -> None:
    case = HostedRun(timeout=2)
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle()
    call = case.run.calls[0]
    assert call.status == "no_result" and call.answered_at is None
    assert call.ended_at and (call.ended_at - NOW).total_seconds() == 2
    worker = get_sarvam_worker(call.id)
    assert worker and worker.attempt_id == "attempt"
    before = case.run.snapshot()
    await worker.on_webhook(_answer())
    assert case.run.snapshot() == before
    assert case.run.events[-1]["type"] == "notify.updated"
    evidence = case.run.late_evidence[call.id]
    assert evidence["record"]["price_inr"] == 420
    assert evidence["captions"][-1]["text"] == "Yes, correct."
    assert get_sarvam_worker(call.id) is None
    case.released.assert_called_once()


@pytest.mark.parametrize(
    ("payload", "outcome"),
    [
        (_answer(), "available"),
        (_answer(medicine="Carboplatin"), "needs_check"),
        ({"status": "busy"}, "no_answer"),
        ({"status": "failed"}, "failed"),
    ],
)
async def test_late_result_during_open_hunt_uses_normal_verification(
    payload: dict[str, Any], outcome: str
) -> None:
    case = HostedRun(2, timeout=8)
    await case.hooks.start(case.workers[:1])  # second shop still queued
    await case.clock.run_until_idle(limit_ms=9000)
    first, second = case.run.calls
    assert first.status == "no_result" and not case.run.terminal
    worker = get_sarvam_worker(first.id)
    assert worker
    await worker.on_webhook(payload)
    assert first.status == outcome
    if outcome == "available":
        assert case.run.winner_call_id == first.id and second.status == "stopped"
    else:
        assert not case.run.terminal
        await case.hooks.end(second.id, END_NO_ANSWER, status=CALL_NO_ANSWER)
    await case.clock.run_until_idle()
    assert case.run.finished and not case.run.late_evidence
    assert case.run.status == ("found" if outcome == "available" else "exhausted")
    case.released.assert_called_once()


async def test_late_decline_still_opts_out_and_discards_stock() -> None:
    case = HostedRun()
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle()
    worker = get_sarvam_worker("0")
    assert worker
    await worker.on_webhook(_answer(consent=False))
    case.outcomes.assert_called_once_with("declined")
    assert case.run.late_evidence["0"]["record"] is None
    assert not case.run.late_evidence["0"]["captions"]
    assert case.run.calls[0].status == "no_result"


async def test_on_time_result_cancels_deadline() -> None:
    case = HostedRun()
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle(limit_ms=10000)
    await case.workers[0].on_webhook(_answer())
    await case.clock.run_until_idle()
    assert case.run.status == "found"
    assert not any(e["data"].get("status") == "no_result" for e in case.run.events)
    assert get_sarvam_worker("0") is None
    case.released.assert_called_once()


@pytest.mark.parametrize(
    ("language", "words"),
    [
        ("en-IN", "We couldn't place the calls right now."),
        ("hi-IN", "अभी कॉल नहीं कर पाए"),
        ("te-IN", "ప్రస్తుతం కాల్స్ చేయలేకపోయాం"),
    ],
)
async def test_all_placements_failed(language: str, words: str) -> None:
    case = HostedRun(2, language=language)
    case.provider.place_call.side_effect = ConnectionError("upstream unavailable")
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle()
    assert case.run.finished and case.run.status == "failed"
    assert all(call.status == "failed" and not call.dialed_at for call in case.run.calls)
    assert case.run.summary and words in case.run.summary["spoken"]["text"]
    assert case.run.summary["spoken"]["language"] == language
    assert "upstream" not in str(case.run.events)


async def test_mixed_failure_does_not_replace_verified_stock() -> None:
    case = HostedRun(2)
    case.provider.place_call.side_effect = [ConnectionError(), "ok"]
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle(limit_ms=10000)
    await case.workers[1].on_webhook(_answer())
    await case.clock.run_until_idle()
    assert case.run.calls[0].status == "failed"
    assert case.run.status == "found" and case.run.winner_call_id == "1"


async def test_provider_error_after_placement_is_not_an_outage() -> None:
    case = HostedRun()
    await case.hooks.start(case.workers)
    await case.clock.run_until_idle(limit_ms=10000)
    await case.workers[0].on_webhook({"status": "failed"})
    await case.clock.run_until_idle()
    assert case.run.calls[0].status == "failed"
    assert case.run.status == "exhausted"


async def test_unanswered_has_a_next_step_and_excludes_declines() -> None:
    for outcome in ("busy", "declined"):
        case = HostedRun()
        await case.hooks.start(case.workers)
        await case.clock.run_until_idle(limit_ms=10000)
        payload = {"status": "busy"} if outcome == "busy" else _answer(consent=False)
        await case.workers[0].on_webhook(payload)
        await case.clock.run_until_idle()
        assert case.run.summary
        assert ("Nobody picked up." in case.run.summary["spoken"]["text"]) == (outcome == "busy")
