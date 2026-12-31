"""Extract real dataset schemas from nflreadpy for the API documentation page.

Downloads one reference season of every exposed dataset, then writes
``src/nflverse_api/data/dataset_schemas.json`` with row counts, column names,
dtypes, and a sample row. Run with:

    uv run python scripts/extract_schemas.py
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

# Configure nflreadpy BEFORE importing it (env is read at import time).
ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("NFLREADPY_CACHE", "filesystem")
os.environ.setdefault("NFLREADPY_CACHE_DIR", str(ROOT / ".cache" / "nflreadpy"))
os.environ.setdefault("NFLREADPY_TIMEOUT", "120")
os.environ.setdefault("NFLREADPY_VERBOSE", "false")

import nflreadpy as nfl

SEASON = nfl.get_current_season()
ROSTER_SEASON = nfl.get_current_season(roster=True)
OUT = ROOT / "src" / "nflverse_api" / "data" / "dataset_schemas.json"


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return str(value)[:80]


def extract(key: str, fn, *args, **kwargs) -> dict[str, Any] | None:
    try:
        df = fn(*args, **kwargs)
    except Exception as exc:
        print(f"FAIL  {key}: {exc}")
        return None
    sample = df.head(1).to_dicts()
    record = {
        "n_rows": df.height,
        "n_columns": df.width,
        "columns": [[name, str(dtype)] for name, dtype in df.schema.items()],
        "sample": {k: _jsonable(v) for k, v in sample[0].items()} if sample else {},
        "nflverse_metadata": _jsonable(nfl.get_metadata(df)),
    }
    print(f"OK    {key}: {record['n_rows']} rows, {record['n_columns']} cols")
    return record


TARGETS: list[tuple[str, Any, tuple, dict]] = [
    ("teams", nfl.load_teams, (), {}),
    ("players", nfl.load_players, (), {}),
    ("contracts", nfl.load_contracts, (), {}),
    ("schedules", nfl.load_schedules, (SEASON,), {}),
    ("rosters", nfl.load_rosters, (ROSTER_SEASON,), {}),
    ("team_stats", nfl.load_team_stats, (SEASON,), {"summary_level": "week"}),
    ("team_stats_reg", nfl.load_team_stats, (SEASON,), {"summary_level": "reg"}),
    ("player_stats", nfl.load_player_stats, (SEASON,), {"summary_level": "week"}),
    ("player_stats_reg", nfl.load_player_stats, (SEASON,), {"summary_level": "reg"}),
    ("snap_counts", nfl.load_snap_counts, (SEASON,), {}),
    ("injuries", nfl.load_injuries, (ROSTER_SEASON,), {}),
    ("depth_charts", nfl.load_depth_charts, (ROSTER_SEASON,), {}),
    ("draft_picks", nfl.load_draft_picks, (SEASON,), {}),
    ("transactions", nfl.load_transactions, (ROSTER_SEASON,), {}),
    ("trades", nfl.load_trades, (SEASON,), {}),
    (
        "nextgen_stats_passing",
        nfl.load_nextgen_stats,
        (SEASON,),
        {"stat_type": "passing"},
    ),
    (
        "nextgen_stats_receiving",
        nfl.load_nextgen_stats,
        (SEASON,),
        {"stat_type": "receiving"},
    ),
    (
        "nextgen_stats_rushing",
        nfl.load_nextgen_stats,
        (SEASON,),
        {"stat_type": "rushing"},
    ),
    ("espn_qbr_season", nfl.load_espn_qbr, (SEASON,), {"summary_type": "season"}),
    ("espn_qbr_week", nfl.load_espn_qbr, (SEASON,), {"summary_type": "week"}),
    ("pfr_advstats_pass", nfl.load_pfr_advstats, (SEASON,), {"stat_type": "pass"}),
    ("pfr_advstats_rush", nfl.load_pfr_advstats, (SEASON,), {"stat_type": "rush"}),
    ("pfr_advstats_rec", nfl.load_pfr_advstats, (SEASON,), {"stat_type": "rec"}),
    ("pfr_advstats_def", nfl.load_pfr_advstats, (SEASON,), {"stat_type": "def"}),
    ("combine", nfl.load_combine, (SEASON,), {}),
    ("officials", nfl.load_officials, (SEASON,), {}),
    ("pbp", nfl.load_pbp, (SEASON,), {}),
]


def main() -> None:
    datasets: dict[str, Any] = {}
    for key, fn, args, kwargs in TARGETS:
        record = extract(key, fn, *args, **kwargs)
        if record is not None:
            datasets[key] = record
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now().isoformat(timespec="seconds"),
                    "reference_season": SEASON,
                    "reference_roster_season": ROSTER_SEASON,
                    "datasets": datasets,
                },
                indent=1,
            )
        )
    failed = [k for k, fn, _a, _kw in TARGETS if k not in datasets]
    print(f"\nWrote {OUT} with {len(datasets)} datasets.")
    if failed:
        print(f"FAILED: {failed}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
