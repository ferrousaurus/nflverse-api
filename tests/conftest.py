"""Shared test fixtures: isolated settings and a fresh app per test."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from nflverse_api.config import get_settings
from nflverse_api.main import create_app


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give every test a predictable environment and uncached settings."""
    monkeypatch.setenv("NFLVERSE_API_KEY", "test-key-123")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:59999/0")  # nothing listens here
    monkeypatch.setenv("NFLREADPY_VERBOSE", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    """App client with lifespan (Redis unreachable -> cache BYPASS by default).

    base_url matters: the MCP endpoint's DNS-rebinding protection rejects the
    TestClient default Host header ('testserver') with 421.
    """
    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-key-123"}
