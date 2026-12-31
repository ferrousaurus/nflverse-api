"""nflverse-api: FastAPI service exposing nflverse data via nflreadpy.

REST endpoints under ``/api`` (Bearer auth), HTML documentation at ``/``, an
OpenAPI spec at ``/api/openapi.json``, and MCP tools at ``/mcp`` - all cached
in Redis with NFL-calendar-aware TTLs.
"""

from __future__ import annotations

from importlib import metadata as _metadata

try:
    __version__ = _metadata.version("nflverse-api")
except _metadata.PackageNotFoundError:  # running from source without install
    __version__ = "0.1.0.dev0"

__all__ = ["__version__"]
