"""Application settings loaded from the repository-root .env file."""

from __future__ import annotations

from datetime import datetime, time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed voice service configuration mirroring .env.example."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Mode and safety
    app_mode: Literal["demo", "live"] = "demo"
    live_dial_enabled: bool = False
    live_shop_id: str = ""
    # nearby-live: call real pharmacies near the user (needs APP_MODE=live and LIVE_DIAL_ENABLED).
    live_nearby: bool = False
    google_maps_api_key: str = ""
    nearby_radius_m: int = Field(default=2000, ge=200, le=10000)
    allow_holds: bool = False
    nearby_max_hunts_per_day: int = Field(default=5, ge=1)
    nearby_state_dir: str = "data/runtime"
    live_access_code: str = ""
    admin_token: str = ""
    app_secret: str = ""
    allowlist_path: str = "data/allowlist.csv"
    allow_non_indian_test_numbers: bool = False
    max_parallel_calls: int = Field(default=8, ge=1)
    max_concurrent_calls: int = Field(default=3, ge=1)
    max_live_calls_per_day: int = Field(default=60, ge=1)
    max_calls_per_shop_per_day: int = Field(default=3, ge=1)
    max_hunts_per_ip_per_day: int = Field(default=20, ge=1)
    call_ring_timeout_s: int = Field(default=20, ge=5)
    call_max_duration_s: int = Field(default=90, ge=15)
    call_result_timeout_s: int = Field(default=150, ge=1)
    line_wait_max_s: int = Field(default=60, ge=5)
    greeting_wait_ms: int = Field(default=1500, ge=0)
    stt_silence_duration_ms: int = Field(default=500, ge=50)
    hunt_max_duration_s: int = Field(default=300, ge=30)
    dial_interval_ms: int = Field(default=1100, ge=0)
    call_window_start: str = "09:00"
    call_window_end: str = "21:30"
    tz_name: str = "Asia/Kolkata"
    transcript_retention_days: int = Field(default=7, ge=1)
    hunt_retention_days: int = Field(default=30, ge=1)
    demo_speed: float = Field(default=1.0, gt=0)
    demo_start_delay_s: float = Field(default=0.6, ge=0)

    # Voice service
    voice_host: str = "0.0.0.0"
    voice_port: int = Field(default=8000, ge=1, le=65535)
    public_base_url: str = ""
    web_origin: str = "http://localhost:3000"
    database_url: str = ""
    trust_proxy_headers: bool = False
    log_level: str = "INFO"
    log_format: Literal["pretty", "json"] = "pretty"

    # Sarvam AI
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_llm_model: str = "sarvam-105b"
    # Intake: ask the Sarvam LLM when the keyless rules find no medicine (needs SARVAM_API_KEY).
    intake_llm_enabled: bool = True
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_voice: str = "simran_en_customer"
    sarvam_tts_voice_hi: str = ""
    sarvam_tts_voice_te: str = ""
    sarvam_tts_voice_kn: str = ""
    sarvam_tts_pace: float = Field(default=1.0, gt=0)
    sarvam_translate_model: str = "sarvam-translate:v1"
    sarvam_mock: bool = False

    # Vobiz (ADR-018)
    vobiz_auth_id: str = ""
    vobiz_auth_token: str = ""
    vobiz_from_number: str = ""
    # Which service places live calls (ADR-021): vobiz (our Pipecat agent) or sarvam (a hosted
    # Sarvam Voice Agent, the "Sau Phone shop caller"; results arrive on POST /sarvam/webhook).
    call_backend: Literal["vobiz", "sarvam"] = "vobiz"

    @field_validator("call_backend", mode="before")
    @classmethod
    def _default_blank_call_backend(cls, value: object) -> object:
        if value is None:
            return "vobiz"
        if isinstance(value, str) and not value.strip():
            return "vobiz"
        return value

    sarvam_va_api_key: str = ""
    sarvam_va_org_id: str = ""
    sarvam_va_workspace_id: str = ""
    sarvam_va_app_id: str = ""
    sarvam_va_app_version: str = ""
    sarvam_va_connection_id: str = ""
    sarvam_va_agent_number: str = ""

    # Post-call verifier
    verifier_provider: Literal["sarvam", "gemini"] = "sarvam"
    gemini_api_key: str = ""
    gemini_model: str = ""

    # Notifications and extras
    enable_callback_call: bool = False
    enable_sms: bool = False
    enable_caption_translation: bool = True

    def resolve_path(self, path_str: str) -> Path:
        """Resolve a path relative to the repository root unless already absolute."""
        candidate = Path(path_str)
        if candidate.is_absolute():
            return candidate
        return REPO_ROOT / candidate

    @property
    def allowlist_file(self) -> Path:
        return self.resolve_path(self.allowlist_path)

    @property
    def nearby_live_enabled(self) -> bool:
        """nearby-live is on only with all three switches. It takes precedence over LIVE_SHOP_ID."""
        return self.app_mode == "live" and self.live_dial_enabled and self.live_nearby

    @property
    def nearby_state_path(self) -> Path:
        return self.resolve_path(self.nearby_state_dir)

    @property
    def playbooks_dir(self) -> Path:
        return REPO_ROOT / "playbooks"

    @property
    def effective_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_file = REPO_ROOT / "apps" / "voice" / "sau_phone.db"
        return f"sqlite+aiosqlite:///{db_file.as_posix()}"

    @property
    def has_sarvam_key(self) -> bool:
        return bool(self.sarvam_api_key.strip())

    @property
    def has_vobiz_keys(self) -> bool:
        return bool(
            self.vobiz_auth_id.strip()
            and self.vobiz_auth_token.strip()
            and self.vobiz_from_number.strip()
        )

    @property
    def uses_sarvam_agent(self) -> bool:
        return self.call_backend == "sarvam"

    @property
    def has_call_backend_keys(self) -> bool:
        """Credentials for whichever backend places live calls (CALL_BACKEND)."""
        if self.uses_sarvam_agent:
            return not self.missing_sarvam_va()
        return self.has_sarvam_key and self.has_vobiz_keys

    def missing_sarvam_va(self) -> list[str]:
        """SARVAM_VA_* settings that are still empty (names only, never values)."""
        fields = {
            "SARVAM_VA_API_KEY": self.sarvam_va_api_key,
            "SARVAM_VA_ORG_ID": self.sarvam_va_org_id,
            "SARVAM_VA_WORKSPACE_ID": self.sarvam_va_workspace_id,
            "SARVAM_VA_APP_ID": self.sarvam_va_app_id,
            "SARVAM_VA_APP_VERSION": self.sarvam_va_app_version,
            "SARVAM_VA_CONNECTION_ID": self.sarvam_va_connection_id,
            "SARVAM_VA_AGENT_NUMBER": self.sarvam_va_agent_number,
        }
        return [name for name, value in fields.items() if not value.strip()]

    def tts_voice_for(self, language: str) -> str:
        """Return the configured Bulbul v4-flash voice for a call language, or fail clearly."""
        voice_map = {
            "hi-IN": ("SARVAM_TTS_VOICE_HI", self.sarvam_tts_voice_hi, "aparna_hi_customer"),
            "te-IN": ("SARVAM_TTS_VOICE_TE", self.sarvam_tts_voice_te, "kavitha_te_conversation"),
            "kn-IN": (
                "SARVAM_TTS_VOICE_KN",
                self.sarvam_tts_voice_kn,
                "a Kannada persona from the Sarvam console",
            ),
            "en-IN": ("SARVAM_TTS_VOICE", self.sarvam_tts_voice, "simran_en_customer"),
        }
        entry = voice_map.get(language)
        if entry is None:
            raise ValueError(f"Unsupported call language for Sarvam TTS: {language!r}")
        env_name, raw_voice, example = entry
        voice = raw_voice.strip()
        if not voice:
            raise ValueError(
                f"{env_name} is empty for language {language}; "
                f"set a Bulbul v4-flash persona id (for example {example})"
            )
        return voice

    def parse_window_times(self) -> tuple[time, time]:
        start_h, start_m = (int(part) for part in self.call_window_start.split(":", 1))
        end_h, end_m = (int(part) for part in self.call_window_end.split(":", 1))
        return time(start_h, start_m), time(end_h, end_m)

    def is_call_window_open(self, now: datetime | None = None) -> bool:
        tz = ZoneInfo(self.tz_name)
        current = now.astimezone(tz) if now is not None else datetime.now(tz)
        start, end = self.parse_window_times()
        current_time = current.time().replace(tzinfo=None)
        return start <= current_time <= end

    def live_reasons(self, allowlist_count: int) -> list[str]:
        """Return reasons why live dialing is currently unavailable."""
        reasons: list[str] = []
        if self.app_mode != "live":
            reasons.append("APP_MODE is demo")
        if not self.live_dial_enabled:
            reasons.append("LIVE_DIAL_ENABLED is false")
        if self.uses_sarvam_agent:
            reasons.extend(f"{name} is missing" for name in self.missing_sarvam_va())
        else:
            if not self.has_sarvam_key:
                reasons.append("SARVAM_API_KEY is missing")
            if not self.has_vobiz_keys:
                reasons.append("VOBIZ credentials are missing")
        if not self.app_secret.strip():
            reasons.append("APP_SECRET is missing")
        if not self.public_base_url.strip():
            reasons.append("PUBLIC_BASE_URL is missing")
        if not self.uses_sarvam_agent and not self.sarvam_tts_voice.strip():
            reasons.append("SARVAM_TTS_VOICE is empty")
        if self.nearby_live_enabled:
            if not self.live_access_code.strip():
                reasons.append("LIVE_ACCESS_CODE is missing")
        elif allowlist_count <= 0:
            reasons.append("allowlist is empty")
        return reasons

    def validate_startup(self, allowlist_count: int) -> None:
        """Fail fast at startup if APP_MODE=live is missing required configuration."""
        if self.app_mode != "live":
            return
        missing: list[str] = []
        if self.uses_sarvam_agent:
            missing.extend(self.missing_sarvam_va())
        else:
            if not self.has_sarvam_key:
                missing.append("SARVAM_API_KEY")
            if not self.vobiz_auth_id.strip():
                missing.append("VOBIZ_AUTH_ID")
            if not self.vobiz_auth_token.strip():
                missing.append("VOBIZ_AUTH_TOKEN")
            if not self.vobiz_from_number.strip():
                missing.append("VOBIZ_FROM_NUMBER")
            if not self.sarvam_tts_voice.strip():
                missing.append("SARVAM_TTS_VOICE")
        if not self.app_secret.strip():
            missing.append("APP_SECRET")
        if not self.public_base_url.strip():
            missing.append("PUBLIC_BASE_URL")
        if self.nearby_live_enabled:
            # Strangers' phones ring in this mode: a hunt must never start without the code.
            if not self.live_access_code.strip():
                missing.append("LIVE_ACCESS_CODE")
        elif allowlist_count <= 0:
            missing.append(f"non-empty allowlist at {self.allowlist_path}")
        if missing:
            raise RuntimeError(
                "Refusing to start in APP_MODE=live with missing configuration: "
                + ", ".join(missing)
            )
