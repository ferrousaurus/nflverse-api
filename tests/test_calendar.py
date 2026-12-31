"""NFL calendar phase and gameday-window logic."""

from __future__ import annotations

from datetime import datetime

from nflverse_api.calendar import Phase, calendar_snapshot, is_gameday_window, phase_on

ET = "America/New_York"


def et(year: int, month: int, day: int, hour: int = 12) -> datetime:
    from zoneinfo import ZoneInfo

    return datetime(year, month, day, hour, tzinfo=ZoneInfo("America/New_York"))


class TestPhase:
    def test_regular_season_december(self) -> None:
        assert phase_on(et(2026, 12, 31).date()) is Phase.REGULAR

    def test_regular_season_september_kickoff(self) -> None:
        assert phase_on(et(2026, 9, 5).date()) is Phase.REGULAR

    def test_preseason_august(self) -> None:
        assert phase_on(et(2026, 8, 15).date()) is Phase.PRESEASON

    def test_postseason_january(self) -> None:
        assert phase_on(et(2027, 1, 15).date()) is Phase.POSTSEASON

    def test_offseason_april(self) -> None:
        assert phase_on(et(2026, 4, 15).date()) is Phase.OFFSEASON

    def test_offseason_june(self) -> None:
        assert phase_on(et(2026, 6, 1).date()) is Phase.OFFSEASON


class TestGamedayWindow:
    def test_sunday_afternoon_is_gameday(self) -> None:
        assert is_gameday_window(et(2026, 11, 8, 15)) is True

    def test_sunday_morning_is_not(self) -> None:
        assert is_gameday_window(et(2026, 11, 8, 10)) is False

    def test_monday_night_is_gameday(self) -> None:
        assert is_gameday_window(et(2026, 11, 9, 21)) is True

    def test_monday_afternoon_is_not(self) -> None:
        assert is_gameday_window(et(2026, 11, 9, 14)) is False

    def test_thursday_night_is_gameday(self) -> None:
        assert is_gameday_window(et(2026, 10, 1, 20)) is True

    def test_tuesday_never(self) -> None:
        assert is_gameday_window(et(2026, 11, 10, 20)) is False

    def test_offseason_sunday_is_not_gameday(self) -> None:
        assert is_gameday_window(et(2026, 5, 17, 15)) is False

    def test_postseason_sunday_is_gameday(self) -> None:
        assert is_gameday_window(et(2027, 1, 24, 15)) is True


class TestSnapshot:
    def test_snapshot_shape(self) -> None:
        snap = calendar_snapshot(et(2026, 11, 8, 15))
        assert snap["phase"] == "regular"
        assert snap["gameday_window"] is True
        assert snap["date_et"] == "2026-11-08"
