"""TTL policy: seasonal expiration times and overrides."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from nflverse_api.ttl import Volatility, cache_ttl, ttl_table, upstream_refresh_seconds

ET = ZoneInfo("America/New_York")


def et(year: int, month: int, day: int, hour: int = 12) -> datetime:
    return datetime(year, month, day, hour, tzinfo=ET)


class TestCacheTTL:
    def test_live_data_shrinks_on_gameday(self) -> None:
        gameday = cache_ttl(Volatility.LIVE, now=et(2026, 11, 8, 15))
        weekday = cache_ttl(Volatility.LIVE, now=et(2026, 11, 11, 15))  # Wednesday
        assert gameday.seconds == 60
        assert gameday.key == "live.gameday"
        assert weekday.seconds == 900  # 15 minutes in season, off-window

    def test_live_data_relaxes_in_offseason(self) -> None:
        offseason = cache_ttl(Volatility.LIVE, now=et(2026, 5, 17, 15))
        assert offseason.seconds == 86400  # a full day
        assert offseason.key == "live.offseason"

    def test_static_data_lives_longest_in_offseason(self) -> None:
        ttl = cache_ttl(Volatility.STATIC, now=et(2026, 5, 17, 15))
        assert ttl.seconds == 14 * 86400

    def test_gameday_window_shortens_daily_too(self) -> None:
        daily = cache_ttl(Volatility.DAILY, now=et(2026, 11, 8, 15))
        assert daily.seconds == 120
        not_gameday = cache_ttl(Volatility.DAILY, now=et(2026, 11, 11, 15))
        assert not_gameday.seconds == 3600

    def test_override_wins(self) -> None:
        ttl = cache_ttl(
            Volatility.LIVE,
            now=et(2026, 11, 8, 15),
            overrides={"live.gameday": 30},
        )
        assert ttl.seconds == 30

    def test_override_does_not_leak_across_keys(self) -> None:
        ttl = cache_ttl(
            Volatility.LIVE,
            now=et(2026, 5, 17, 15),  # offseason, not gameday
            overrides={"live.gameday": 30},
        )
        assert ttl.seconds == 86400


class TestHelpers:
    def test_upstream_clamped_low(self) -> None:
        assert upstream_refresh_seconds(30) == 60
        assert upstream_refresh_seconds(60) == 60

    def test_upstream_clamped_high(self) -> None:
        assert upstream_refresh_seconds(86400) == 3600
        assert upstream_refresh_seconds(600) == 600

    def test_table_renders_all_cells(self) -> None:
        table = ttl_table()
        assert set(table) == {"static", "weekly", "daily", "live"}
        for row in table.values():
            assert {
                "offseason",
                "preseason",
                "regular",
                "gameday",
                "postseason",
            } <= set(row)
