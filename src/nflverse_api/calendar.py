"""NFL calendar logic used to pick cache TTLs.

The phase boundaries are deliberately approximate — good enough to decide how
fresh data should be, and simple enough to explain:

- ``postseason``: Jan 8 – Feb 15 (playoffs through the Super Bowl)
- ``offseason``:  Feb 16 – Jul 24 (free agency, draft, no games)
- ``preseason``:  Jul 25 – Sep 4  (training camp and preseason games)
- ``regular``:    Sep 5 – Jan 7   (regular season, including bye weeks)

All times are US/Eastern because that is the NFL's scheduling timezone.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

__all__ = [
    "ET",
    "Phase",
    "calendar_snapshot",
    "is_gameday_window",
    "now_et",
    "phase_on",
]

ET = ZoneInfo("America/New_York")

PHASE_DESCRIPTIONS = {
    "offseason": "Offseason (Feb 16 – Jul 24): data changes rarely, caches live for days.",
    "preseason": "Preseason (Jul 25 – Sep 4): rosters churn daily, exhibition games on weekends.",
    "regular": "Regular season (Sep 5 – Jan 7): data updates daily, and live during game windows.",
    "postseason": "Postseason (Jan 8 – Feb 15): games on weekends, data updates daily.",
}


class Phase(StrEnum):
    OFFSEASON = "offseason"
    PRESEASON = "preseason"
    REGULAR = "regular"
    POSTSEASON = "postseason"


def phase_on(d: date) -> Phase:
    """Approximate NFL calendar phase for a calendar date."""
    if date(d.year, 2, 16) <= d <= date(d.year, 7, 24):
        return Phase.OFFSEASON
    if date(d.year, 7, 25) <= d <= date(d.year, 9, 4):
        return Phase.PRESEASON
    if date(d.year, 1, 8) <= d <= date(d.year, 2, 15):
        return Phase.POSTSEASON
    return Phase.REGULAR  # Sep 5 – Jan 7 (dates fall through here)


# Weekday -> (earliest hour, latest hour, exclusive) in US/Eastern when live
# NFL games are typically in progress. Rough, by design: the point is to detect
# "a game might be on right now", not to model the schedule.
GAME_WINDOWS: dict[int, tuple[int, int]] = {
    3: (19, 24),  # Thursday night
    5: (12, 24),  # Saturday (December games, playoffs, preseason)
    6: (12, 24),  # Sunday (day + night windows)
    0: (19, 24),  # Monday night
}


def now_et(now: datetime | None = None) -> datetime:
    """Current time in US/Eastern (`now` converted, defaulting to utcnow)."""
    if now is None:
        return datetime.now(tz=ET)
    return now.astimezone(ET)


def is_gameday_window(now: datetime | None = None) -> bool:
    """True when NFL games are typically in progress right now (US/Eastern)."""
    moment = now_et(now)
    if phase_on(moment.date()) is Phase.OFFSEASON:
        return False
    window = GAME_WINDOWS.get(moment.weekday())
    return window is not None and window[0] <= moment.hour < window[1]


def calendar_snapshot(now: datetime | None = None) -> dict[str, Any]:
    """Human-readable calendar state for /api/health and the docs page."""
    moment = now_et(now)
    phase = phase_on(moment.date())
    gameday = is_gameday_window(moment)
    return {
        "date_et": moment.date().isoformat(),
        "time_et": moment.strftime("%H:%M"),
        "phase": str(phase),
        "phase_description": PHASE_DESCRIPTIONS[str(phase)],
        "gameday_window": gameday,
    }
