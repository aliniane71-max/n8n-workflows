"""Runtime configuration, read once from environment variables (12-factor)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent

_DEFAULT_ORIGINS = (
    "http://localhost:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
)


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    return value


def _path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    path = Path(raw) if raw else default
    return path if path.is_absolute() else REPO_ROOT / path


def _origins() -> Tuple[str, ...]:
    raw = os.environ.get("CORS_ORIGINS", "").strip()
    if not raw:
        return _DEFAULT_ORIGINS
    return tuple(o.strip() for o in raw.split(",") if o.strip())


@dataclass(frozen=True)
class Settings:
    environment: str
    workflows_dir: Path
    db_path: Path
    static_dir: Path
    context_dir: Path
    cors_origins: Tuple[str, ...]
    rate_limit_per_minute: int  # per client IP and worker; 0 disables (prefer edge limiting)
    cache_max_entries: int
    cache_ttl_seconds: int
    http_max_age: int  # Cache-Control max-age for API responses, seconds
    auto_index: bool  # build the index at startup when it is missing
    log_level: str
    forwarded_allow_ips: str  # proxies trusted for X-Forwarded-For (uvicorn)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @classmethod
    def from_env(cls, **overrides: object) -> "Settings":
        environment = os.environ.get("ENVIRONMENT", "development").strip().lower()
        auto_index_default = "false" if environment == "production" else "true"
        values = dict(
            environment=environment,
            workflows_dir=_path("WORKFLOWS_DIR", REPO_ROOT / "workflows"),
            db_path=_path("WORKFLOW_DB_PATH", REPO_ROOT / "database" / "workflows.db"),
            static_dir=_path("STATIC_DIR", REPO_ROOT / "static"),
            context_dir=_path("CONTEXT_DIR", REPO_ROOT / "context"),
            cors_origins=_origins(),
            rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 120),
            cache_max_entries=_int("CACHE_MAX_ENTRIES", 4096),
            cache_ttl_seconds=_int("CACHE_TTL_SECONDS", 3600),
            http_max_age=_int("HTTP_CACHE_MAX_AGE", 300),
            auto_index=os.environ.get("AUTO_INDEX", auto_index_default).strip().lower() in ("1", "true", "yes"),
            log_level=os.environ.get("LOG_LEVEL", "info").strip().upper(),
            forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1").strip(),
        )
        values.update(overrides)
        return cls(**values)  # type: ignore[arg-type]


def get_settings(overrides: Optional[dict] = None) -> Settings:
    return Settings.from_env(**(overrides or {}))
