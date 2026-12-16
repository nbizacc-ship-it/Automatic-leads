from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Dict, Optional, Sequence


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _load_dotenv_file(env_path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                val = val[1:-1]
            if key:
                values[key] = val
    except OSError:
        pass
    return values


def _env_lookup(
    env_map: Dict[str, str],
    dotenv_map: Dict[str, str],
    names: Sequence[str],
) -> Optional[str]:
    lower_env = {k.lower(): v for k, v in env_map.items()}
    lower_dotenv = {k.lower(): v for k, v in dotenv_map.items()}
    for name in names:
        if name in env_map:
            return env_map[name]
        low = name.lower()
        if low in lower_env:
            return lower_env[low]
    for name in names:
        if name in dotenv_map:
            return dotenv_map[name]
        low = name.lower()
        if low in lower_dotenv:
            return lower_dotenv[low]
    return None


def _is_android_env() -> bool:
    return _parse_bool(os.environ.get("OPENEXPLEE_ANDROID", ""))


@dataclass
class Settings:
    """Runtime settings loaded from environment variables and optional .env file.

    Implemented with stdlib dataclasses so both Chaquopy Android (Pydantic v1)
    and desktop environments work without requiring pydantic-settings.
    """

    android_mode: bool = False
    static_dir: str = ""
    host: str = "0.0.0.0"
    port: int = 8000
    database_path: str = "data/openexplee.db"

    # LLM Settings (Gemini default on Android; Thor GPU Ollama + Claude CLI on Desktop)
    default_llm_provider: str = "thor_ollama"
    default_llm_model: str = "gemini-2.5-flash"
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""
    agent_reach_bin: str = ""
    thor_ollama_url: str = "http://100.114.48.60:11434"
    thor_ollama_model: str = "qwen3.8:27b-q4_K_M"
    thor_cdp_url: str = "http://100.114.48.60:9222"

    # Booking Link (Self-Hosted Cal.com on VPS)
    booking_url: str = "https://cal.viktron.ai/vikash/15min"
    booking_event_type_id: int = 1
    booking_length_minutes: int = 15
    booking_timezone: str = "America/New_York"

    # Search & Enrichment
    serper_api_key: Optional[str] = None

    # LinkedIn OAuth 2.0 (approved API scopes only; never scrape authenticated pages)
    linkedin_client_id: Optional[str] = None
    linkedin_client_secret: Optional[str] = None
    linkedin_redirect_uri: str = ""
    linkedin_oauth_scopes: str = "openid profile email"

    # Sending & Deliverability Safeguards
    protected_primary_domains: str = "viktron.ai"
    max_daily_sends_per_inbox: int = 35
    min_delay_seconds: int = 120
    max_delay_seconds: int = 300
    max_bounce_rate: float = 0.05
    bounce_count_from: str = "2026-11-28"
    sellbird_db_path: str = "~/IdeaProjects/harvey/data/sellbird.db"
    sellbird_campaign_id: int = 0
    opt_out_line: str = 'Not interested? Reply "no thanks" and I won\'t email again.'
    postal_address: str = ""

    # Reply handling
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    auto_reply_enabled: bool = True
    max_auto_replies_per_lead: int = 2
    inbound_webhook_token: str = ""

    warmup_enabled: bool = True
    warmup_daily_target: int = 15

    @classmethod
    def from_env(cls, env_file: str = ".env") -> "Settings":
        dotenv_map = _load_dotenv_file(Path(env_file))
        env_map = dict(os.environ)
        is_android = _parse_bool(
            _env_lookup(env_map, dotenv_map, ("OPENEXPLEE_ANDROID", "android_mode")) or ""
        )

        inst = cls(
            android_mode=is_android,
            static_dir=_env_lookup(env_map, dotenv_map, ("OPENEXPLEE_STATIC_DIR", "static_dir")) or "",
            host="127.0.0.1" if is_android else "0.0.0.0",
            default_llm_provider="gemini" if is_android else "thor_ollama",
            sellbird_db_path="" if is_android else "~/IdeaProjects/harvey/data/sellbird.db",
        )

        aliases: Dict[str, Sequence[str]] = {
            "static_dir": ("OPENEXPLEE_STATIC_DIR", "static_dir"),
            "linkedin_client_id": ("LINKEDIN_CLIENT_ID", "linkedin_client_id"),
            "linkedin_client_secret": ("LINKEDIN_CLIENT_SECRET", "linkedin_client_secret"),
            "imap_host": ("imap_host", "smtp_host"),
            "imap_user": ("imap_user", "smtp_user"),
            "imap_password": ("imap_password", "smtp_pass"),
        }

        for field_name, current_val in inst.__dict__.items():
            if field_name == "android_mode":
                continue
            names = aliases.get(field_name, (field_name, field_name.upper()))
            raw = _env_lookup(env_map, dotenv_map, names)
            if raw is None:
                continue
            if isinstance(current_val, bool):
                setattr(inst, field_name, _parse_bool(raw))
            elif isinstance(current_val, int):
                try:
                    setattr(inst, field_name, int(raw))
                except ValueError:
                    pass
            elif isinstance(current_val, float):
                try:
                    setattr(inst, field_name, float(raw))
                except ValueError:
                    pass
            else:
                setattr(inst, field_name, raw)

        return inst


settings = Settings.from_env()
