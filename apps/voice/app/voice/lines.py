"""Fixed spoken agent lines from lines.yaml (INV-2, ADR-016)."""

from __future__ import annotations

from pathlib import Path

from app.core.numbers import number_words
from app.core.render import Renderer
from app.voice.context import (
    CallContext,
    format_medicine_phrase,
    load_voice_playbook,
    render_template_strict,
)


def _renderer_for(ctx: CallContext, playbooks_dir: Path | None = None) -> Renderer:
    playbook = load_voice_playbook(ctx.playbook_id, playbooks_dir)
    return Renderer(playbook.lines)


def greeting_for(ctx: CallContext, *, playbooks_dir: Path | None = None) -> str:
    """Render agent.greeting for the call language with real medicine, quantity words and unit."""
    renderer = _renderer_for(ctx, playbooks_dir)
    template = renderer.template("agent", "greeting", ctx.language)
    values = {
        "medicine": format_medicine_phrase(ctx, renderer),
        "quantity_words": number_words(ctx.quantity, ctx.language),
        "unit": renderer.unit_word(ctx.unit, ctx.quantity, ctx.language),
    }
    return render_template_strict(template, values)


def goodbye_for(ctx: CallContext, *, playbooks_dir: Path | None = None) -> str:
    """Render fixed agent.goodbye line for the call language."""
    renderer = _renderer_for(ctx, playbooks_dir)
    template = renderer.template("agent", "goodbye", ctx.language)
    return render_template_strict(template, {})


def idle_check_for(ctx: CallContext, *, playbooks_dir: Path | None = None) -> str:
    """Render fixed agent.line_wait_check line for the call language."""
    renderer = _renderer_for(ctx, playbooks_dir)
    template = renderer.template("agent", "line_wait_check", ctx.language)
    return render_template_strict(template, {})


def early_stop_for(ctx: CallContext, *, playbooks_dir: Path | None = None) -> str:
    """Render fixed agent.early_stop courtesy line for the call language."""
    renderer = _renderer_for(ctx, playbooks_dir)
    template = renderer.template("agent", "early_stop", ctx.language)
    return render_template_strict(template, {})
