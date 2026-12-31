"""Core data service shared by the REST endpoints and MCP tools.

Responsibilities of :class:`DataService`:

1. Resolve and validate the ``seasons`` request against the dataset's
   documented availability.
2. Validate variant parameters (``summary_level``, ``stat_type``, ...) and
   filters against the dataset spec.
3. Check Redis for a cached response; on a miss, run the blocking nflreadpy
   loader in a worker thread (tuning the library's own cache freshness to the
   current NFL calendar phase first).
4. Filter and paginate the Polars DataFrame, wrap it in the response envelope,
   and store the serialized envelope in Redis with the seasonal TTL.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import logging
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import orjson
import polars as pl
from fastapi.concurrency import run_in_threadpool

from .cache import RedisCache
from .config import get_settings
from .datasets import REGISTRY, DatasetSpec
from .errors import BadRequestError, NotFoundError, UpstreamDataError
from .ttl import TTLResult, cache_ttl, upstream_refresh_seconds

__all__ = [
    "DataService",
    "ServiceResponse",
    "build_service",
    "nflverse_snapshot",
    "resolve_seasons",
]

log = logging.getLogger("nflverse_api.service")


# --------------------------------------------------------------------------- #
# nflreadpy upstream-cache tuning
# --------------------------------------------------------------------------- #

_upstream_lock = threading.Lock()
_current_upstream_seconds = -1


def set_upstream_freshness(seconds: int) -> None:
    """Aim nflreadpy's own cache freshness at the TTL policy for this request.

    Concurrent requests with different freshness needs race benignly: the value
    is a hint checked when the library decides whether to re-download.
    """
    global _current_upstream_seconds
    if seconds == _current_upstream_seconds:
        return
    with _upstream_lock:
        _current_upstream_seconds = seconds
        try:
            from nflreadpy.config import update_config

            update_config(cache_duration=seconds)
        except Exception:
            log.debug("Could not update nflreadpy cache_duration", exc_info=True)


# --------------------------------------------------------------------------- #
# Season resolution
# --------------------------------------------------------------------------- #


def _current_season(spec: DatasetSpec) -> int:
    import nflreadpy as nfl

    if spec.season_kind == "roster_season":
        return nfl.get_current_season(roster=True)
    return nfl.get_current_season()


def resolve_seasons(spec: DatasetSpec, raw: list[int | str] | None) -> list[int]:
    """Validate and normalize a ``season`` request into a concrete list.

    ``None`` means "current season"; the string ``"all"`` means every season
    the dataset documents (min_season .. current).
    """
    if spec.season_kind == "none":
        if raw:
            msg = f"Dataset '{spec.dataset_id}' is not season-scoped; do not pass season."
            raise BadRequestError(msg)
        return []
    current = _current_season(spec)
    if raw is None:
        return [current]

    resolved: list[int] = []
    saw_all = False
    for value in raw:
        if isinstance(value, str) and value.strip().lower() == "all":
            saw_all = True
            if spec.min_season is None:
                msg = f"'all' is not supported for '{spec.dataset_id}'; list seasons explicitly."
                raise BadRequestError(msg)
            resolved.extend(range(spec.min_season, current + 1))
            continue
        try:
            resolved.append(int(value))
        except (TypeError, ValueError) as exc:
            msg = f"season must be a 4-digit year or 'all', got {value!r}"
            raise BadRequestError(msg) from exc

    resolved = sorted(set(resolved), reverse=True)
    if not resolved and not saw_all:
        msg = "season must contain at least one year or 'all'."
        raise BadRequestError(msg)
    if spec.min_season is None:
        spec_min, spec_max = (
            1999,
            current,
        )  # every remaining dataset starts 1999 or later
    else:
        spec_min, spec_max = spec.min_season, current
    for season in resolved:
        if not spec_min <= season <= spec_max:
            msg = (
                f"season {season} is out of range for '{spec.dataset_id}' "
                f"(available: {spec_min}..{spec_max})."
            )
            raise BadRequestError(msg)
    return resolved


# --------------------------------------------------------------------------- #
# Variant / filter handling
# --------------------------------------------------------------------------- #


def build_loader_kwargs(
    spec: DatasetSpec, variant: dict[str, str] | None
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Validate variant params and convert them into nflreadpy kwargs."""
    kwargs: dict[str, Any] = {}
    values: list[str] = []
    provided = variant or {}
    for name in provided:
        if name not in spec.variant_map:
            msg = f"Unknown parameter {name!r} for dataset '{spec.dataset_id}'. Allowed: {sorted(spec.variant_map)}"
            raise BadRequestError(msg)
    for vp in spec.variants:
        raw = provided.get(vp.name, vp.default)
        if raw not in vp.choices:
            msg = f"{vp.name} must be one of {list(vp.choices)}, got {raw!r}"
            raise BadRequestError(msg)
        values.append(raw)
        kwargs[vp.name] = raw == "true" if vp.as_bool else raw
    return kwargs, tuple(values)


def _clean_filters(spec: DatasetSpec, filters: dict[str, Any] | None) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for name, value in (filters or {}).items():
        if value is None:
            continue
        if name not in spec.filter_map:
            msg = (
                f"Unknown filter {name!r} for dataset '{spec.dataset_id}'. Allowed: {sorted(spec.filter_map)}"
            )
            raise BadRequestError(msg)
        cleaned[name] = value
    return cleaned


def _apply_filters(df: pl.DataFrame, spec: DatasetSpec, filters: dict[str, Any]) -> pl.DataFrame:
    for name, value in filters.items():
        fs = spec.filter_map[name]
        missing = [col for col in fs.columns if col not in df.columns]
        if missing:
            msg = (
                f"Filter {name!r} is not available for '{spec.dataset_id}' with these "
                f"parameters (missing column(s): {', '.join(missing)})."
            )
            raise BadRequestError(msg)
        if fs.upper and isinstance(value, str):
            value = value.upper()
        if fs.op == "contains":
            expr = pl.col(fs.columns[0]).str.to_lowercase().str.contains(str(value).lower(), literal=True)
        elif len(fs.columns) > 1:
            expr = pl.any_horizontal([pl.col(col) == value for col in fs.columns])
        else:
            expr = pl.col(fs.columns[0]) == value
        df = df.filter(expr)
    return df


def _get_metadata(df: pl.DataFrame) -> dict[str, Any] | None:
    try:
        import nflreadpy as nfl

        metadata = nfl.get_metadata(df)
        return metadata or None
    except Exception:  # noqa: BLE001 - metadata is best-effort
        return None


# --------------------------------------------------------------------------- #
# Loader execution (thread pool)
# --------------------------------------------------------------------------- #


def _call_loader(
    spec: DatasetSpec, seasons: list[int], kwargs: dict[str, Any], upstream_seconds: int
) -> pl.DataFrame:
    import nflreadpy as nfl

    loader = getattr(nfl, spec.loader, None)
    if loader is None:  # pragma: no cover - registry/loader mismatch is a bug
        msg = f"nflreadpy exposes no function '{spec.loader}'"
        raise UpstreamDataError(msg)
    set_upstream_freshness(upstream_seconds)
    try:
        if spec.season_kind == "none":
            return loader(**kwargs)
        return loader(seasons=seasons, **kwargs)
    except ValueError as exc:
        msg = str(exc)
        raise BadRequestError(msg) from exc
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        raise UpstreamDataError(msg) from exc


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ServiceResponse:
    content: bytes  # orjson-serialized envelope
    cache_status: str  # HIT | MISS | BYPASS
    ttl_seconds: int
    meta: dict[str, Any]


def _envelope(
    spec: DatasetSpec,
    seasons: list[int],
    kwargs: dict[str, Any],
    filters: dict[str, Any],
    limit: int | None,
    offset: int,
    total: int,
    rows: list[dict[str, Any]],
    ttl: TTLResult,
    cache_status: str,
    cached_at: datetime,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "meta": {
            "dataset": spec.dataset_id,
            "label": spec.label,
            "description": spec.description,
            "volatility": str(spec.volatility),
            "rows": {
                "matched": total,
                "returned": len(rows),
                "limit": limit,
                "offset": offset,
            },
            "request": {
                "seasons": seasons or None,
                "params": kwargs,
                "filters": filters,
            },
            "cache": {
                "status": cache_status,
                "ttl_seconds": ttl.seconds,
                "ttl_key": ttl.key,
                "cached_at": cached_at.isoformat(timespec="seconds"),
                "expires_at": (cached_at + timedelta(seconds=ttl.seconds)).isoformat(timespec="seconds"),
            },
            "generated_at": cached_at.isoformat(timespec="seconds"),
            "source": {
                "library": "nflreadpy",
                "loader": spec.loader,
                "data_dictionary": spec.data_dictionary or None,
                "nflverse_metadata": metadata,
            },
        },
        "data": rows,
    }


class DataService:
    def __init__(self, cache: RedisCache) -> None:
        self.cache = cache

    async def load(
        self,
        dataset_id: str,
        *,
        seasons: list[int] | None = None,
        variant: dict[str, str] | None = None,
        filters: dict[str, Any] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> ServiceResponse:
        spec = REGISTRY.get(dataset_id)
        if spec is None:
            msg = f"Unknown dataset '{dataset_id}'. Available: {sorted(REGISTRY)}"
            raise NotFoundError(msg)

        resolved_seasons = resolve_seasons(spec, seasons)
        kwargs, variant_values = build_loader_kwargs(spec, variant)
        clean_filters = _clean_filters(spec, filters)
        settings = get_settings()
        ttl = cache_ttl(spec.volatility, overrides=settings.ttl_overrides_map)

        key = self._cache_key(spec, resolved_seasons, kwargs, clean_filters, variant_values, limit, offset)

        # 1. Cache lookup
        cached = await self.cache.get(key)
        if cached is not None and not self.cache.degraded:
            envelope = orjson.loads(cached)
            cache_meta = dict(envelope["meta"]["cache"])
            cached_at = datetime.fromisoformat(cache_meta["cached_at"])
            age = max(0, int((datetime.now(UTC) - cached_at).total_seconds()))
            cache_meta["status"] = "HIT"
            cache_meta["age_seconds"] = age
            envelope["meta"]["cache"] = cache_meta
            return ServiceResponse(
                content=orjson.dumps(envelope),
                cache_status="HIT",
                ttl_seconds=ttl.seconds,
                meta=envelope["meta"],
            )

        # 2. Fresh load (blocking work off the event loop)
        status = "BYPASS" if self.cache.degraded else "MISS"
        df = await run_in_threadpool(
            _call_loader,
            spec,
            resolved_seasons,
            kwargs,
            upstream_refresh_seconds(ttl.seconds),
        )
        df = _apply_filters(df, spec, clean_filters)
        total = df.height
        page = df.slice(offset, limit) if limit is not None else df.slice(offset)
        rows = page.to_dicts()
        metadata = await run_in_threadpool(_get_metadata, df)

        now = datetime.now(UTC)
        envelope = _envelope(
            spec,
            resolved_seasons,
            kwargs,
            clean_filters,
            limit,
            offset,
            total,
            rows,
            ttl,
            status,
            now,
            metadata,
        )
        content = orjson.dumps(envelope)

        # 3. Store (no-op when degraded)
        await self.cache.set(key, content.decode("utf-8"), ttl.seconds)

        return ServiceResponse(
            content=content,
            cache_status=status,
            ttl_seconds=ttl.seconds,
            meta=envelope["meta"],
        )

    def _cache_key(
        self,
        spec: DatasetSpec,
        seasons: list[int],
        kwargs: dict[str, Any],
        filters: dict[str, Any],
        variant_values: tuple[str, ...],
        limit: int | None,
        offset: int,
    ) -> str:
        canonical = orjson.dumps(
            {
                "dataset": spec.dataset_id,
                "loader": spec.loader,
                "seasons": seasons,
                "variant": dict(zip([v.name for v in spec.variants], variant_values)),
                "filters": {k: str(v) for k, v in sorted(filters.items())},
                "kwargs": {k: str(v) for k, v in sorted(kwargs.items())},
                "limit": limit,
                "offset": offset,
            },
            option=orjson.OPT_SORT_KEYS,
        )
        digest = hashlib.sha256(canonical).hexdigest()[:40]
        return f"{get_settings().cache_prefix}:resp:{spec.dataset_id}:{digest}"


def build_service(cache: RedisCache) -> DataService:
    return DataService(cache)


def nflverse_snapshot() -> dict[str, Any]:
    """Library version + current season/week (cheap, pure date math)."""
    import nflreadpy as nfl

    return {
        "library": "nflreadpy",
        "version": importlib.metadata.version("nflreadpy"),
        "current_season": nfl.get_current_season(),
        "current_roster_season": nfl.get_current_season(roster=True),
        "current_week_approx": nfl.get_current_week(use_date=True),
    }
