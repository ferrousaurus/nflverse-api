"""Redis-backed response cache with graceful degradation.

When Redis is unreachable the cache degrades: responses are computed fresh and
served with `X-Cache: BYPASS` (configurable via ``CACHE_BYPASS_ON_ERROR=false``
to make Redis a hard dependency instead).
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis

from .config import get_settings
from .errors import ServiceUnavailableError

__all__ = ["RedisCache"]

log = logging.getLogger("nflverse_api.cache")

_DEGRADED_SECONDS = 30  # time an outage is remembered (and re-warning suppressed)
_WARN_EVERY_SECONDS = 60.0


class RedisCache:
    """Thin async wrapper around redis-py used for response caching."""

    def __init__(self, url: str, *, bypass_on_error: bool = True) -> None:
        self._url = url
        self._bypass = bypass_on_error
        self._client = aioredis.from_url(
            url,
            decode_responses=True,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
        )
        self._degraded_until = 0.0
        self._last_warn = 0.0
        self.last_error: str | None = None
        self.last_error_at: str | None = None

    # --- state ---------------------------------------------------------------
    @property
    def degraded(self) -> bool:
        return time.monotonic() < self._degraded_until

    def status(self) -> dict[str, Any]:
        return {
            "url": self._url,
            "available": not self.degraded,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
        }

    def _record_failure(self, exc: Exception) -> None:
        self.last_error = f"{type(exc).__name__}: {exc}"
        self.last_error_at = datetime.now(UTC).isoformat(timespec="seconds")
        self._degraded_until = time.monotonic() + _DEGRADED_SECONDS
        if time.monotonic() - self._last_warn >= _WARN_EVERY_SECONDS:
            self._last_warn = time.monotonic()
            if self._bypass:
                log.warning("Redis unavailable (%s); serving without cache.", self.last_error)
            else:
                log.error("Redis unavailable (%s); requests will fail (503).", self.last_error)

    def _fail(self, exc: Exception) -> None:
        """Raise or degrade depending on CACHE_BYPASS_ON_ERROR."""
        self._record_failure(exc)
        if not self._bypass:
            raise ServiceUnavailableError(f"Redis unavailable: {self.last_error}") from exc

    # --- operations -------------------------------------------------------------
    async def get(self, key: str) -> str | None:
        try:
            return await self._client.get(key)
        except aioredis.RedisError as exc:
            self._fail(exc)
            return None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            await self._client.setex(key, ttl_seconds, value)
        except aioredis.RedisError as exc:
            self._fail(exc)

    async def ping(self) -> bool:
        try:
            return bool(await self._client.ping())
        except aioredis.RedisError as exc:
            self._record_failure(exc)
            return False

    async def aclose(self) -> None:
        try:
            await self._client.aclose()
        except aioredis.RedisError:  # pragma: no cover - best effort shutdown
            pass


def build_cache() -> RedisCache:
    settings = get_settings()
    return RedisCache(settings.redis_url, bypass_on_error=settings.cache_bypass_on_error)
