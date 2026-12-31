"""MCP server: the same datasets, exposed as tools at ``POST /mcp``.

Each FastAPI app gets its own :class:`MCPServer` instance (and therefore its
own session manager, which can only run once per instance). The server uses
the Streamable HTTP transport in stateless mode, mounted into the FastAPI app
at ``/`` (the SDK route itself is ``/mcp``), wrapped in a pure-ASGI Bearer-auth
middleware so MCP clients authenticate exactly like REST clients, and in CORS
so browser-based clients (Inspector) work.

FastAPI dependencies do not run for mounted apps, which is why authentication
is implemented as ASGI middleware here.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any

import orjson
from mcp.server import MCPServer
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import get_settings
from .datasets import GAME_ID_PATTERN
from .service import DataService

__all__ = ["bind_service", "create_mcp_stack", "get_bound_service"]

log = logging.getLogger("nflverse_api.mcp")

_service: DataService | None = None


def bind_service(service: DataService) -> None:
    """Inject the shared DataService (called once at app startup)."""
    global _service
    _service = service


def get_bound_service() -> DataService | None:
    return _service


async def _load(
    dataset_id: str,
    *,
    seasons: list[int | str] | None = None,
    variant: dict[str, str] | None = None,
    filters: dict[str, Any] | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    if _service is None:
        msg = "Service not initialized"
        raise RuntimeError(msg)
    response = await _service.load(
        dataset_id,
        seasons=seasons,
        variant=variant,
        filters=filters,
        limit=limit,
        offset=offset,
    )
    return orjson.loads(response.content)


# --------------------------------------------------------------------------- #
# Tool implementations (registered per server instance below)
# --------------------------------------------------------------------------- #


async def get_teams(current: bool = True, limit: int = 1000, offset: int = 0) -> dict[str, Any]:
    """Load NFL teams (current franchises, or all-time with current=false)."""
    return await _load(
        "teams",
        variant={"current": "true" if current else "false"},
        limit=limit,
        offset=offset,
    )


async def get_team_stats(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    summary_level: str = "week",
    week: int | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load team stats. summary_level: week | reg | post | reg+post."""
    return await _load(
        "team_stats",
        seasons=["all"] if all_seasons else seasons,
        variant={"summary_level": summary_level},
        filters={"team": team, "week": week},
        limit=limit,
        offset=offset,
    )


async def get_rosters(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    position: str | None = None,
    limit: int = 2000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load rosters; defaults to the current roster season."""
    return await _load(
        "rosters",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team, "position": position},
        limit=limit,
        offset=offset,
    )


async def get_players(
    position: str | None = None,
    team: str | None = None,
    status: str | None = None,
    search: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Search the player database; `search` matches a substring of the name."""
    return await _load(
        "players",
        filters={
            "position": position,
            "team": team,
            "status": status,
            "search": search,
        },
        limit=limit,
        offset=offset,
    )


async def get_player_stats(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    player_id: str | None = None,
    team: str | None = None,
    position: str | None = None,
    summary_level: str = "week",
    week: int | None = None,
    limit: int = 2000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load player stats; filter by GSIS player_id (e.g. 00-0034741)."""
    return await _load(
        "player_stats",
        seasons=["all"] if all_seasons else seasons,
        variant={"summary_level": summary_level},
        filters={
            "player_id": player_id,
            "team": team,
            "position": position,
            "week": week,
        },
        limit=limit,
        offset=offset,
    )


async def get_schedules(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    week: int | None = None,
    team: str | None = None,
    game_type: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load schedules; `team` matches home or away. Use game_id for get_plays."""
    return await _load(
        "schedules",
        seasons=["all"] if all_seasons else seasons,
        filters={"week": week, "team": team, "game_type": game_type},
        limit=limit,
        offset=offset,
    )


async def get_plays(game_id: str, limit: int = 2000, offset: int = 0) -> dict[str, Any]:
    """Load every play of a game; 372 columns of detail per play."""
    game_id = game_id.upper()
    if not GAME_ID_PATTERN.match(game_id):
        msg = f"game_id must look like 2026_01_KC_BAL, got {game_id!r}"
        raise ValueError(msg)
    season = int(game_id.split("_", 1)[0])
    return await _load(
        "pbp",
        seasons=[season],
        filters={"game_id": game_id},
        limit=limit,
        offset=offset,
    )


async def get_snap_counts(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    week: int | None = None,
    position: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load snap counts."""
    return await _load(
        "snap_counts",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team, "week": week, "position": position},
        limit=limit,
        offset=offset,
    )


async def get_injuries(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    week: int | None = None,
    position: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load injury reports."""
    return await _load(
        "injuries",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team, "week": week, "position": position},
        limit=limit,
        offset=offset,
    )


async def get_depth_charts(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    position: str | None = None,
    limit: int = 500,
    offset: int = 0,
) -> dict[str, Any]:
    """Load depth charts. This dataset is very large; always pass `team`."""
    return await _load(
        "depth_charts",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team, "position": position},
        limit=limit,
        offset=offset,
    )


async def get_draft_picks(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    round_number: int | None = None,
    position: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load draft picks; `team` is the drafting team."""
    return await _load(
        "draft_picks",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team, "round": round_number, "position": position},
        limit=limit,
        offset=offset,
    )


async def get_transactions(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    transaction_type: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load transactions; `team` matches origin or destination."""
    return await _load(
        "transactions",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team, "transaction_type": transaction_type},
        limit=limit,
        offset=offset,
    )


async def get_trades(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    team: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load trades; `team` matches gave or received."""
    return await _load(
        "trades",
        seasons=["all"] if all_seasons else seasons,
        filters={"team": team},
        limit=limit,
        offset=offset,
    )


async def get_nextgen_stats(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    stat_type: str = "passing",
    team: str | None = None,
    week: int | None = None,
    position: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load Next Gen Stats; stat_type: passing | receiving | rushing."""
    return await _load(
        "nextgen_stats",
        seasons=["all"] if all_seasons else seasons,
        variant={"stat_type": stat_type},
        filters={"team": team, "week": week, "position": position},
        limit=limit,
        offset=offset,
    )


async def get_espn_qbr(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    summary_type: str = "season",
    team: str | None = None,
    week: int | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load QBR; summary_type: season | week (week only supports the week filter)."""
    return await _load(
        "espn_qbr",
        seasons=["all"] if all_seasons else seasons,
        variant={"summary_type": summary_type},
        filters={"team": team, "week": week},
        limit=limit,
        offset=offset,
    )


async def get_pfr_advstats(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    stat_type: str = "pass",
    summary_level: str = "week",
    team: str | None = None,
    week: int | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load PFR advanced stats; stat_type: pass | rush | rec | def."""
    return await _load(
        "pfr_advstats",
        seasons=["all"] if all_seasons else seasons,
        variant={"stat_type": stat_type, "summary_level": summary_level},
        filters={"team": team, "week": week},
        limit=limit,
        offset=offset,
    )


async def get_combine(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    position: str | None = None,
    search: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load combine results; `search` matches a substring of the player name."""
    return await _load(
        "combine",
        seasons=["all"] if all_seasons else seasons,
        filters={"position": position, "search": search},
        limit=limit,
        offset=offset,
    )


async def get_contracts(
    team: str | None = None,
    position: str | None = None,
    active: bool | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load contracts; active=true keeps only currently-active contracts."""
    return await _load(
        "contracts",
        filters={"team": team, "position": position, "active": active},
        limit=limit,
        offset=offset,
    )


async def get_officials(
    seasons: list[int] | None = None,
    all_seasons: bool = False,
    game_id: str | None = None,
    week: int | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> dict[str, Any]:
    """Load officials by season, week or game."""
    return await _load(
        "officials",
        seasons=["all"] if all_seasons else seasons,
        filters={"game_id": game_id, "week": week},
        limit=limit,
        offset=offset,
    )


_TOOLS: list[tuple[Any, str]] = [
    (
        get_teams,
        "NFL team directory: abbreviations, names, conference, division, colors, logos.",
    ),
    (
        get_team_stats,
        "Game and season team statistics since 1999 (passing, rushing, defense, kicking...).",
    ),
    (
        get_rosters,
        "Team rosters by season (players, positions, jerseys, statuses, cross-site ids).",
    ),
    (
        get_players,
        "Player database by GSIS id with cross-references (ESPN, PFR, Sleeper, ...).",
    ),
    (
        get_player_stats,
        "Player game and season statistics since 1999, including fantasy points.",
    ),
    (
        get_schedules,
        "Game schedules and results since 1999, with scores, lines and stadium info.",
    ),
    (
        get_plays,
        "Play-by-play for one game, by nflverse game_id (e.g. 2026_01_KC_BAL).",
    ),
    (
        get_snap_counts,
        "Offense/defense/special-teams snap counts by player and game, since 2012.",
    ),
    (get_injuries, "Weekly injury reports and practice participation since 2009."),
    (
        get_depth_charts,
        "Depth chart slots by team since 2001 (ESPN-sourced). Filter by team!",
    ),
    (get_draft_picks, "NFL draft picks since 1980 with career outcomes."),
    (
        get_transactions,
        "League transactions since 1990: signings, releases, trades, waivers, IR...",
    ),
    (get_trades, "Player and pick trades since 2002."),
    (
        get_nextgen_stats,
        "NFL Next Gen Stats since 2016 (air yards, time to throw, aggressiveness...).",
    ),
    (get_espn_qbr, "ESPN Total QBR since 2006, season-level or weekly."),
    (
        get_pfr_advstats,
        "Pro Football Reference advanced stats since 2018 (drops, pressures, blitzes...).",
    ),
    (get_combine, "NFL Scouting Combine results since 2000 (measurables and drills)."),
    (
        get_contracts,
        "OverTheCap contract data: value, APY, guarantees, season history.",
    ),
    (get_officials, "Game officials per game since 2001 (referee, umpire, ...)."),
]


# --------------------------------------------------------------------------- #
# Transport: Bearer auth + CORS around the streamable-http app
# --------------------------------------------------------------------------- #


class McpBearerAuthMiddleware:
    """Pure-ASGI Bearer check for the MCP endpoint.

    Applies only to the MCP route; any other unmatched path simply falls
    through to the mounted app (which 404s) so route existence isn't leaked.
    CORS preflight (OPTIONS) is answered by the outer CORSMiddleware and never
    reaches this check.
    """

    def __init__(self, app: ASGIApp, path: str = "/mcp") -> None:
        self.app = app
        self.path = path.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        is_mcp_route = scope["type"] == "http" and scope.get("path", "").rstrip("/") == self.path
        if is_mcp_route and not self._authorized(scope):
            await self._unauthorized(send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _authorized(scope: Scope) -> bool:
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope.get("headers", [])
        }
        scheme, _, token = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return False
        keys = get_settings().accepted_api_keys
        if not keys:
            return False
        return any(hmac.compare_digest(key.encode(), token.encode()) for key in keys)

    @staticmethod
    async def _unauthorized(send: Send) -> None:
        body = orjson.dumps({"detail": "Missing credentials. Send 'Authorization: Bearer <key>'."})
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def create_mcp_stack() -> tuple[MCPServer, ASGIApp]:
    """A fresh MCP server and its auth+CORS-wrapped ASGI app.

    Returns a new server every call because the Streamable HTTP session
    manager can only be run once per instance - each app (and each test) gets
    its own. The FastAPI lifespan must run ``server.session_manager.run()``.
    """
    server = MCPServer(
        name="nflverse",
        title="nflverse data",
        description=(
            "NFL data from nflverse: teams, players, schedules, stats, injuries, "
            "draft, contracts and play-by-play."
        ),
        instructions=(
            "Every tool returns an envelope {meta, data}. meta.rows.matched is the "
            "total number of matching rows; data holds at most `limit` rows - "
            "increase limit or page with offset to fetch more. meta.cache reports "
            "how the response was cached. Seasons default to the current NFL "
            "season; pass all_seasons=true for history. Use get_schedules to find "
            "game_ids for get_plays."
        ),
    )
    for fn, description in _TOOLS:
        server.tool(description=description)(fn)

    settings = get_settings()
    transport_security = None
    if settings.mcp_allowed_hosts_list or settings.mcp_allowed_origins_list:
        from mcp.server.transport_security import TransportSecuritySettings

        transport_security = TransportSecuritySettings(
            allowed_hosts=settings.mcp_allowed_hosts_list,
            allowed_origins=settings.mcp_allowed_origins_list,
        )
    app: Starlette = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=transport_security,
    )
    stack = CORSMiddleware(
        McpBearerAuthMiddleware(app),
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return server, stack
