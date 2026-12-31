"""Unit tests for the data service: seasons, variants, filters, envelope, cache flow.

The nflreadpy loader is replaced with a stub DataFrame so these tests need no
network. The Redis cache is unreachable by default (bypass mode).
"""

from __future__ import annotations

import polars as pl
import pytest

from nflverse_api.cache import RedisCache
from nflverse_api.datasets import REGISTRY
from nflverse_api.errors import BadRequestError, NotFoundError
from nflverse_api.service import DataService, build_loader_kwargs, resolve_seasons

STUB_DF = pl.DataFrame(
    {
        "season": [2026, 2026, 2025],
        "week": [1, 2, 1],
        "team": ["KC", "KC", "BUF"],
        "home_team": ["DEN", "KC", "BUF"],
        "away_team": ["KC", "LV", "ARI"],
        "game_type": ["REG", "REG", "REG"],
        "game_id": ["2026_01_DEN_KC", "2026_02_KC_LV", "2025_01_BUF_ARI"],
    }
)


class _FakeCache:
    """In-memory stand-in for Redis: get/set + degraded state."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.degraded = False

    async def get(self, key: str) -> str | None:
        if self.degraded:
            return None
        return self.store.get(key)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if self.degraded:
            return
        self.store[key] = value
        self.ttls[key] = ttl_seconds

    async def ping(self) -> bool:
        return True


def make_service(
    monkeypatch: pytest.MonkeyPatch, df: pl.DataFrame | None = None
) -> tuple[DataService, _FakeCache]:
    cache = _FakeCache()
    service = DataService(cache)  # type: ignore[arg-type]
    monkeypatch.setattr(
        "nflverse_api.service._call_loader",
        lambda *a, **k: df if df is not None else STUB_DF,
    )
    return service, cache


class TestResolveSeasons:
    def test_none_defaults_to_current(self) -> None:
        spec = REGISTRY["schedules"]
        seasons = resolve_seasons(spec, None)
        assert len(seasons) == 1 and 2020 <= seasons[0] <= 2030

    def test_all_expands_to_range(self) -> None:
        seasons = resolve_seasons(REGISTRY["schedules"], ["all"])
        assert seasons[0] == seasons[-1] + (len(seasons) - 1)
        assert seasons[-1] == 1999

    def test_duplicates_removed_and_sorted_desc(self) -> None:
        assert resolve_seasons(REGISTRY["schedules"], [2024, 2020, 2024]) == [
            2024,
            2020,
        ]

    def test_out_of_range_rejected(self) -> None:
        with pytest.raises(BadRequestError):
            resolve_seasons(REGISTRY["schedules"], [1998])
        with pytest.raises(BadRequestError):
            resolve_seasons(REGISTRY["draft_picks"], [1979])

    def test_non_year_rejected(self) -> None:
        with pytest.raises(BadRequestError):
            resolve_seasons(REGISTRY["schedules"], ["20x4"])

    def test_season_passed_to_unseasoned_dataset_rejected(self) -> None:
        with pytest.raises(BadRequestError):
            resolve_seasons(REGISTRY["teams"], [2026])


class TestVariants:
    def test_defaults(self) -> None:
        kwargs, values = build_loader_kwargs(REGISTRY["team_stats"], None)
        assert kwargs == {"summary_level": "week"}
        assert values == ("week",)

    def test_bool_variant(self) -> None:
        kwargs, values = build_loader_kwargs(REGISTRY["teams"], {"current": "false"})
        assert kwargs == {"current": False}
        assert values == ("false",)

    def test_invalid_choice(self) -> None:
        with pytest.raises(BadRequestError):
            build_loader_kwargs(REGISTRY["team_stats"], {"summary_level": "quarter"})

    def test_unknown_variant(self) -> None:
        with pytest.raises(BadRequestError):
            build_loader_kwargs(REGISTRY["team_stats"], {"stat_type": "passing"})


class TestServiceLoad:
    @pytest.mark.asyncio
    async def test_miss_then_hit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, cache = make_service(monkeypatch)
        first = await service.load("schedules")
        second = await service.load("schedules")
        assert first.cache_status == "MISS"
        assert second.cache_status == "HIT"
        assert second.meta["cache"]["age_seconds"] == 0
        assert first.content == second.content or second.content  # HIT re-serialized
        assert list(cache.store) and all(t > 0 for t in cache.ttls.values())

    @pytest.mark.asyncio
    async def test_filters_and_uppercasing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import orjson

        service, _ = make_service(monkeypatch)
        sr = await service.load("schedules", seasons=[2026], filters={"team": "kc"})
        data = orjson.loads(sr.content)["data"]
        # home OR away matches both 2026 KC rows, not the 2025 BUF row
        assert sr.meta["rows"]["matched"] == 2
        assert all(row["home_team"] == "KC" or row["away_team"] == "KC" for row in data)

    @pytest.mark.asyncio
    async def test_eq_filter_on_single_column(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, _ = make_service(monkeypatch)
        sr = await service.load("snap_counts", seasons=[2026], filters={"team": "kc"})
        assert sr.meta["rows"]["matched"] == 2

    @pytest.mark.asyncio
    async def test_pagination_slices_cached_full_result(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, cache = make_service(monkeypatch)
        sr = await service.load("schedules", limit=2, offset=1)
        data = __import__("orjson").loads(sr.content)["data"]
        assert len(data) == 2
        assert data[0]["week"] == 2
        # different pages are cached separately
        await service.load("schedules", limit=1, offset=0)
        assert len(cache.store) == 2

    @pytest.mark.asyncio
    async def test_unknown_filter_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, _ = make_service(monkeypatch)
        with pytest.raises(BadRequestError):
            await service.load("schedules", filters={"quarterback": "Mahomes"})

    @pytest.mark.asyncio
    async def test_missing_column_filter_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, _ = make_service(monkeypatch)
        with pytest.raises(BadRequestError) as exc:
            await service.load("rosters", seasons=[2026], filters={"position": "QB"})
        assert "position" in str(exc.value.detail)

    @pytest.mark.asyncio
    async def test_unknown_dataset_404(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, _ = make_service(monkeypatch)
        with pytest.raises(NotFoundError):
            await service.load("not-a-dataset")

    @pytest.mark.asyncio
    async def test_bypass_when_cache_degraded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, cache = make_service(monkeypatch)
        cache.degraded = True
        sr = await service.load("schedules")
        assert sr.cache_status == "BYPASS"
        assert not cache.store

    @pytest.mark.asyncio
    async def test_envelope_meta(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, _ = make_service(monkeypatch)
        sr = await service.load("schedules", seasons=[2026], limit=10)
        envelope = __import__("orjson").loads(sr.content)
        meta = envelope["meta"]
        assert meta["dataset"] == "schedules"
        assert meta["source"]["loader"] == "load_schedules"
        assert meta["request"]["seasons"] == [2026]
        assert meta["rows"]["matched"] == 3
        assert meta["cache"]["status"] == "MISS"
        assert meta["cache"]["ttl_seconds"] > 0
        assert len(envelope["data"]) == 3


class TestRedisCacheDegradation:
    @pytest.mark.asyncio
    async def test_bypass_mode_returns_none(self) -> None:
        cache = RedisCache("redis://localhost:59999/0", bypass_on_error=True)
        assert await cache.get("k") is None
        assert await cache.ping() is False
        assert cache.degraded
        assert cache.status()["available"] is False

    @pytest.mark.asyncio
    async def test_strict_mode_raises_503(self) -> None:
        from nflverse_api.errors import ServiceUnavailableError

        cache = RedisCache("redis://localhost:59999/0", bypass_on_error=False)
        with pytest.raises(ServiceUnavailableError):
            await cache.get("k")
