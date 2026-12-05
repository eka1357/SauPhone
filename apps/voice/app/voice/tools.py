"""Call tool schemas and in-memory tool handlers (never log free-text fields)."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from loguru import logger
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import FunctionCallResultProperties
from pipecat.services.llm_service import FunctionCallParams

from app.settings import REPO_ROOT
from app.voice.context import CallContext, load_voice_playbook

_VALID_LANGUAGES = frozenset({"hi-IN", "te-IN", "en-IN", "kn-IN"})
_VALID_END_REASONS = frozenset(
    {"done", "no_stock", "refused", "wrong_number", "unclear", "timeout"}
)
_VALID_TRI_STATE = frozenset({"yes", "no", "unknown"})
_VALID_PRICE_BASIS = frozenset({"per_unit", "total"})
_FREE_TEXT_RECORD_FIELDS = frozenset(
    {
        "readback_text",
        "notes",
        "hold_until_text",
        "alternative_shop",
        "substitute_offered",
        "restock_eta_text",
    }
)

# Extra guidance reinforced in the Pipecat FunctionSchema description for record_answer.
_RECORD_ANSWER_READBACK_GUIDANCE = (
    "Read back first, wait for the shop's reply, then call record_answer with "
    "readback_confirmed=true only if the shop agreed (haan, ji, sahi hai, theek hai, correct), "
    "otherwise false."
)


@dataclass
class CallState:
    """In-memory call state updated only by tool handlers, idle handler, stop, and watchdog."""

    call_id: str
    language: str
    line_wait: bool = False
    end_reason: str | None = None
    ending: bool = False
    answer: dict[str, Any] | None = None
    raw_record: dict[str, Any] | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _parse_bool(value: Any) -> bool:
    """Parse strict boolean or string 'true'/'false' safely without treating 'false' as True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def _normalize_tri_state(value: Any) -> str:
    """Normalize yes/no/unknown tool enums (preserving string form for verify_rules.decide)."""
    if value is True:
        return "yes"
    if value is False:
        return "no"
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in _VALID_TRI_STATE:
            return cleaned
    return "unknown"


def _optional_nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def map_yes_no_unknown(value: Any) -> bool | None:
    """Map tool string enum yes/no/unknown to bool | None."""
    if value == "yes":
        return True
    if value == "no":
        return False
    return None


def normalize_raw_record_answer(args: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize raw record_answer tool arguments into the shape verify_rules.decide expects."""
    price_basis = args.get("price_basis")
    record: dict[str, Any] = {
        "in_stock": _normalize_tri_state(args.get("in_stock")),
        "hold_agreed": _normalize_tri_state(args.get("hold_agreed")),
        "readback_confirmed": _parse_bool(args.get("readback_confirmed", False)),
    }
    for int_key in ("quantity_available", "price_inr", "mrp_inr", "hold_quantity"):
        parsed = _optional_nonneg_int(args.get(int_key))
        if parsed is not None:
            record[int_key] = parsed
    if isinstance(price_basis, str) and price_basis in _VALID_PRICE_BASIS:
        record["price_basis"] = price_basis
    for str_key in (
        "unit",
        "hold_until_text",
        "readback_text",
        "alternative_shop",
        "substitute_offered",
        "restock_eta_text",
        "notes",
    ):
        raw_val = args.get(str_key)
        if isinstance(raw_val, str) and raw_val.strip():
            record[str_key] = raw_val.strip()
    return record


def map_record_answer_args(args: Mapping[str, Any], *, language: str) -> dict[str, Any]:
    """Map record_answer LLM arguments to a CallResult-compatible dict."""
    raw = normalize_raw_record_answer(args)
    return {
        "in_stock": map_yes_no_unknown(raw.get("in_stock")),
        "quantity_available": raw.get("quantity_available"),
        "unit": raw.get("unit"),
        "price_inr": raw.get("price_inr"),
        "price_basis": raw.get("price_basis"),
        "mrp_inr": raw.get("mrp_inr"),
        "hold_agreed": map_yes_no_unknown(raw.get("hold_agreed")),
        "hold_quantity": raw.get("hold_quantity"),
        "hold_until_text": raw.get("hold_until_text"),
        "hold_until": None,
        "readback_text": raw.get("readback_text"),
        "readback_confirmed": bool(raw.get("readback_confirmed", False)),
        "alternative_shop": raw.get("alternative_shop"),
        "substitute_offered": raw.get("substitute_offered"),
        "restock_eta_text": raw.get("restock_eta_text"),
        "notes": raw.get("notes"),
        "language": language,
    }


def safe_record_answer_log_fields(mapped: Mapping[str, Any]) -> dict[str, Any]:
    """Return structured-only fields safe to log (drops all free-text fields per INV-5)."""
    return {
        "in_stock": mapped.get("in_stock"),
        "quantity_available": mapped.get("quantity_available"),
        "unit": mapped.get("unit"),
        "price_inr": mapped.get("price_inr"),
        "price_basis": mapped.get("price_basis"),
        "mrp_inr": mapped.get("mrp_inr"),
        "hold_agreed": mapped.get("hold_agreed"),
        "hold_quantity": mapped.get("hold_quantity"),
        "readback_confirmed": mapped.get("readback_confirmed"),
        "language": mapped.get("language"),
        "has_readback_text": bool(mapped.get("readback_text")),
        "has_hold_until_text": bool(mapped.get("hold_until_text")),
        "has_alternative_shop": bool(mapped.get("alternative_shop")),
        "has_substitute_offered": bool(mapped.get("substitute_offered")),
        "has_restock_eta_text": bool(mapped.get("restock_eta_text")),
        "has_notes": bool(mapped.get("notes")),
    }


def load_call_tool_definitions(
    playbook_id: str = "medicine_hunt",
    playbooks_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Load call_tools JSON definitions from playbooks/<id>/tools.json."""
    pb_root = playbooks_dir if playbooks_dir is not None else (REPO_ROOT / "playbooks")
    playbook = load_voice_playbook(playbook_id, pb_root)
    tools_rel = str(playbook.config["files"]["tools"])
    tools_path = pb_root / playbook_id / tools_rel
    raw = json.loads(tools_path.read_text(encoding="utf-8"))
    call_tools = raw.get("call_tools")
    if not isinstance(call_tools, list) or not call_tools:
        raise ValueError(f"No call_tools found in {tools_path}")
    return [dict(item) for item in call_tools]


def build_tools_schema(
    playbook_id: str = "medicine_hunt",
    playbooks_dir: Path | None = None,
) -> ToolsSchema:
    """Build Pipecat ToolsSchema from playbooks/<id>/tools.json call_tools."""
    definitions = load_call_tool_definitions(playbook_id=playbook_id, playbooks_dir=playbooks_dir)
    schemas: list[FunctionSchema] = []
    for tool_def in definitions:
        name = str(tool_def["name"])
        description = str(tool_def["description"])
        params = tool_def.get("parameters", {})
        properties = {k: dict(v) for k, v in dict(params.get("properties", {})).items()}
        if name == "record_answer" and "readback_confirmed" not in description:
            description = f"{description} {_RECORD_ANSWER_READBACK_GUIDANCE}"
        schemas.append(
            FunctionSchema(
                name=name,
                description=description,
                properties=properties,
                required=list(params.get("required", [])),
            )
        )
    return ToolsSchema(standard_tools=schemas)


async def _maybe_await(result: Any) -> None:
    if inspect.isawaitable(result):
        await result


def register_call_tools(
    llm: Any,
    *,
    state: CallState,
    ctx: CallContext,
    speak_goodbye: Callable[[], Awaitable[None]],
    end_worker: Callable[[str], Awaitable[None]],
    on_switch_language: Callable[[str], Awaitable[None]] | None = None,
    on_record: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    on_line_wait: Callable[[bool], Awaitable[None] | None] | None = None,
) -> list[str]:
    """Register the four call tool handlers on the Pipecat LLM service."""

    async def _handle_record_answer(params: FunctionCallParams) -> None:
        raw_args = dict(params.arguments or {})
        raw_record = normalize_raw_record_answer(raw_args)
        mapped = map_record_answer_args(raw_args, language=state.language)
        state.raw_record = raw_record
        state.answer = mapped
        safe_fields = safe_record_answer_log_fields(mapped)
        state.tool_calls.append({"name": "record_answer", "args": safe_fields})
        logger.info(
            "Call tool record_answer (call_id={}, fields={})",
            state.call_id,
            safe_fields,
        )
        if on_record is not None:
            await _maybe_await(on_record(raw_record))
        await params.result_callback({"status": "recorded"})

    async def _handle_wait_on_line(params: FunctionCallParams) -> None:
        state.line_wait = True
        safe_fields = {"line_wait": True}
        state.tool_calls.append({"name": "wait_on_line", "args": safe_fields})
        logger.info("Call tool wait_on_line (call_id={}, line_wait=True)", state.call_id)
        if on_line_wait is not None:
            await _maybe_await(on_line_wait(True))
        await params.result_callback({"status": "waiting"})

    async def _handle_switch_language(params: FunctionCallParams) -> None:
        raw_args = dict(params.arguments or {})
        requested = str(raw_args.get("language", "")).strip()
        if requested not in _VALID_LANGUAGES:
            logger.warning(
                "Call tool switch_language ignored unsupported language (call_id={}, lang={})",
                state.call_id,
                requested,
            )
            await params.result_callback({"status": "unsupported", "language": state.language})
            return

        state.language = requested
        safe_fields = {"language": requested}
        state.tool_calls.append({"name": "switch_language", "args": safe_fields})
        logger.info(
            "Call tool switch_language (call_id={}, language={})",
            state.call_id,
            requested,
        )
        if on_switch_language is not None:
            await on_switch_language(requested)
        await params.result_callback({"status": "switched", "language": requested})

    async def _handle_end_call(params: FunctionCallParams) -> None:
        raw_args = dict(params.arguments or {})
        reason = str(raw_args.get("reason", "done")).strip()
        if reason not in _VALID_END_REASONS:
            reason = "done"

        state.end_reason = reason
        state.ending = True
        safe_fields = {"reason": reason}
        state.tool_calls.append({"name": "end_call", "args": safe_fields})
        logger.info("Call tool end_call (call_id={}, reason={})", state.call_id, reason)

        # Prevent a follow-up LLM turn after end_call; the system speaks the fixed goodbye.
        await params.result_callback(
            {"status": "ending", "reason": reason},
            properties=FunctionCallResultProperties(run_llm=False),
        )
        await speak_goodbye()
        await end_worker(reason)

    del ctx
    handlers: list[tuple[str, Any]] = [
        ("record_answer", _handle_record_answer),
        ("wait_on_line", _handle_wait_on_line),
        ("switch_language", _handle_switch_language),
        ("end_call", _handle_end_call),
    ]
    for name, handler in handlers:
        llm.register_function(name, handler, cancel_on_interruption=False)
    return [name for name, _ in handlers]
