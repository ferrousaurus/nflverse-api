"""Public routes: documentation page, API index, and health check.

These do not wrap nflverse data, so they do not require authorization.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .. import __version__
from ..cache import RedisCache
from ..calendar import calendar_snapshot
from ..datasets import REGISTRY
from ..docs_page import get_docs_page
from ..service import nflverse_snapshot

router = APIRouter(include_in_schema=False)


@router.get("/", response_class=HTMLResponse, summary="Documentation")
async def docs(request: Request) -> HTMLResponse:
    """Full HTML documentation: endpoints, parameters, data shapes, caching."""
    return HTMLResponse(await get_docs_page(request.app))


openapi_router = APIRouter(tags=["meta"])


@openapi_router.get("/api", summary="API index")
async def api_index() -> dict[str, Any]:
    """Machine-readable index of the API (public; no data)."""
    datasets = [
        {
            "dataset": spec.dataset_id,
            "label": spec.label,
            "volatility": str(spec.volatility),
            "loader": spec.loader,
            "data_dictionary": spec.data_dictionary,
            "min_season": spec.min_season,
            "season_scoped": spec.season_kind != "none",
        }
        for spec in REGISTRY.values()
    ]
    return {
        "name": "nflverse-api",
        "version": __version__,
        "description": "NFL data from nflverse via nflreadpy, cached in Redis.",
        "authentication": {
            "type": "http bearer",
            "required_for": "/api/* data endpoints and /mcp",
            "example": "Authorization: Bearer <key>",
        },
        "documentation": {
            "html": "/",
            "openapi": "/api/openapi.json",
            "swagger_ui": "/api/docs",
            "redoc": "/api/redoc",
        },
        "mcp": {
            "endpoint": "/mcp",
            "transport": "streamable http (stateless)",
            "authentication": "Authorization: Bearer <key>",
        },
        "datasets": datasets,
    }


@openapi_router.get("/api/health", summary="Health check")
async def health(request: Request) -> dict[str, Any]:
    """Liveness/readiness: Redis reachability and NFL calendar context."""
    cache: RedisCache = request.app.state.cache
    redis_ok = await cache.ping()
    return {
        "status": "ok" if redis_ok else "degraded",
        "version": __version__,
        "redis": cache.status(),
        "calendar": calendar_snapshot(),
        "nflverse": nflverse_snapshot(),
    }
