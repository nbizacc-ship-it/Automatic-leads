import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field
from typing import Optional

_IS_ANDROID = os.environ.get("OPENEXPLEE_ANDROID", "").lower() in ("1", "true", "yes")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    android_mode: bool = _IS_ANDROID
    static_dir: str = os.environ.get("OPENEXPLEE_STATIC_DIR", "")
    host: str = "127.0.0.1" if _IS_ANDROID else "0.0.0.0"
    port: int = 8000
    database_path: str = os.environ.get("DATABASE_PATH", "data/openexplee.db")

    # LLM Settings (Gemini default on Android; Thor GPU Ollama + Claude CLI on Desktop)
    default_llm_provider: str = Field(
        default="gemini" if _IS_ANDROID else "thor_ollama",
        description="gemini | thor_ollama | claude_cli | openai | anthropic | groq | ollama",
    )
    default_llm_model: str = "gemini-2.5-flash"
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""
    agent_reach_bin: str = ""  # path of the agent-reach command; empty turns it off
    thor_ollama_url: str = "http://100.114.48.60:11434"
    # Scored 40/43 against Claude Opus on logged people-extraction calls (2026-11-26); llama3.2:3b scored 32/43.
    thor_ollama_model: str = "qwen3.8:27b-q4_K_M"
    thor_cdp_url: str = "http://100.114.48.60:9222"

    # Booking Link (Self-Hosted Cal.com on VPS)
    booking_url: str = "https://cal.viktron.ai/vikash/15min"
    # Event type 1 on that instance. Booking by the app works only for booking_url.
    booking_event_type_id: int = 1
    booking_length_minutes: int = 15
    booking_timezone: str = "America/New_York"

    # Search & Enrichment
    serper_api_key: Optional[str] = None

    # LinkedIn OAuth 2.0 (approved API scopes only; never scrape authenticated pages)
    linkedin_client_id: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("LINKEDIN_CLIENT_ID", "linkedin_client_id"),
    )
    linkedin_client_secret: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("LINKEDIN_CLIENT_SECRET", "linkedin_client_secret"),
    )
    linkedin_redirect_uri: str = ""
    linkedin_oauth_scopes: str = "openid profile email"

    # Sending & Deliverability Safeguards
    protected_primary_domains: str = "viktron.ai"
    max_daily_sends_per_inbox: int = 35
    min_delay_seconds: int = 120
    max_delay_seconds: int = 300
    # First emails stop when more than this share of the last 14 days of sends bounced.
    max_bounce_rate: float = 0.05
    bounce_count_from: str = "2026-11-28"
    # Sellbird finds prospects on desktop; omitted in Android mode.
    sellbird_db_path: str = "" if _IS_ANDROID else "~/IdeaProjects/harvey/data/sellbird.db"
    sellbird_campaign_id: int = 0
    # Compliance footer, added under every cold email and follow-up (CAN-SPAM)
    opt_out_line: str = 'Not interested? Reply "no thanks" and I won\'t email again.'
    postal_address: str = ""

    # Reply handling: read replies over IMAP from the mailbox that Reply-To points at
    imap_host: str = Field(default="", validation_alias=AliasChoices("imap_host", "smtp_host"))
    imap_port: int = 993
    imap_user: str = Field(default="", validation_alias=AliasChoices("imap_user", "smtp_user"))
    imap_password: str = Field(default="", validation_alias=AliasChoices("imap_password", "smtp_pass"))
    auto_reply_enabled: bool = True
    max_auto_replies_per_lead: int = 2
    inbound_webhook_token: str = ""

    warmup_enabled: bool = True
    warmup_daily_target: int = 15


settings = Settings()


