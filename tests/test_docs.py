"""Docs page and OpenAPI coverage: no drift between routes, docs and spec."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nflverse_api.datasets import REGISTRY
from nflverse_api.docs_page import _iter_api_routes


def test_every_data_route_is_documented(client: TestClient) -> None:
    page = client.get("/").text
    routes = [r for r in _iter_api_routes(client.app) if r.path.startswith("/api/")]
    data_routes = [r for r in routes if r.path not in ("/api", "/api/health")]
    assert len(data_routes) == 21
    for route in data_routes:
        assert route.path in page, f"{route.path} missing from docs page"


def test_every_dataset_has_a_docs_section(client: TestClient) -> None:
    page = client.get("/").text
    for spec in REGISTRY.values():
        assert f'id="endpoint-{spec.dataset_id}"' in page
        # the extracted schema (real column list) is rendered
        assert "Columns (" in page


def test_docs_page_mentions_auth_caching_mcp(client: TestClient) -> None:
    page = client.get("/").text
    assert "Authorization: Bearer" in page
    assert "X-Cache" in page
    assert "POST /mcp" in page
    assert "ttl" in page.lower()


def test_openapi_lists_all_paths_with_bearer(client: TestClient) -> None:
    spec = client.get("/api/openapi.json").json()
    assert spec["openapi"].startswith("3.")
    assert "HTTPBearer" in spec["components"]["securitySchemes"]
    paths = {p for p in spec["paths"] if p not in ("/api", "/api/health")}
    assert len(paths) == 21
    # every data operation declares the security requirement
    for path, ops in spec["paths"].items():
        if path in ("/api", "/api/health"):
            continue
        for op in ops.values():
            if isinstance(op, dict) and "responses" in op:
                assert op.get("security"), f"{path} missing security requirement"


@pytest.mark.network
def test_mcp_tools_listed_on_docs_page(client: TestClient) -> None:
    page = client.get("/").text
    for tool in ("get_teams", "get_plays", "get_team_stats"):
        assert tool in page
