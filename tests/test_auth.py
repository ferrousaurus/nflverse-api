"""Bearer authentication on REST endpoints and the MCP endpoint."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient


class TestRestAuth:
    def test_missing_header_401(self, client: TestClient) -> None:
        r = client.get("/api/teams")
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == "Bearer"
        assert "Bearer" in r.json()["detail"]

    def test_wrong_scheme_401(self, client: TestClient, auth_headers: dict[str, str]) -> None:
        r = client.get("/api/teams", headers={"Authorization": "Basic dXNlcjpwdw=="})
        assert r.status_code == 401

    def test_wrong_key_401(self, client: TestClient) -> None:
        r = client.get("/api/teams", headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401

    def test_non_ascii_token_does_not_crash(self) -> None:
        # httpx refuses to send non-ASCII headers, so exercise the check directly.
        from fastapi import HTTPException
        from fastapi.security import HTTPAuthorizationCredentials

        from nflverse_api.auth import require_api_key

        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="ünïcödé-tokén")
        with pytest.raises(HTTPException) as exc:
            require_api_key(credentials)
        assert exc.value.status_code == 401

    def test_public_endpoints_need_no_key(self, client: TestClient) -> None:
        for path in ("/", "/api", "/api/health", "/api/openapi.json", "/api/docs"):
            assert client.get(path).status_code == 200, path

    def test_multiple_keys_accepted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from nflverse_api.config import get_settings
        from nflverse_api.main import create_app

        monkeypatch.setenv("NFLVERSE_API_KEY", "key-one")
        monkeypatch.setenv("NFLVERSE_API_KEYS", "key-two,key-three")
        get_settings.cache_clear()
        app = create_app()
        with TestClient(app) as c:
            for key in ("key-one", "key-two", "key-three"):
                r = c.get("/api/teams", headers={"Authorization": f"Bearer {key}"})
                assert r.status_code == 401 or r.status_code == 200  # auth passes; may 502 on redis
                # auth passes if not 401:
                assert r.status_code != 401, key

    @pytest.mark.network
    def test_valid_key_serves_data(self, client: TestClient, auth_headers: dict[str, str]) -> None:
        r = client.get("/api/teams?limit=1", headers=auth_headers)
        assert r.status_code == 200
        assert r.headers["x-cache"] in {"MISS", "HIT", "BYPASS"}
        assert r.json()["data"][0]["team_abbr"]


class TestMcpAuth:
    def _rpc(self, client: TestClient, headers: dict[str, Any] | None = None) -> Any:
        return client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers=headers,
        )

    def test_missing_header_401(self, client: TestClient) -> None:
        assert self._rpc(client).status_code == 401

    def test_wrong_key_401(self, client: TestClient) -> None:
        assert self._rpc(client, {"Authorization": "Bearer nope"}).status_code == 401

    def test_valid_key_lists_tools(self, client: TestClient, auth_headers: dict[str, str]) -> None:
        r = self._rpc(client, auth_headers)
        assert r.status_code == 200
        assert "get_teams" in r.text

    def test_cors_preflight_passes_without_auth(self, client: TestClient) -> None:
        r = client.options(
            "/mcp",
            headers={
                "Origin": "http://localhost:6274",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert r.status_code == 200
        assert r.headers.get("access-control-allow-origin") == "*"

    def test_unknown_path_still_404s(self, client: TestClient) -> None:
        # The auth wrapper only guards /mcp; other unmatched paths keep 404 semantics.
        assert client.get("/definitely-not-a-route").status_code == 404
