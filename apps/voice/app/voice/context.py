"""Per-call context, in-memory registry, strict prompt rendering, and STT keyterms."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.core.playbook import Playbook, load_playbook
from app.core.render import Renderer, localize_needed_by
from app.settings import REPO_ROOT, Settings

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_PLACEHOLDER_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_ANY_BRACE_PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}")

_LANGUAGE_NAMES: dict[str, str] = {
    "hi-IN": "Hindi",
    "te-IN": "Telugu",
    "en-IN": "English",
    "kn-IN": "Kannada",
}

_MAX_KEYTERMS = 50
_MAX_KEYTERM_LEN = 64

_CALL_CONTEXTS: dict[str, CallContext] = {}


@dataclass(frozen=True, slots=True)
class CallContext:
    """Facts for a single shop call. Contains no phone numbers or other shops' data (INV-5)."""

    shop_name: str
    shop_area: str
    language: str
    medicine_display: str
    strength: str | None
    quantity: int
    unit: str
    first_name: str
    needed_by_spoken: str
    seconds_left: int = 90
    form: str | None = "injection"
    playbook_id: str = "medicine_hunt"
    # nearby-live (ADR-020): ask consent before any question; holds only when ALLOW_HOLDS=true.
    # The defaults are the demo and hybrid behaviour and must stay so.
    consent_required: bool = False
    allow_holds: bool = True


def register_call_context(call_id: str, ctx: CallContext) -> None:
    """Register a CallContext for an upcoming media stream."""
    _CALL_CONTEXTS[call_id] = ctx


def get_call_context(call_id: str) -> CallContext | None:
    """Look up a registered CallContext for call_id, or None when unregistered."""
    return _CALL_CONTEXTS.get(call_id)


def pop_call_context(call_id: str) -> CallContext | None:
    """Remove and return a registered CallContext if present."""
    return _CALL_CONTEXTS.pop(call_id, None)


def clear_call_contexts() -> None:
    """Clear the in-memory call context registry (for tests)."""
    _CALL_CONTEXTS.clear()


def build_test_context(
    settings: Settings | None = None,
    *,
    language: str = "hi-IN",
) -> CallContext:
    """Build the standard M1.2 spike test request (Sai Medicals, Cisplatin 50 mg, 2 vials, Ravi)."""
    seconds_left = settings.call_max_duration_s if settings is not None else 90
    needed_by_spoken = localize_needed_by(
        "kal subah 9 baje tak",
        language,
        keep_tak=(language == "hi-IN"),
    )
    return CallContext(
        shop_name="Sai Medicals",
        shop_area="Ameerpet",
        language=language,
        medicine_display="Cisplatin",
        strength="50 mg",
        form="injection",
        quantity=2,
        unit="vial",
        first_name="Ravi",
        needed_by_spoken=needed_by_spoken,
        seconds_left=seconds_left,
        playbook_id="medicine_hunt",
    )


def load_voice_playbook(
    playbook_id: str = "medicine_hunt",
    playbooks_dir: Path | None = None,
) -> Playbook:
    """Load the playbook referenced by a call context."""
    root = playbooks_dir if playbooks_dir is not None else (REPO_ROOT / "playbooks")
    return load_playbook(root, playbook_id=playbook_id)


def render_template_strict(template: str, values: Mapping[str, str]) -> str:
    """Substitute known {snake_case} placeholders and fail on any missing or leftover key."""
    missing: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            missing.append(key)
            return match.group(0)
        return values[key]

    rendered = _PLACEHOLDER_RE.sub(_replace, template)
    if missing:
        raise ValueError(f"Unresolved placeholder(s): {', '.join(sorted(set(missing)))}")
    leftover = _ANY_BRACE_PLACEHOLDER_RE.findall(rendered)
    if leftover:
        raise ValueError(f"Unresolved placeholder(s): {', '.join(sorted(set(leftover)))}")
    return rendered


def format_medicine_phrase(ctx: CallContext, renderer: Renderer) -> str:
    """Build the spoken medicine display phrase keeping medicine name and strength in Latin."""
    parts = [ctx.medicine_display.strip()]
    if ctx.strength and ctx.strength.strip():
        parts.append(ctx.strength.strip())
    form_word = renderer.form_word(ctx.form, ctx.language)
    if form_word:
        parts.append(form_word)
    return " ".join(parts)


def build_stt_keyterms(ctx: CallContext, renderer: Renderer) -> list[str]:
    """Build bounded STT keyterm list (<= 50 phrases, <= 64 chars each) for Sarvam realtime STT."""
    candidates: list[str] = [ctx.medicine_display]
    if ctx.strength:
        candidates.append(ctx.strength)
        candidates.append(f"{ctx.medicine_display} {ctx.strength}")
    candidates.append(ctx.unit)
    candidates.append(renderer.unit_word(ctx.unit, 1, ctx.language))
    candidates.append(renderer.unit_word(ctx.unit, 2, ctx.language))
    if ctx.form:
        candidates.append(ctx.form)
        candidates.append(renderer.form_word(ctx.form, ctx.language))
    candidates.append(ctx.first_name)
    candidates.append(ctx.shop_name)

    seen: set[str] = set()
    terms: list[str] = []
    for raw in candidates:
        cleaned = raw.strip()
        if not cleaned or len(cleaned) > _MAX_KEYTERM_LEN:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            terms.append(cleaned)
        if len(terms) >= _MAX_KEYTERMS:
            break
    return terms


def render_call_prompt(
    ctx: CallContext,
    *,
    playbooks_dir: Path | None = None,
) -> str:
    """Render playbooks/<id>/call_prompt.md using Renderer and strict placeholder checks.

    nearby-live calls with holds off use call_prompt_no_hold.md, and their "greeting already
    spoken" is the consent opening followed by the medicine question.
    """
    from app.voice.lines import opening_lines_for

    pb_root = playbooks_dir if playbooks_dir is not None else (REPO_ROOT / "playbooks")
    playbook = load_voice_playbook(ctx.playbook_id, pb_root)
    renderer = Renderer(playbook.lines)

    prompt_key = "call_prompt" if ctx.allow_holds else "call_prompt_no_hold"
    prompt_rel = str(playbook.config["files"][prompt_key])
    prompt_path = pb_root / ctx.playbook_id / prompt_rel
    raw_prompt = prompt_path.read_text(encoding="utf-8")
    template = _HTML_COMMENT_RE.sub("", raw_prompt).strip()

    language_name = _LANGUAGE_NAMES.get(ctx.language)
    if language_name is None:
        raise ValueError(f"Unsupported call language: {ctx.language!r}")

    greeting_line = opening_lines_for(ctx, playbooks_dir=pb_root)
    medicine_display = format_medicine_phrase(ctx, renderer)
    unit_many = renderer.unit_word(ctx.unit, 2, ctx.language)

    values = {
        "shop_name": ctx.shop_name,
        "shop_area": ctx.shop_area,
        "language_name": language_name,
        "language": ctx.language,
        "medicine_display": medicine_display,
        "quantity": str(ctx.quantity),
        "unit_many": unit_many,
        "first_name": ctx.first_name,
        "needed_by_spoken": ctx.needed_by_spoken,
        "greeting_line": greeting_line,
        "seconds_left": str(ctx.seconds_left),
    }
    return render_template_strict(template, values)
