"""Settings from environment variables. See backend/.env.example."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _list(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


def _bool(k: str, d: str = "false") -> bool:
    return os.getenv(k, d).strip().lower() in ("1", "true", "yes", "on")


def _env(k: str, d: str = "") -> str:
    return os.getenv(k, d)


@dataclass(frozen=True)
class Settings:
    # database: the backend is the only thing that reads and writes the tables
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))
    db_pool_max: int = field(default_factory=lambda: int(_env("DB_POOL_MAX", "10")))

    # Supabase: sign-in (JWT check) and the private files bucket
    supabase_url: str = field(default_factory=lambda: _env("SUPABASE_URL").rstrip("/"))
    supabase_anon_key: str = field(default_factory=lambda: _env("SUPABASE_ANON_KEY"))
    supabase_service_role_key: str = field(default_factory=lambda: _env("SUPABASE_SERVICE_ROLE_KEY"))
    supabase_jwt_secret: str = field(default_factory=lambda: _env("SUPABASE_JWT_SECRET"))  # legacy HS256 projects only
    storage_bucket: str = field(default_factory=lambda: _env("STORAGE_BUCKET", "files"))

    # local development without Supabase (docker compose): the backend signs demo users in and keeps files on disk
    dev_auth: bool = field(default_factory=lambda: _bool("DEV_AUTH"))
    dev_jwt_secret: str = field(default_factory=lambda: _env("DEV_JWT_SECRET", "dev-only-secret-change-me-0123456789"))
    files_dir: str = field(default_factory=lambda: _env("FILES_DIR", "/tmp/roksponsor-files"))

    # rough exchange rates for packages priced in other currencies, e.g. "SGD=1.35,THB=34" (see rules.USD_RATES)
    fx_rates: str = field(default_factory=lambda: _env("FX_RATES"))

    # model gateway: which model does which task (see app/ai/gateway.py)
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY"))
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    model_smart: str = field(default_factory=lambda: _env("MODEL_SMART") or _env("GEMINI_MODEL", "gemini-2.5-flash"))
    model_fast: str = field(default_factory=lambda: _env("MODEL_FAST", "gemini-2.5-flash-lite"))
    model_embed: str = field(default_factory=lambda: _env("MODEL_EMBED", "models/gemini-embedding-001"))

    # web
    allowed_origins: list[str] = field(default_factory=lambda: _list(_env("ALLOWED_ORIGINS", "http://localhost:5173")))
    app_url: str = field(default_factory=lambda: _env("APP_URL", "http://localhost:5173").rstrip("/"))
    remind_after_days: int = field(default_factory=lambda: int(_env("REMIND_AFTER_DAYS", "5")))
    demo_banner: bool = field(default_factory=lambda: _bool("DEMO_BANNER"))
    max_file_mb: int = field(default_factory=lambda: int(_env("MAX_FILE_MB", "20")))
    max_pages: int = field(default_factory=lambda: int(_env("MAX_PAGES", "40")))

    # email (Resend): new requests, answers and other updates. Without a key, notifications stay in the app only.
    resend_api_key: str = field(default_factory=lambda: _env("RESEND_API_KEY"))
    mail_from: str = field(default_factory=lambda: _env("MAIL_FROM", "RokSponsor <onboarding@resend.dev>"))

    # worker and agents
    worker_in_api: bool = field(default_factory=lambda: _bool("WORKER_IN_API"))  # one process does both (small deployments)
    tick_seconds: float = field(default_factory=lambda: float(_env("TICK_SECONDS", "20")))      # serverless: time per /v1/jobs/tick
    cron_secret: str = field(default_factory=lambda: _env("CRON_SECRET"))
    follow_up_after_days: int = field(default_factory=lambda: int(_env("FOLLOW_UP_AFTER_DAYS", "4")))
    follow_up_max: int = field(default_factory=lambda: int(_env("FOLLOW_UP_MAX", "2")))
    suggest_min_score: int = field(default_factory=lambda: int(_env("SUGGEST_MIN_SCORE", "55")))


settings = Settings()
