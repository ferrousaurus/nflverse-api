"""Response cache TTL policy.

TTLs depend on two axes:

1. **Volatility** — how often the underlying nflverse dataset changes:
   ``static`` (team colors, combine history), ``weekly`` (rosters, injuries,
   depth charts), ``daily`` (schedules, team/player stats), ``live``
   (play-by-play).

2. **NFL calendar phase** — ``offseason``, ``preseason``, ``regular``,
   ``postseason``, plus the pseudo-phase ``gameday`` used when NFL games are
   typically in progress right now (Thu/Sat/Sun/Mon evenings and Sunday
   afternoons, US/Eastern).

The goal: during a live game, play-by-play responses are cached for one
minute; in the dead of the offseason, the same response is cached for a day
and static reference data for two weeks.

Every value can be overridden individually via the ``NFLVERSE_TTL_OVERRIDES``
environment variable (JSON), e.g. ``{"live.gameday": 30, "daily.offseason": 86400}``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from .calendar import GAME_WINDOWS, Phase, is_gameday_window, now_et, phase_on

__all__ = ["Volatility", "cache_ttl", "ttl_table", "upstream_refresh_seconds"]


class Volatility(StrEnum):
    STATIC = "static"
    WEEKLY = "weekly"
    DAILY = "daily"
    LIVE = "live"


VOLATILITY_DESCRIPTIONS = {
    Volatility.STATIC: "Reference data that rarely changes (team info, combine history, draft picks).",
    Volatility.WEEKLY: "Refreshed roughly weekly during the season (rosters, injuries, depth charts).",
    Volatility.DAILY: "Refreshed roughly daily during the season (schedules, stats, transactions).",
    Volatility.LIVE: "Changes minute-to-minute while games are in progress (play-by-play).",
}

# seconds; "gameday" applies when games are likely in progress
TABLE: dict[Volatility, dict[str, int]] = {
    Volatility.STATIC: {
        "offseason": 14 * 86400,
        "preseason": 86400,
        "regular": 86400,
        "gameday": 6 * 3600,
        "postseason": 3 * 86400,
    },
    Volatility.WEEKLY: {
        "offseason": 7 * 86400,
        "preseason": 12 * 3600,
        "regular": 6 * 3600,
        "gameday": 15 * 60,
        "postseason": 86400,
    },
    Volatility.DAILY: {
        "offseason": 86400,
        "preseason": 2 * 3600,
        "regular": 3600,
        "gameday": 2 * 60,
        "postseason": 6 * 3600,
    },
    Volatility.LIVE: {
        "offseason": 86400,
        "preseason": 10 * 60,
        "regular": 15 * 60,
        "gameday": 60,
        "postseason": 5 * 60,
    },
}


@dataclass(frozen=True)
class TTLResult:
    seconds: int
    key: str  # e.g. "live.gameday"
    phase: str
    gameday: bool


def cache_ttl(
    volatility: Volatility,
    now: datetime | None = None,
    overrides: dict[str, int] | None = None,
) -> TTLResult:
    """Resolve the response cache TTL for a dataset at a point in time."""
    moment = now_et(now)
    phase = phase_on(moment.date())
    gameday = is_gameday_window(moment)
    phase_key = "gameday" if gameday else str(phase)
    seconds = TABLE[volatility][phase_key]
    key = f"{volatility}.{phase_key}"
    if overrides:
        seconds = overrides.get(key, seconds)
    return TTLResult(seconds=seconds, key=key, phase=str(phase), gameday=gameday)


def ttl_table(overrides: dict[str, int] | None = None) -> dict[str, Any]:
    """The full TTL table (for docs and tests), with overrides applied."""
    out: dict[str, Any] = {}
    for volatility, phases in TABLE.items():
        row: dict[str, Any] = {
            phase: overrides.get(f"{volatility}.{phase}", seconds) if overrides else seconds
            for phase, seconds in phases.items()
        }
        row["description"] = VOLATILITY_DESCRIPTIONS[volatility]
        out[str(volatility)] = row
    return out


def upstream_refresh_seconds(ttl_seconds: int) -> int:
    """How fresh nflreadpy's own filesystem cache should be for this request.

    Clamped to [60s, 1h]: never re-download more often than once a minute,
    and never serve a file older than an hour when a request cares about
    freshness.
    """
    return max(60, min(ttl_seconds, 3600))


# Re-exported for convenience in docs/tests.
_PHASE_ORDER = list(Phase)
_GAME_WINDOWS = GAME_WINDOWS
