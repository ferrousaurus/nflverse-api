"""Registry of every nflreadpy dataset this API exposes.

Each REST endpoint and MCP tool is generated from one ``DatasetSpec`` here, so
documentation, validation, caching and the loader call all share a single
source of truth. Column names in filter specs were verified against the real
nflverse data (see ``data/dataset_schemas.json``, regenerated with
``scripts/extract_schemas.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .ttl import Volatility

__all__ = [
    "DEFAULT_LIMIT",
    "GAME_ID_PATTERN",
    "MAX_LIMIT",
    "REGISTRY",
    "DatasetSpec",
    "FilterSpec",
    "SeasonKind",
    "VariantParam",
]

DEFAULT_LIMIT = 1000
MAX_LIMIT = 10000

SeasonKind = Literal["season", "roster_season", "none"]

# nflverse game ids: 2026_01_KC_BAL (season_week_away_home)
GAME_ID_PATTERN = re.compile(r"^\d{4}_\d{2}_[A-Z]{2,4}_[A-Z]{2,4}$")

DATA_DICTIONARY = "https://nflverse.com/dictionary"


@dataclass(frozen=True)
class FilterSpec:
    """A query parameter that filters the loaded DataFrame by column value."""

    param: str  # query parameter name
    columns: tuple[str, ...]  # matched columns; more than one means any-of (OR)
    description: str = ""
    op: Literal["eq", "contains"] = "eq"
    upper: bool = False  # normalize the value to upper case (team abbreviations)


@dataclass(frozen=True)
class VariantParam:
    """A parameter passed straight through to the nflreadpy loader."""

    name: str
    choices: tuple[str, ...]
    default: str
    description: str
    as_bool: bool = False  # convert "true"/"false" to bool before passing to the loader


@dataclass(frozen=True)
class DatasetSpec:
    dataset_id: str
    loader: str  # nflreadpy function name
    label: str
    description: str
    volatility: Volatility
    season_kind: SeasonKind = "season"
    min_season: int | None = None
    data_dictionary: str = ""
    filters: tuple[FilterSpec, ...] = ()
    variants: tuple[VariantParam, ...] = ()
    # Maps variant value tuples -> schema key in data/dataset_schemas.json.
    # Defaults to the dataset id itself.
    variant_schemas: tuple[tuple[tuple[str, ...], str], ...] = ()

    @property
    def filter_map(self) -> dict[str, FilterSpec]:
        return {f.param: f for f in self.filters}

    @property
    def variant_map(self) -> dict[str, VariantParam]:
        return {v.name: v for v in self.variants}

    def schema_key(self, variant_values: tuple[str, ...]) -> str:
        for values, key in self.variant_schemas:
            if values == variant_values:
                return key
        return self.dataset_id


_T = ("true", "false")

REGISTRY: dict[str, DatasetSpec] = {
    spec.dataset_id: spec
    for spec in (
        DatasetSpec(
            dataset_id="teams",
            loader="load_teams",
            label="Teams",
            description=(
                "NFL team directory: abbreviations, names, conferences, divisions, "
                "brand colors and logo URLs. `current=false` includes defunct "
                "franchises (e.g. SD, OAK, STL)."
            ),
            volatility=Volatility.STATIC,
            season_kind="none",
            data_dictionary=f"{DATA_DICTIONARY}#teams",
            variants=(
                VariantParam(
                    name="current",
                    choices=_T,
                    default="true",
                    as_bool=True,
                    description="Only teams playing this season (true) or all-time teams (false).",
                ),
            ),
            filters=(FilterSpec("team", ("team_abbr",), "Team abbreviation, e.g. KC.", upper=True),),
        ),
        DatasetSpec(
            dataset_id="players",
            loader="load_players",
            label="Players",
            description=(
                "Player database keyed by GSIS id, cross-referencing ESPN, PFR, PFF, "
                "Sleeper and other player ids, with position, college, draft info and "
                "current team."
            ),
            volatility=Volatility.STATIC,
            season_kind="none",
            data_dictionary=f"{DATA_DICTIONARY}#player_ids",
            filters=(
                FilterSpec("player_id", ("gsis_id",), "GSIS player id (e.g. 00-0034741)."),
                FilterSpec(
                    "position",
                    ("position",),
                    "Position group, e.g. QB, WR, LB.",
                    upper=True,
                ),
                FilterSpec(
                    "team",
                    ("latest_team",),
                    "Current team abbreviation, e.g. KC.",
                    upper=True,
                ),
                FilterSpec(
                    "status",
                    ("status",),
                    "NFL status, e.g. ACT, INA, RET (values as found in the data).",
                ),
                FilterSpec(
                    "search",
                    ("display_name",),
                    "Case-insensitive substring of the player's display name.",
                    op="contains",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="schedules",
            loader="load_schedules",
            label="Schedules",
            description=(
                "Game schedule and results: game ids, kickoff times, scores, betting "
                "lines, stadium/roof/surface and referee for every game since 1999."
            ),
            volatility=Volatility.DAILY,
            min_season=1999,
            data_dictionary=f"{DATA_DICTIONARY}#schedules",
            filters=(
                FilterSpec(
                    "week",
                    ("week",),
                    "Game week (1-18 regular season, 1-5 postseason).",
                ),
                FilterSpec(
                    "team",
                    ("home_team", "away_team"),
                    "Team abbreviation; matches games where the team is home OR away.",
                    upper=True,
                ),
                FilterSpec(
                    "game_type",
                    ("game_type",),
                    "Game type: REG, PRE or POST.",
                    upper=True,
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="rosters",
            loader="load_rosters",
            label="Rosters",
            description=(
                "Week-by-week team rosters since 1920: players, positions, jersey "
                "numbers, statuses, and a wide set of cross-site player ids."
            ),
            volatility=Volatility.WEEKLY,
            season_kind="roster_season",
            min_season=1920,
            data_dictionary=f"{DATA_DICTIONARY}#rosters",
            filters=(
                FilterSpec("team", ("team",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec("position", ("position",), "Position, e.g. QB.", upper=True),
                FilterSpec("player_id", ("gsis_id",), "GSIS player id (e.g. 00-0034741)."),
            ),
        ),
        DatasetSpec(
            dataset_id="team_stats",
            loader="load_team_stats",
            label="Team stats",
            description=(
                "Team-level game or season statistics: passing, rushing, receiving, "
                "defense, kicking, punting and penalty counts, since 1999."
            ),
            volatility=Volatility.DAILY,
            min_season=1999,
            data_dictionary=f"{DATA_DICTIONARY}#team_stats_week",
            variants=(
                VariantParam(
                    "summary_level",
                    ("week", "reg", "post", "reg+post"),
                    "week",
                    "Granularity: per-game (week), or season totals for the regular season (reg), postseason (post), or both (reg+post).",
                ),
            ),
            variant_schemas=(
                (("week",), "team_stats"),
                (("reg",), "team_stats_reg"),
                (("post",), "team_stats_reg"),
                (("reg+post",), "team_stats_reg"),
            ),
            filters=(
                FilterSpec("team", ("team",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec(
                    "week",
                    ("week",),
                    "Game week (only meaningful with summary_level=week).",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="player_stats",
            loader="load_player_stats",
            label="Player stats",
            description=(
                "Player-level game or season statistics since 1999: passing, rushing, "
                "receiving, defense, kicking, punting plus fantasy points (standard "
                "and PPR)."
            ),
            volatility=Volatility.DAILY,
            min_season=1999,
            data_dictionary=f"{DATA_DICTIONARY}#player_stats_week",
            variants=(
                VariantParam(
                    "summary_level",
                    ("week", "reg", "post", "reg+post"),
                    "week",
                    "Granularity: per-game (week), or season totals for the regular season (reg), postseason (post), or both (reg+post).",
                ),
            ),
            variant_schemas=(
                (("week",), "player_stats"),
                (("reg",), "player_stats_reg"),
                (("post",), "player_stats_reg"),
                (("reg+post",), "player_stats_reg"),
            ),
            filters=(
                FilterSpec("player_id", ("player_id",), "GSIS player id (e.g. 00-0034741)."),
                FilterSpec(
                    "team",
                    ("team",),
                    "Team abbreviation (week level) or most recent team (season level).",
                    upper=True,
                ),
                FilterSpec("position", ("position",), "Position, e.g. QB.", upper=True),
                FilterSpec(
                    "week",
                    ("week",),
                    "Game week (only meaningful with summary_level=week).",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="snap_counts",
            loader="load_snap_counts",
            label="Snap counts",
            description=(
                "Offense / defense / special-teams snap counts and percentages by "
                "player and game, since 2012."
            ),
            volatility=Volatility.WEEKLY,
            min_season=2012,
            data_dictionary=f"{DATA_DICTIONARY}#snap_counts",
            filters=(
                FilterSpec("team", ("team",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec("week", ("week",), "Game week."),
                FilterSpec("position", ("position",), "Position, e.g. TE.", upper=True),
            ),
        ),
        DatasetSpec(
            dataset_id="injuries",
            loader="load_injuries",
            label="Injuries",
            description=(
                "Weekly injury reports and practice participation since 2009: "
                "primary/secondary injuries, report status (Out, Doubtful, ...), and "
                "practice status."
            ),
            volatility=Volatility.WEEKLY,
            season_kind="roster_season",
            min_season=2009,
            data_dictionary=f"{DATA_DICTIONARY}#injuries",
            filters=(
                FilterSpec("team", ("team",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec("week", ("week",), "Game week."),
                FilterSpec("position", ("position",), "Position, e.g. CB.", upper=True),
                FilterSpec("player_id", ("gsis_id",), "GSIS player id."),
            ),
        ),
        DatasetSpec(
            dataset_id="depth_charts",
            loader="load_depth_charts",
            label="Depth charts",
            description=(
                "ESPN-sourced depth chart slots (formation, position group, position, "
                "slot and rank) with a timestamp per row. Large dataset - filter by "
                "team unless you really want everything."
            ),
            volatility=Volatility.WEEKLY,
            season_kind="roster_season",
            min_season=2001,
            data_dictionary=f"{DATA_DICTIONARY}#depth_charts",
            filters=(
                FilterSpec("team", ("team",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec(
                    "position",
                    ("pos_abb",),
                    "Position abbreviation, e.g. QB.",
                    upper=True,
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="draft_picks",
            loader="load_draft_picks",
            label="Draft picks",
            description="Every NFL draft pick since 1980, with career outcomes (AV, Pro Bowls, stats).",
            volatility=Volatility.STATIC,
            min_season=1980,
            data_dictionary=f"{DATA_DICTIONARY}#draft_picks",
            filters=(
                FilterSpec(
                    "team",
                    ("team",),
                    "Drafting team abbreviation, e.g. KC.",
                    upper=True,
                ),
                FilterSpec("round", ("round",), "Draft round (1-7)."),
                FilterSpec("position", ("position",), "Position, e.g. QB.", upper=True),
            ),
        ),
        DatasetSpec(
            dataset_id="transactions",
            loader="load_transactions",
            label="Transactions",
            description=(
                "Signings, releases, trades, waiver claims, reserve-list moves and "
                "other league transactions since 1990, with the team the player left "
                "and joined."
            ),
            volatility=Volatility.DAILY,
            season_kind="roster_season",
            min_season=1990,
            data_dictionary=f"{DATA_DICTIONARY}#transactions",
            filters=(
                FilterSpec(
                    "team",
                    ("from_team", "to_team"),
                    "Team abbreviation; matches transactions where the team is the origin OR destination.",
                    upper=True,
                ),
                FilterSpec(
                    "transaction_type",
                    ("transaction_type",),
                    "Type, e.g. Signed, Released, Traded (values as found in the data).",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="trades",
            loader="load_trades",
            label="Trades",
            description="Player and pick trades since 2002: what each team gave and received, with conditions.",
            volatility=Volatility.WEEKLY,
            min_season=2002,
            data_dictionary=f"{DATA_DICTIONARY}#trades",
            filters=(
                FilterSpec(
                    "team",
                    ("gave", "received"),
                    "Team abbreviation; matches trades where the team gave OR received.",
                    upper=True,
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="nextgen_stats",
            loader="load_nextgen_stats",
            label="Next Gen Stats",
            description=(
                "NFL Next Gen Stats passing/receiving/rushing advanced metrics "
                "(air yards, time to throw, aggressiveness, ...) since 2016."
            ),
            volatility=Volatility.DAILY,
            min_season=2016,
            data_dictionary=f"{DATA_DICTIONARY}#nextgen_stats",
            variants=(
                VariantParam(
                    "stat_type",
                    ("passing", "receiving", "rushing"),
                    "passing",
                    "Which next-gen metric family to load.",
                ),
            ),
            variant_schemas=(
                (("passing",), "nextgen_stats_passing"),
                (("receiving",), "nextgen_stats_receiving"),
                (("rushing",), "nextgen_stats_rushing"),
            ),
            filters=(
                FilterSpec("team", ("team_abbr",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec("week", ("week",), "Game week."),
                FilterSpec("position", ("player_position",), "Position, e.g. WR.", upper=True),
            ),
        ),
        DatasetSpec(
            dataset_id="espn_qbr",
            loader="load_espn_qbr",
            label="ESPN QBR",
            description="ESPN's Total QBR since 2006, either season-level or per-week.",
            volatility=Volatility.WEEKLY,
            min_season=2006,
            data_dictionary=f"{DATA_DICTIONARY}#qbr",
            variants=(
                VariantParam(
                    "summary_type",
                    ("season", "week"),
                    "season",
                    "Season totals or weekly values.",
                ),
            ),
            variant_schemas=(
                (("season",), "espn_qbr_season"),
                (("week",), "espn_qbr_week"),
            ),
            filters=(
                FilterSpec("team", ("team_abb",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec(
                    "week",
                    ("week_num",),
                    "Game week (only available with summary_type=week).",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="pfr_advstats",
            loader="load_pfr_advstats",
            label="PFR advanced stats",
            description=(
                "Pro Football Reference advanced statistics since 2018 (drops, bad "
                "throws, pressures, blitzes), by player and game or season."
            ),
            volatility=Volatility.DAILY,
            min_season=2018,
            data_dictionary=f"{DATA_DICTIONARY}#pfr_advstats",
            variants=(
                VariantParam(
                    "stat_type",
                    ("pass", "rush", "rec", "def"),
                    "pass",
                    "Which stat family to load.",
                ),
                VariantParam(
                    "summary_level",
                    ("week", "season"),
                    "week",
                    "Per-game or season totals.",
                ),
            ),
            variant_schemas=(
                (("pass", "week"), "pfr_advstats_pass"),
                (("rush", "week"), "pfr_advstats_rush"),
                (("rec", "week"), "pfr_advstats_rec"),
                (("def", "week"), "pfr_advstats_def"),
                (("pass", "season"), "pfr_advstats_pass"),
                (("rush", "season"), "pfr_advstats_rush"),
                (("rec", "season"), "pfr_advstats_rec"),
                (("def", "season"), "pfr_advstats_def"),
            ),
            filters=(
                FilterSpec("team", ("team",), "Team abbreviation, e.g. KC.", upper=True),
                FilterSpec("week", ("week",), "Game week (season summary has no week filter)."),
            ),
        ),
        DatasetSpec(
            dataset_id="combine",
            loader="load_combine",
            label="Combine",
            description="NFL Scouting Combine results since 2000: measurables and drills, with draft position.",
            volatility=Volatility.STATIC,
            min_season=2000,
            data_dictionary=f"{DATA_DICTIONARY}#combine",
            filters=(
                FilterSpec("position", ("pos",), "Position abbreviation, e.g. QB.", upper=True),
                FilterSpec(
                    "search",
                    ("player_name",),
                    "Case-insensitive substring of the player's name.",
                    op="contains",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="contracts",
            loader="load_contracts",
            label="Contracts",
            description=(
                "OverTheCap contract history: value, APY, guarantees, draft info and "
                "per-season history for current and past contracts."
            ),
            volatility=Volatility.DAILY,
            season_kind="none",
            data_dictionary=f"{DATA_DICTIONARY}#contracts",
            filters=(
                FilterSpec(
                    "team",
                    ("team",),
                    "Team as recorded by OverTheCap - usually a nickname ('Bengals', 'Chiefs'), sometimes multi-team ('NYJ/GB'). Case-insensitive substring match.",
                    op="contains",
                ),
                FilterSpec("position", ("position",), "Position, e.g. QB.", upper=True),
                FilterSpec(
                    "active",
                    ("is_active",),
                    "Only currently-active contracts (true/false).",
                ),
            ),
        ),
        DatasetSpec(
            dataset_id="officials",
            loader="load_officials",
            label="Officials",
            description="Game officials (referee, umpire, line judge, ...) per game since 2001.",
            volatility=Volatility.WEEKLY,
            min_season=2001,
            data_dictionary=f"{DATA_DICTIONARY}#officials",
            filters=(
                FilterSpec("game_id", ("game_id",), "Game id, e.g. 2026_01_KC_BAL.", upper=True),
                FilterSpec("week", ("week",), "Game week."),
            ),
        ),
        DatasetSpec(
            dataset_id="pbp",
            loader="load_pbp",
            label="Play-by-play",
            description=(
                "Full play-by-play for one game (372 columns: down, distance, "
                "personnel, EPA/WPA, Air-Yards, ...). Loaded by nflverse game id; the "
                "season is derived from the id, e.g. 2019_05_KC_DET loads season 2019."
            ),
            volatility=Volatility.LIVE,
            min_season=1999,
            data_dictionary=f"{DATA_DICTIONARY}#pbp",
            filters=(FilterSpec("game_id", ("game_id",), "Game id, e.g. 2026_01_KC_BAL.", upper=True),),
        ),
    )
}
