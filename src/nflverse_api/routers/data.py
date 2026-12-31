"""Authenticated REST endpoints wrapping nflreadpy, one resource per dataset.

Every route here requires `Authorization: Bearer <key>`. Parameters are
declared explicitly so the OpenAPI spec - and the docs page, which is
generated from this app's routes - documents them without drift.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from ..auth import require_api_key
from ..datasets import DEFAULT_LIMIT, GAME_ID_PATTERN, MAX_LIMIT
from ..errors import BadRequestError, NotFoundError
from ..service import DataService, ServiceResponse

__all__ = ["get_service", "router"]

router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_api_key)],
)


def get_service(request: Request) -> DataService:
    return request.app.state.service


# --------------------------------------------------------------------------- #
# Shared query-parameter factories (fresh Query instances per route)
# --------------------------------------------------------------------------- #


def seasons_q(note: str = "") -> Any:
    description = (
        "Seasons to load. Repeat for several (?season=2023&season=2024) or pass "
        "'all' for every available season. Defaults to the current NFL season."
    )
    if note:
        description += " " + note
    return Query(None, description=description)


def limit_q() -> Any:
    return Query(
        DEFAULT_LIMIT,
        ge=1,
        le=MAX_LIMIT,
        description="Page size (1-10000). meta.rows.matched always reports the total number of matching rows.",
    )


def offset_q() -> Any:
    return Query(0, ge=0, description="Rows to skip (use with limit to page through results).")


def team_q(description: str) -> Any:
    return Query(None, min_length=2, max_length=4, description=description)


def week_q() -> Any:
    return Query(
        None,
        ge=1,
        le=22,
        description="Game week (1-18 regular season, 1-5 postseason).",
    )


def position_q() -> Any:
    return Query(None, description="Position, e.g. QB, RB, WR, TE, LB, CB.")


def _data(sr: ServiceResponse) -> Response:
    return Response(
        content=sr.content,
        media_type="application/json",
        headers={"X-Cache": sr.cache_status, "X-Cache-TTL": str(sr.ttl_seconds)},
    )


def _one_or_404(sr: ServiceResponse, message: str) -> Response:
    if sr.meta["rows"]["matched"] == 0:
        raise NotFoundError(message)
    return _data(sr)


TeamAbbr = Annotated[
    str,
    Path(
        description="Team abbreviation, e.g. KC (see GET /api/teams).",
        min_length=2,
        max_length=4,
    ),
]
PlayerId = Annotated[
    str,
    Path(
        description="GSIS player id, e.g. 00-0034741 (see GET /api/players).",
        min_length=5,
        max_length=16,
    ),
]
GameId = Annotated[
    str,
    Path(
        description="Game id, e.g. 2026_01_KC_BAL - season_week_away_home (see GET /api/schedules).",
        min_length=11,
        max_length=20,
    ),
]


# --------------------------------------------------------------------------- #
# Teams
# --------------------------------------------------------------------------- #


@router.get("/teams", tags=["teams"], summary="List NFL teams")
async def list_teams(
    service: DataService = Depends(get_service),
    current: bool = Query(
        True,
        description="true: only franchises playing this season; false: includes defunct teams (SD, OAK, STL...).",
    ),
    team: str | None = team_q("Team abbreviation, e.g. KC."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Team directory: abbreviations, names, conference, division, colors, logos."""
    sr = await service.load(
        "teams",
        variant={"current": "true" if current else "false"},
        filters={"team": team},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/teams/{teamAbbr}", tags=["teams"], summary="Get one team")
async def get_team(
    teamAbbr: TeamAbbr,
    service: DataService = Depends(get_service),
) -> Response:
    """A single team's directory entry (searched across all-time teams)."""
    sr = await service.load(
        "teams",
        variant={"current": "false"},
        filters={"team": teamAbbr},
    )
    return _one_or_404(sr, f"Unknown team abbreviation {teamAbbr!r}. See GET /api/teams.")


@router.get(
    "/teams/{teamAbbr}/stats",
    tags=["team_stats"],
    summary="Team statistics for one team",
)
async def get_team_stats(
    teamAbbr: TeamAbbr,
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    summary_level: Literal["week", "reg", "post", "reg+post"] = Query(
        "week",
        description="Granularity: per-game (week) or season totals (reg, post, reg+post).",
    ),
    week: int | None = week_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Team-level statistics (passing, rushing, receiving, defense, kicking...) for one team."""
    sr = await service.load(
        "team_stats",
        seasons=season,
        variant={"summary_level": summary_level},
        filters={"team": teamAbbr, "week": week},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/teams/{teamAbbr}/roster", tags=["rosters"], summary="Roster for one team")
async def get_team_roster(
    teamAbbr: TeamAbbr,
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(
        "Rosters are keyed by roster year (rolls over in mid-March)."
    ),
    position: str | None = position_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """The team's roster (players, positions, jerseys, statuses, ids)."""
    sr = await service.load(
        "rosters",
        seasons=season,
        filters={"team": teamAbbr, "position": position},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


# --------------------------------------------------------------------------- #
# Players
# --------------------------------------------------------------------------- #


@router.get("/players", tags=["players"], summary="Search the player database")
async def list_players(
    service: DataService = Depends(get_service),
    player_id: str | None = Query(None, description="GSIS player id, e.g. 00-0034741."),
    position: str | None = position_q(),
    team: str | None = team_q("Current team abbreviation, e.g. KC."),
    status: str | None = Query(None, description="NFL status, e.g. ACT, INA, RET."),
    search: str | None = Query(
        None,
        min_length=2,
        description="Case-insensitive substring of the player's name.",
    ),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Player database keyed by GSIS id, cross-referenced with ESPN/PFR/PFF/Sleeper ids."""
    sr = await service.load(
        "players",
        filters={
            "player_id": player_id,
            "position": position,
            "team": team,
            "status": status,
            "search": search,
        },
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/players/{playerId}", tags=["players"], summary="Get one player")
async def get_player(
    playerId: PlayerId,
    service: DataService = Depends(get_service),
) -> Response:
    """A single player's database entry."""
    sr = await service.load("players", filters={"player_id": playerId})
    return _one_or_404(sr, f"No player with gsis_id {playerId!r}. See GET /api/players.")


@router.get(
    "/players/{playerId}/stats",
    tags=["player_stats"],
    summary="Statistics for one player",
)
async def get_player_stats(
    playerId: PlayerId,
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    summary_level: Literal["week", "reg", "post", "reg+post"] = Query(
        "week",
        description="Granularity: per-game (week) or season totals (reg, post, reg+post).",
    ),
    week: int | None = week_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Player-level statistics, including fantasy points (standard and PPR)."""
    sr = await service.load(
        "player_stats",
        seasons=season,
        variant={"summary_level": summary_level},
        filters={"player_id": playerId, "week": week},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


# --------------------------------------------------------------------------- #
# Games
# --------------------------------------------------------------------------- #


@router.get("/schedules", tags=["schedules"], summary="Game schedules and results")
async def list_schedules(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    week: int | None = week_q(),
    team: str | None = team_q("Team abbreviation; matches games where the team is home OR away."),
    game_type: Literal["REG", "PRE", "POST"] | None = Query(None, description="Game type."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Schedule and results: game ids, kickoffs, scores, lines, stadium info."""
    sr = await service.load(
        "schedules",
        seasons=season,
        filters={"week": week, "team": team, "game_type": game_type},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/games/{gameId}/plays", tags=["pbp"], summary="Play-by-play for one game")
async def get_game_plays(
    gameId: GameId,
    service: DataService = Depends(get_service),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Every play of one game (372 columns). The season is derived from the game id."""
    game_id = gameId.upper()
    if not GAME_ID_PATTERN.match(game_id):
        msg = f"gameId must look like 2026_01_KC_BAL, got {gameId!r}"
        raise BadRequestError(msg)
    season = int(game_id.split("_", 1)[0])
    sr = await service.load(
        "pbp",
        seasons=[season],
        filters={"game_id": game_id},
        limit=limit,
        offset=offset,
    )
    return _one_or_404(
        sr,
        f"No play-by-play found for game {game_id!r}; it may not exist, or has not been played yet.",
    )


# --------------------------------------------------------------------------- #
# Weekly-status collections
# --------------------------------------------------------------------------- #


@router.get("/snap-counts", tags=["snap_counts"], summary="Snap counts")
async def list_snap_counts(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    team: str | None = team_q("Team abbreviation, e.g. KC."),
    week: int | None = week_q(),
    position: str | None = position_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Offense/defense/special-teams snap counts and percentages by player and game."""
    sr = await service.load(
        "snap_counts",
        seasons=season,
        filters={"team": team, "week": week, "position": position},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/injuries", tags=["injuries"], summary="Injury reports")
async def list_injuries(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q("Injuries are keyed by roster year."),
    team: str | None = team_q("Team abbreviation, e.g. KC."),
    week: int | None = week_q(),
    position: str | None = position_q(),
    player_id: str | None = Query(None, description="GSIS player id, e.g. 00-0034741."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Weekly injury reports and practice participation."""
    sr = await service.load(
        "injuries",
        seasons=season,
        filters={
            "team": team,
            "week": week,
            "position": position,
            "player_id": player_id,
        },
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/depth-charts", tags=["depth_charts"], summary="Depth charts")
async def list_depth_charts(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q("Depth charts are keyed by roster year."),
    team: str | None = team_q("Team abbreviation, e.g. KC. Strongly recommended: this dataset is large."),
    position: str | None = Query(None, description="Position abbreviation, e.g. QB."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Depth chart slots by team (formation, position group, slot, rank)."""
    sr = await service.load(
        "depth_charts",
        seasons=season,
        filters={"team": team, "position": position},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


# --------------------------------------------------------------------------- #
# League business
# --------------------------------------------------------------------------- #


@router.get("/draft/picks", tags=["draft_picks"], summary="Draft picks")
async def list_draft_picks(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    team: str | None = team_q("Drafting team abbreviation, e.g. KC."),
    round: int | None = Query(None, ge=1, le=7, description="Draft round (1-7)."),
    position: str | None = position_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """NFL draft picks with draft position and career outcomes."""
    sr = await service.load(
        "draft_picks",
        seasons=season,
        filters={"team": team, "round": round, "position": position},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/transactions", tags=["transactions"], summary="Transactions")
async def list_transactions(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q("Transactions are keyed by roster year."),
    team: str | None = team_q("Team abbreviation; matches the origin OR destination team."),
    transaction_type: str | None = Query(None, description="Type, e.g. Signed, Released, Traded."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Signings, releases, trades, waivers, reserve-list moves and other transactions."""
    sr = await service.load(
        "transactions",
        seasons=season,
        filters={"team": team, "transaction_type": transaction_type},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/trades", tags=["trades"], summary="Trades")
async def list_trades(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    team: str | None = team_q("Team abbreviation; matches trades where the team gave OR received."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Player and pick trades: what each team gave and received."""
    sr = await service.load(
        "trades",
        seasons=season,
        filters={"team": team},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/contracts", tags=["contracts"], summary="Contracts")
async def list_contracts(
    service: DataService = Depends(get_service),
    team: str | None = Query(
        None,
        min_length=2,
        description="Team nickname substring as recorded by OverTheCap ('Bengals', 'Chiefs', 'NYJ'...).",
    ),
    position: str | None = position_q(),
    active: bool | None = Query(None, description="true: only currently-active contracts."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """OverTheCap contract data: value, APY, guarantees, season history."""
    sr = await service.load(
        "contracts",
        filters={"team": team, "position": position, "active": active},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/combine", tags=["combine"], summary="Combine results")
async def list_combine(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    position: str | None = Query(None, description="Position abbreviation, e.g. QB."),
    search: str | None = Query(
        None,
        min_length=2,
        description="Case-insensitive substring of the player's name.",
    ),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """NFL Scouting Combine measurables and drill results with draft position."""
    sr = await service.load(
        "combine",
        seasons=season,
        filters={"position": position, "search": search},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


# --------------------------------------------------------------------------- #
# Advanced analytics
# --------------------------------------------------------------------------- #


@router.get("/nextgen-stats", tags=["nextgen_stats"], summary="Next Gen Stats")
async def list_nextgen_stats(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    stat_type: Literal["passing", "receiving", "rushing"] = Query(
        "passing", description="Which next-gen metric family to load."
    ),
    week: int | None = week_q(),
    team: str | None = team_q("Team abbreviation, e.g. KC."),
    position: str | None = position_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """NFL Next Gen Stats (air yards, time to throw, aggressiveness, ...)."""
    sr = await service.load(
        "nextgen_stats",
        seasons=season,
        variant={"stat_type": stat_type},
        filters={"team": team, "week": week, "position": position},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/espn/qbr", tags=["espn_qbr"], summary="ESPN Total QBR")
async def list_espn_qbr(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    summary_type: Literal["season", "week"] = Query("season", description="Season totals or weekly values."),
    week: int | None = Query(
        None,
        ge=1,
        le=22,
        description="Game week (only available with summary_type=week).",
    ),
    team: str | None = team_q("Team abbreviation, e.g. KC."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """ESPN's Total QBR, season-level or per-week."""
    sr = await service.load(
        "espn_qbr",
        seasons=season,
        variant={"summary_type": summary_type},
        filters={"team": team, "week": week},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/pfr/advstats", tags=["pfr_advstats"], summary="PFR advanced stats")
async def list_pfr_advstats(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    stat_type: Literal["pass", "rush", "rec", "def"] = Query(
        "pass", description="Which stat family to load."
    ),
    summary_level: Literal["week", "season"] = Query("week", description="Per-game or season totals."),
    week: int | None = Query(None, ge=1, le=22, description="Game week (season summary has no week filter)."),
    team: str | None = team_q("Team abbreviation, e.g. KC."),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Pro Football Reference advanced statistics (drops, bad throws, pressures, blitzes)."""
    sr = await service.load(
        "pfr_advstats",
        seasons=season,
        variant={"stat_type": stat_type, "summary_level": summary_level},
        filters={"team": team, "week": week},
        limit=limit,
        offset=offset,
    )
    return _data(sr)


@router.get("/officials", tags=["officials"], summary="Game officials")
async def list_officials(
    service: DataService = Depends(get_service),
    season: list[int | Literal["all"]] | None = seasons_q(),
    game_id: str | None = Query(None, description="Game id, e.g. 2026_01_KC_BAL."),
    week: int | None = week_q(),
    limit: int = limit_q(),  # type: ignore[assignment]
    offset: int = offset_q(),  # type: ignore[assignment]
) -> Response:
    """Game officials (referee, umpire, line judge, ...) per game."""
    sr = await service.load(
        "officials",
        seasons=season,
        filters={"game_id": game_id, "week": week},
        limit=limit,
        offset=offset,
    )
    return _data(sr)
