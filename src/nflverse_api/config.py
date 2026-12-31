"""Application settings.

Everything configurable lives here and is read from the environment (or a
local `.env` file). Import this module before anything that imports nflreadpy:
it sets sane `NFLREADPY_*` environment defaults for the library's own cache.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["Settings", "apply_runtime_config", "get_settings"]


def _apply_nflreadpy_env_defaults() -> None:
    """Set `NFLREADPY_*` env defaults before nflreadpy is imported anywhere.

    Values already present in the environment (or later in a `.env` file,
    which `apply_runtime_config` mirrors back into the environment) win.
    """
    defaults = {
        "NFLREADPY_CACHE": "filesystem",
        "NFLREADPY_CACHE_DIR": str(Path.cwd() / ".cache" / "nflreadpy"),
        "NFLREADPY_CACHE_DURATION": "3600",
        "NFLREADPY_TIMEOUT": "60",
        "NFLREADPY_VERBOSE": "false",
    }
    for key, value in defaults.items():
        os.environ.setdefault(key, value)


_apply_nflreadpy_env_defaults()


class Settings(BaseSettings):
    """Runtime settings, overridable via environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Authentication -----------------------------------------------------
    # Comma-separated list of accepted Bearer keys. NFLVERSE_API_KEY is a
    # convenience alias for a single key; both are merged.
    api_keys: str = Field(default="", alias="NFLVERSE_API_KEYS")
    api_key: str = Field(default="", alias="NFLVERSE_API_KEY")

    # --- Redis ---------------------------------------------------------------
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    cache_prefix: str = Field(default="nflverse-api:v1", alias="REDIS_KEY_PREFIX")
    # If Redis is unreachable, serve fresh data without caching instead of
    # failing requests. Set to false to make Redis a hard dependency (503).
    cache_bypass_on_error: bool = Field(default=True, alias="CACHE_BYPASS_ON_ERROR")

    # --- Cache TTLs ------------------------------------------------------------
    # JSON object of overrides, e.g. {"live.gameday": 30, "daily.offseason": 86400}
    ttl_overrides: str = Field(default="", alias="NFLVERSE_TTL_OVERRIDES")

    # --- MCP transport security -------------------------------------------------
    # Comma-separated Host header allowlist for the /mcp endpoint (DNS-rebinding
    # protection). Empty = SDK default (localhost only). In production behind a
    # proxy, set this to your public hostname(s).
    mcp_allowed_hosts: str = Field(default="", alias="MCP_ALLOWED_HOSTS")
    mcp_allowed_origins: str = Field(default="", alias="MCP_ALLOWED_ORIGINS")

    # --- nflreadpy (mirrored into the library's own config at startup) ---------
    nflreadpy_cache_mode: str = Field(default="filesystem", alias="NFLREADPY_CACHE")
    nflreadpy_cache_dir: str = Field(
        default=str(Path.cwd() / ".cache" / "nflreadpy"), alias="NFLREADPY_CACHE_DIR"
    )
    nflreadpy_cache_duration: int = Field(default=3600, alias="NFLREADPY_CACHE_DURATION")
    nflreadpy_timeout: int = Field(default=60, alias="NFLREADPY_TIMEOUT")
    nflreadpy_verbose: bool = Field(default=False, alias="NFLREADPY_VERBOSE")

    # --- Helpers -------------------------------------------------------------
    @property
    def accepted_api_keys(self) -> frozenset[str]:
        """All non-empty keys from NFLVERSE_API_KEY(S), whitespace-stripped."""
        raw = f"{self.api_key},{self.api_keys}"
        return frozenset(k.strip() for k in raw.split(",") if k.strip())

    @property
    def ttl_overrides_map(self) -> dict[str, int]:
        """Parsed TTL overrides (`{"volatility.phase": seconds}`)."""
        if not self.ttl_overrides.strip():
            return {}
        try:
            parsed = json.loads(self.ttl_overrides)
        except json.JSONDecodeError as exc:
            msg = f"NFLVERSE_TTL_OVERRIDES is not valid JSON: {exc}"
            raise ValueError(msg) from exc
        if not isinstance(parsed, dict) or not all(
            isinstance(k, str) and isinstance(v, int) and v > 0 for k, v in parsed.items()
        ):
            msg = "NFLVERSE_TTL_OVERRIDES must map strings to positive integers"
            raise ValueError(msg)
        return parsed

    @property
    def mcp_allowed_hosts_list(self) -> list[str] | None:
        return [h.strip() for h in self.mcp_allowed_hosts.split(",") if h.strip()] or None

    @property
    def mcp_allowed_origins_list(self) -> list[str] | None:
        return [o.strip() for o in self.mcp_allowed_origins.split(",") if o.strip()] or None


def apply_runtime_config(settings: Settings) -> None:
    """Push resolved settings into nflreadpy's global configuration.

    Called once at app startup so `.env` values reach the library even when it
    was already imported, and so per-request cache tuning starts from a known
    state.
    """
    os.environ.update(
        {
            "NFLREADPY_CACHE": settings.nflreadpy_cache_mode,
            "NFLREADPY_CACHE_DIR": settings.nflreadpy_cache_dir,
            "NFLREADPY_CACHE_DURATION": str(settings.nflreadpy_cache_duration),
            "NFLREADPY_TIMEOUT": str(settings.nflreadpy_timeout),
            "NFLREADPY_VERBOSE": str(settings.nflreadpy_verbose).lower(),
        }
    )
    try:
        from nflreadpy.config import update_config

        update_config(
            cache_mode=settings.nflreadpy_cache_mode,
            cache_dir=Path(settings.nflreadpy_cache_dir),
            cache_duration=settings.nflreadpy_cache_duration,
            timeout=settings.nflreadpy_timeout,
            verbose=settings.nflreadpy_verbose,
        )
    except ImportError:  # nflreadpy not installed (docs-only contexts)
        pass


@lru_cache
def get_settings() -> Settings:
    return Settings()
