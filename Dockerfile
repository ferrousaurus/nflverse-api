# syntax=docker/dockerfile:1
#
# nflverse-api - FastAPI service for nflverse data (nflreadpy).
#
#   docker build -t nflverse-api .
#   docker run -p 8000:8000 \
#     -e NFLVERSE_API_KEY=<key> \
#     -e REDIS_URL=redis://some-redis:6379/0 \
#     nflverse-api
#
# Or with the full stack (API + Redis): `docker compose up --build`.

# --------------------------------------------------------------------------- #
# Builder: install locked dependencies with uv into a virtualenv
# --------------------------------------------------------------------------- #
FROM python:3.13-slim-bookworm AS builder

# uv, pinned to the version the lockfile was generated with.
# (On Docker Hub as astral/uv; ghcr.io/astral-sh/uv:<version> works too.)
COPY --from=astral/uv:0.12.24 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependency layer: install exactly what uv.lock pins. A stub package is
# enough for the build to succeed, so this layer only rebuilds when the
# lockfile changes.
COPY pyproject.toml uv.lock README.md ./
RUN mkdir -p src/nflverse_api \
    && printf '"""stub package for the dependency-install layer"""\n' > src/nflverse_api/__init__.py \
    && uv sync --frozen --no-dev --no-editable

# Application layer: real sources; the project wheel is rebuilt (deps cached).
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# --------------------------------------------------------------------------- #
# Runtime: slim image, non-root user, virtualenv copied from the builder
# --------------------------------------------------------------------------- #
FROM python:3.13-slim-bookworm

LABEL org.opencontainers.image.title="nflverse-api" \
    org.opencontainers.image.description="FastAPI service exposing nflverse data (via nflreadpy) with Redis caching, Bearer auth and an MCP endpoint" \
    org.opencontainers.image.source="https://github.com/ferrousaurus/nflverse-api" \
    org.opencontainers.image.licenses="MIT"

RUN useradd --create-home --uid 1000 nflverse

COPY --from=builder --chown=nflverse:nflverse /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    # nflreadpy's parquet download cache - mount a volume here to keep it.
    NFLREADPY_CACHE_DIR=/app/.cache/nflreadpy

WORKDIR /app
RUN mkdir -p /app/.cache/nflreadpy \
    && chown -R nflverse:nflverse /app/.cache
USER nflverse

EXPOSE 8000

# No curl in slim images; the healthcheck uses stdlib urllib against the
# public health endpoint (which also reports Redis reachability).
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

CMD ["uvicorn", "nflverse_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
