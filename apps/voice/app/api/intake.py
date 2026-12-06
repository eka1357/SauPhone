"""Intake endpoints: understand what the user said (API_CONTRACT.md section 3).

`/api/intake/parse` works with no API key (rule-based parser). `/api/intake/transcribe` and
`/api/tts` need a Sarvam key; without one they answer `503` and the web page uses the browser's own
speech recognition and speech synthesis instead.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import BaseModel, Field

from app.api.errors import ApiError
from app.core.intake_llm import assist_extract
from app.core.intake_rules import IntakeParser, RestrictedMedicineError, detect_language
from app.settings import Settings

router = APIRouter(tags=["intake"])


class ParseBody(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    language: str | None = None
    playbook: str = "medicine_hunt"
    previous: dict[str, Any] | None = None


class TtsBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    language: str = "hi-IN"
    purpose: str = "result"


def parser_of(request: Request) -> IntakeParser:
    parser: IntakeParser | None = getattr(request.app.state, "intake", None)
    if parser is None:
        raise ApiError(
            503, "internal", "Playbook unavailable", "The medicine playbook failed to load."
        )
    return parser


@router.post("/api/intake/parse")
async def parse_request(body: ParseBody, request: Request) -> dict[str, Any]:
    """Turn typed or transcribed words into a medicine request, a read-back and clarify question."""
    parser = parser_of(request)
    if not body.text.strip():
        raise ApiError(400, "invalid_request", "Nothing to parse", "The text is empty.")
    now = datetime.now(UTC)
    settings: Settings = request.app.state.settings
    try:
        result = parser.parse(body.text, language=body.language, previous=body.previous, now=now)
        if (
            result.get("medicine_source") is None
            and settings.intake_llm_enabled
            and settings.has_sarvam_key
        ):
            # The rules found no medicine: ask the LLM, keep only words the user said.
            assist = await assist_extract(
                body.text,
                api_key=settings.sarvam_api_key,
                model=settings.sarvam_llm_model,
                prompt=parser.assist_prompt,
            )
            if assist:
                result = parser.parse(
                    body.text,
                    language=body.language,
                    previous=body.previous,
                    now=now,
                    assist=assist,
                )
        return result
    except RestrictedMedicineError as exc:
        lang = detect_language(body.text, parser.lexicon, body.language)
        raise ApiError(
            422,
            "restricted_medicine",
            "This medicine cannot be searched",
            "Sau Phone does not search for controlled or restricted medicines.",
            extra={"medicine_id": exc.medicine_id, "spoken": parser.restricted_message(lang)},
        ) from exc


@router.post("/api/intake/transcribe")
async def transcribe(
    request: Request,
    audio: UploadFile = File(...),  # noqa: B008
    language_hint: str | None = Form(None),
) -> dict[str, Any]:
    """Server-side speech to text (Sarvam). Not available without a key."""
    del audio, language_hint
    settings: Settings = request.app.state.settings
    detail = (
        "Cloud speech recognition is not wired in this build."
        if settings.has_sarvam_key
        else "Cloud speech recognition needs a Sarvam API key."
    )
    raise ApiError(
        503,
        "stt_unavailable",
        "Speech recognition is unavailable",
        f"{detail} Use the browser microphone or type the request.",
    )


@router.post("/api/tts")
async def synthesize(body: TtsBody, request: Request) -> dict[str, Any]:
    """Server-side text to speech (Sarvam). Not available without a key."""
    del body
    settings: Settings = request.app.state.settings
    detail = (
        "Cloud speech is not wired in this build."
        if settings.has_sarvam_key
        else "Cloud speech needs a Sarvam API key."
    )
    raise ApiError(
        503,
        "tts_unavailable",
        "Speech output is unavailable",
        f"{detail} The browser reads the result aloud instead.",
    )
