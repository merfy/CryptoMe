"""Runtime configuration for local workbench vs. public read-only deployment."""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
)


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(raw: str | None, default: int, *, minimum: int = 1) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


def _parse_origins(raw: str | None) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return DEFAULT_CORS_ORIGINS
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return tuple(items) if items else DEFAULT_CORS_ORIGINS


@dataclass(frozen=True)
class RuntimeConfig:
    public_mode: bool = False
    admin_token: str | None = None
    enable_scheduler: bool = True
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    overview_interval_sec: int = 60
    news_interval_sec: int = 180
    scanner_interval_sec: int = 900
    funding_interval_sec: int = 3600
    compute_rate_limit_per_min: int = 20
    max_concurrent_compute: int = 2

    @classmethod
    def from_env(cls) -> "RuntimeConfig":
        raw_scheduler = os.environ.get("CRYPTOME_ENABLE_SCHEDULER")
        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        if raw_scheduler is not None and raw_scheduler.strip():
            enable_scheduler = _parse_bool(raw_scheduler, True)
        else:
            enable_scheduler = not in_pytest

        token_raw = os.environ.get("CRYPTOME_ADMIN_TOKEN")
        admin_token = token_raw.strip() if token_raw and token_raw.strip() else None

        return cls(
            public_mode=_parse_bool(os.environ.get("CRYPTOME_PUBLIC_MODE"), False),
            admin_token=admin_token,
            enable_scheduler=enable_scheduler,
            cors_origins=_parse_origins(os.environ.get("CRYPTOME_CORS_ORIGINS")),
            overview_interval_sec=_parse_int(
                os.environ.get("CRYPTOME_INTERVAL_OVERVIEW_SEC"), 60, minimum=10
            ),
            news_interval_sec=_parse_int(
                os.environ.get("CRYPTOME_INTERVAL_NEWS_SEC"), 180, minimum=15
            ),
            scanner_interval_sec=_parse_int(
                os.environ.get("CRYPTOME_INTERVAL_SCANNER_SEC"), 900, minimum=60
            ),
            funding_interval_sec=_parse_int(
                os.environ.get("CRYPTOME_INTERVAL_FUNDING_SEC"), 3600, minimum=60
            ),
            compute_rate_limit_per_min=_parse_int(
                os.environ.get("CRYPTOME_COMPUTE_RPM"), 20, minimum=1
            ),
            max_concurrent_compute=_parse_int(
                os.environ.get("CRYPTOME_MAX_CONCURRENT_COMPUTE"), 2, minimum=1
            ),
        )

    def capabilities(self) -> dict[str, bool]:
        return {
            "can_trigger_scan": not self.public_mode,
            "can_sync_funding": not self.public_mode,
            "can_force_refresh": not self.public_mode,
        }
