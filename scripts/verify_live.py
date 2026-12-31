"""Live end-to-end verification against a running server.

Usage:
    NFLVERSE_API_KEY=test-key-123 uv run python scripts/verify_live.py
"""

from __future__ import annotations

import os
import sys

import httpx

BASE = os.environ.get("NFLVERSE_API_BASE", "http://127.0.0.1:8000")
KEY = os.environ.get("NFLVERSE_API_KEY", "test-key-123")
H = {"Authorization": f"Bearer {KEY}"}

client = httpx.Client(base_url=BASE, headers=H, timeout=120)
anon = httpx.Client(base_url=BASE, timeout=120)
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    status = "OK  " if ok else "FAIL"
    print(f"{status} {name}" + (f" | {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def get(path: str):
    r = client.get(path)
    return r


body = lambda r: r.json()

# --- meta ---------------------------------------------------------------
r = get("/api/health")
check("health ok+redis", r.status_code == 200 and body(r)["redis"]["available"])
r = get("/api")
check("index lists datasets", r.status_code == 200 and len(body(r)["datasets"]) == 19)
r = client.get("/")
check("docs page renders", r.status_code == 200 and b"endpoint-pbp" in r.content)
r = client.get("/api/openapi.json")
spec = body(r)
check(
    "openapi 3.1 with bearer security",
    r.status_code == 200 and "HTTPBearer" in spec["components"]["securitySchemes"],
)
check(
    "openapi documents 21 data paths",
    sum(1 for p in spec["paths"] if p != "/api" and p != "/api/health") == 21,
)

# --- pagination + cache -------------------------------------------------
r1, r2 = get("/api/teams?limit=5"), get("/api/teams?limit=3")
check(
    "pagination isolation",
    body(r1)["meta"]["rows"]["returned"] == 5 and body(r2)["meta"]["rows"]["returned"] == 3,
)
check(
    "X-Cache headers",
    r1.headers.get("x-cache") in {"MISS", "HIT"} and "x-cache-ttl" in r1.headers,
)

# --- players ------------------------------------------------------------
r = get("/api/players?search=mahomes&limit=2")
check("player search", r.status_code == 200 and body(r)["meta"]["rows"]["matched"] >= 1)
mahomes_id = body(r)["data"][0]["gsis_id"]
r = get(f"/api/players/{mahomes_id}")
check("single player", body(r)["data"][0]["display_name"] == "Patrick Mahomes")
r = get("/api/players/00-9999999")
check("unknown player 404", r.status_code == 404)
r = get(f"/api/players/{mahomes_id}/stats?season=2026")
check(
    "player stats",
    body(r)["meta"]["rows"]["matched"] >= 10,
    str(body(r)["meta"]["rows"]),
)
r = get(f"/api/players/{mahomes_id}/stats?summary_level=reg&season=2025")
check(
    "player stats reg summary",
    r.status_code == 200 and body(r)["meta"]["request"]["params"]["summary_level"] == "reg",
)

# --- schedules -> pbp ---------------------------------------------------
r = get("/api/schedules?season=2026&team=KC")
games = body(r)["data"]
check("schedules team filter", r.status_code == 200 and len(games) >= 15)
played = sorted([g for g in games if g.get("home_score") is not None], key=lambda g: g["week"])
game_id = played[0]["game_id"]
r = get(f"/api/games/{game_id}/plays?limit=10")
check(
    "pbp by game",
    r.status_code == 200 and body(r)["meta"]["rows"]["matched"] > 100,
    f"{game_id}: {body(r)['meta']['rows']['matched']} plays",
)
r = get(f"/api/games/{game_id}/plays?limit=10")
check("pbp cache HIT on repeat", body(r)["meta"]["cache"]["status"] == "HIT")
r = get("/api/games/1998_01_KC_DEN/plays")
check("pbp pre-1999 season 400", r.status_code == 400)
r = get("/api/games/bogus/plays")
check("pbp bad game id 400", r.status_code == 422)  # path param validation

# --- season handling ----------------------------------------------------
r = get("/api/schedules?season=all")
check(
    "season=all schedules",
    r.status_code == 200 and body(r)["meta"]["rows"]["matched"] > 7000,
    str(body(r)["meta"]["rows"]["matched"]),
)
r = get("/api/schedules?season=1998")
check("bad season 400", r.status_code == 400)
r = get("/api/draft/picks?season=1980")
check(
    "draft 1980 available",
    r.status_code == 200 and body(r)["meta"]["rows"]["matched"] == 333,
)
r = get("/api/trades?season=all&team=KC")
check(
    "trades team OR filter",
    r.status_code == 200 and body(r)["meta"]["rows"]["matched"] > 0,
)

# --- weekly/daily datasets ---------------------------------------------
for path, min_rows in [
    ("/api/teams/KC/roster", 40),
    ("/api/teams/KC/stats", 10),
    ("/api/snap-counts?team=KC&season=2026", 100),
    ("/api/injuries?season=2026", 100),
    ("/api/depth-charts?team=KC", 100),
    ("/api/draft/picks?season=2026", 200),
    ("/api/transactions?season=2026&team=KC", 5),
    ("/api/nextgen-stats?stat_type=passing&season=2026", 300),
    ("/api/nextgen-stats?stat_type=receiving&season=2026", 800),
    ("/api/espn/qbr?season=2026", 30),
    ("/api/espn/qbr?summary_type=week&season=2026&week=3", 20),
    ("/api/pfr/advstats?stat_type=rec&season=2026", 500),
    ("/api/combine?season=2026", 200),
    ("/api/contracts?team=Chiefs", 20),
    ("/api/officials?season=2026&week=1", 100),
]:
    r = get(path)
    rows = body(r).get("meta", {}).get("rows", {}).get("matched", -1) if r.status_code == 200 else -1
    check(f"{path}", r.status_code == 200 and rows >= min_rows, f"matched={rows}")

# --- misc errors --------------------------------------------------------
r = get("/api/espn/qbr?summary_type=season&week=3")
check(
    "qbr week-on-season 400 with hint",
    r.status_code == 400 and "week_num" in r.json()["detail"],
)
r = anon.get("/api/teams")
check("no key 401", r.status_code == 401 and r.headers.get("www-authenticate") == "Bearer")
r = client.get("/api/teams", headers={"Authorization": "Bearer nope"})
check("bad key 401", r.status_code == 401)

# --- MCP raw ------------------------------------------------------------
r = anon.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
check("mcp raw no auth 401", r.status_code == 401)
r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=H)
check("mcp raw tools/list with key", r.status_code == 200 and "get_teams" in r.text)

print()
if failures:
    print(f"{len(failures)} FAILURES: {failures}")
    sys.exit(1)
print("ALL CHECKS PASSED")
