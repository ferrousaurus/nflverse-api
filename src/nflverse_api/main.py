"""FastAPI application factory and ASGI entry point.

Run locally with:

    uv run uvicorn nflverse_api.main:app --reload

The app layout:

- ``/``                  HTML documentation (public)
- ``/api``               machine-readable index (public)
- ``/api/health``        health check (public)
- ``/api/...``           data endpoints (Bearer auth required)
- ``/api/openapi.json``, ``/api/docs``, ``/api/redoc``   OpenAPI spec (public)
- ``/mcp``               MCP tools over Streamable HTTP (Bearer auth required)
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import __version__, mcp_server
from .cache import build_cache
from .config import apply_runtime_config, get_settings
from .datasets import REGISTRY
from .routers import data as data_router
from .routers import root as root_router
from .service import build_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("nflverse_api")


def _openapi_tags() -> list[dict[str, str]]:
    tags = [
        {
            "name": "meta",
            "description": "Public metadata: API index and health check (no authentication).",
        }
    ]
    for spec in REGISTRY.values():
        tags.append(
            {
                "name": spec.dataset_id,
                "description": f"{spec.label}: {spec.description}",
            }
        )
    return tags


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.ttl_overrides_map  # fails fast on invalid NFLVERSE_TTL_OVERRIDES JSON
    apply_runtime_config(settings)
    if not settings.accepted_api_keys:
        log.warning(
            "No API keys configured (set NFLVERSE_API_KEY or NFLVERSE_API_KEYS); "
            "all data endpoints and /mcp will reject requests with 401."
        )
    cache = build_cache()
    app.state.cache = cache
    app.state.service = build_service(cache)
    mcp_server.bind_service(app.state.service)
    if not await cache.ping():
        level = log.warning if settings.cache_bypass_on_error else log.error
        level("Redis is not reachable at %s", settings.redis_url)
    log.info(
        "nflverse-api %s ready (nflreadpy cache dir: %s)",
        __version__,
        settings.nflreadpy_cache_dir,
    )
    # The MCP session manager must run for the lifetime of the host app: a
    # mounted sub-app's own lifespan never runs.
    async with app.state.mcp_server.session_manager.run():
        try:
            yield
        finally:
            await cache.aclose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="nflverse API",
        version=__version__,
        description=(
            "NFL data from [nflverse](https://github.com/nflverse) via "
            "[nflreadpy](https://github.com/nflverse/nflreadpy), cached in Redis. "
            "Data endpoints require `Authorization: Bearer <key>`. Full HTML "
            "documentation with data shapes: `/`."
        ),
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_tags=_openapi_tags(),
    )
    app.include_router(root_router.router)  # "/" docs page (hidden from OpenAPI)
    app.include_router(root_router.openapi_router)  # /api index + health
    app.include_router(data_router.router)  # /api/* data (auth required)
    # Each app gets its own MCP server (session managers run once per instance).
    server, stack = mcp_server.create_mcp_stack()
    app.state.mcp_server = server
    # Mounted last: Mount("/") receives every path no earlier route matched,
    # and the MCP route itself lives at /mcp.
    app.mount("/", stack)
    return app


app = create_app()
