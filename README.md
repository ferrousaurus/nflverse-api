# nflverse-api

A [FastAPI](https://fastapi.tiangolo.com) service that exposes [nflverse](https://github.com/nflverse)
NFL data through the [nflreadpy](https://github.com/nflverse/nflreadpy) library
(the Python port of nflreadr, formerly nflversepy), with Redis caching,
Bearer authentication, an OpenAPI spec, and an MCP endpoint.

- **HTML documentation** (endpoints, parameters, data shapes, caching): `GET /`
- **OpenAPI 3.1**: `GET /api/openapi.json` · Swagger UI at `/api/docs` · ReDoc at `/api/redoc`
- **REST API** (Bearer auth): 21 endpoints under `/api`
- **MCP** (Bearer auth): Streamable HTTP at `POST /mcp` — 19 tools
- **Redis caching** with NFL-calendar-aware TTLs: ~60s for play-by-play during
  live game windows, up to 14 days for static data in the offseason

## Quick start

Two options:

- **Everything in Docker** (needs only Docker): see [Run with Docker](#run-with-docker) below — `docker compose up --build`.
- **On the host** (needs [uv](https://docs.astral.sh/uv/) and Docker for Redis):

```bash
# 1. dependencies
uv sync

# 2. Redis (or point REDIS_URL at any existing instance)
docker compose up -d redis

# 3. configure an API key
cp .env.example .env
# edit .env: set NFLVERSE_API_KEY=...

# 4. run
uv run uvicorn nflverse_api.main:app --reload
```

Then:

- Docs: <http://localhost:8000/>
- Health: <http://localhost:8000/api/health>
- Swagger UI: <http://localhost:8000/api/docs>

```bash
curl -H "Authorization: Bearer <key>" http://localhost:8000/api/teams
curl -H "Authorization: Bearer <key>" "http://localhost:8000/api/teams/KC/stats?season=2026"
curl -H "Authorization: Bearer <key>" "http://localhost:8000/api/schedules?season=2026&team=KC"
```

## Run with Docker

The full stack (API + Redis) is one command - the image is built by the
included [Dockerfile](Dockerfile) (multi-stage, non-root, with a healthcheck):

```bash
export NFLVERSE_API_KEY=<key>   # or put it in .env; see .env.example
docker compose up --build
```

- The API listens on `http://localhost:8000`; dependencies come from the
  lockfile (`uv sync --frozen`), so the build is reproducible.
- `nflreadpy-cache` is a named volume mounted at `/app/.cache/nflreadpy`, so
  downloaded parquet files survive container restarts.
- The compose healthcheck polls the public `/api/health` endpoint.
- Optional variables (`NFLVERSE_TTL_OVERRIDES`, `MCP_ALLOWED_HOSTS`,
  `MCP_ALLOWED_ORIGINS`) pass through from your environment or `.env`.

Standalone (bring your own Redis):

```bash
docker build -t nflverse-api .
docker run -p 8000:8000 \
  -e NFLVERSE_API_KEY=<key> \
  -e REDIS_URL=redis://your-redis:6379/0 \
  nflverse-api
```

> [!TIP]
> The MCP endpoint's DNS-rebinding protection accepts localhost Host headers
> out of the box. When you front the container with a real hostname, set
> `MCP_ALLOWED_HOSTS` (and usually `MCP_ALLOWED_ORIGINS`) to match.

> [!NOTE]
> The library on PyPI is `nflreadpy` — the repo was renamed from
> `nflversepy`/`nflreadr-python-port`. This project tracks the published name.

## Endpoints

Resource-oriented routes wrap the corresponding `nflreadpy` loaders:

| Endpoint | nflreadpy function | Availability |
| --- | --- | --- |
| `GET /api/teams` | `load_teams()` | all-time |
| `GET /api/teams/{teamAbbr}` | `load_teams()` filtered | all-time |
| `GET /api/teams/{teamAbbr}/stats` | `load_team_stats()` | 1999– |
| `GET /api/teams/{teamAbbr}/roster` | `load_rosters()` | 1920– |
| `GET /api/players` | `load_players()` | current |
| `GET /api/players/{playerId}` | `load_players()` filtered | current |
| `GET /api/players/{playerId}/stats` | `load_player_stats()` | 1999– |
| `GET /api/schedules` | `load_schedules()` | 1999– |
| `GET /api/games/{gameId}/plays` | `load_pbp()` (game-scoped) | 1999– |
| `GET /api/snap-counts` | `load_snap_counts()` | 2012– |
| `GET /api/injuries` | `load_injuries()` | 2009– |
| `GET /api/depth-charts` | `load_depth_charts()` | 2001– |
| `GET /api/draft/picks` | `load_draft_picks()` | 1980– |
| `GET /api/transactions` | `load_transactions()` | 1990– |
| `GET /api/trades` | `load_trades()` | 2002– |
| `GET /api/nextgen-stats` | `load_nextgen_stats()` | 2016– |
| `GET /api/espn/qbr` | `load_espn_qbr()` | 2006– |
| `GET /api/pfr/advstats` | `load_pfr_advstats()` | 2018– |
| `GET /api/combine` | `load_combine()` | 2000– |
| `GET /api/contracts` | `load_contracts()` | all-time |
| `GET /api/officials` | `load_officials()` | 2001– |

Public (no auth): `GET /` (docs), `GET /api` (index), `GET /api/health`, and
the OpenAPI routes. Everything else requires `Authorization: Bearer <key>`.

Conventions — every data response is the same envelope:

```json
{
  "meta": {
    "dataset": "teams",
    "rows": {"matched": 32, "returned": 32, "limit": 1000, "offset": 0},
    "request": {"seasons": [2026], "params": {}, "filters": {}},
    "cache": {"status": "HIT", "ttl_seconds": 86400, "cached_at": "…", "expires_at": "…"},
    "source": {"library": "nflreadpy", "loader": "load_teams"}
  },
  "data": [ /* one object per row */ ]
}
```

- `season` is repeatable (`?season=2023&season=2024`) and accepts `all`;
  it defaults to the current NFL season.
- `limit`/`offset` paginate; `meta.rows.matched` always reports the total.
- Teams are abbreviations (`KC`), players are GSIS ids (`00-0033873`), games
  are nflverse ids (`2026_01_KC_BAL`).
- `X-Cache` (`HIT`/`MISS`/`BYPASS`) and `X-Cache-TTL` headers report caching.

The full parameter list and the exact column set of every dataset are on the
docs page at `/`, generated from the app's own routes and from schemas
extracted from real data.

## Caching

Two layers:

1. **nflreadpy's filesystem cache** (`.cache/nflreadpy`) stores downloaded
   parquet files; its freshness window is tuned per request.
2. **Redis** caches the serialized response envelopes, keyed by dataset +
   seasons + variant + filters + pagination.

The Redis TTL depends on the dataset's volatility and where we are in the NFL
calendar (much shorter when games are likely in progress, much longer in the
offseason):

| TTL (seconds) | offseason | preseason | regular | gameday window | postseason |
| --- | --- | --- | --- | --- | --- |
| **static** (teams, combine, draft) | 1,209,600 | 86,400 | 86,400 | 21,600 | 259,200 |
| **weekly** (rosters, injuries, depth charts) | 604,800 | 43,200 | 21,600 | 900 | 86,400 |
| **daily** (schedules, stats, transactions) | 86,400 | 7,200 | 3,600 | 120 | 21,600 |
| **live** (play-by-play) | 86,400 | 600 | 900 | 60 | 300 |

Phase boundaries are approximate (regular season Sep 5 – Jan 7, postseason
Jan 8 – Feb 15, offseason Feb 16 – Jul 24, preseason Jul 25 – Sep 4). The
"gameday window" pseudo-phase applies Thu/Mon 19:00–24:00 and Sat/Sun
12:00–24:00 US/Eastern. Override any cell with `NFLVERSE_TTL_OVERRIDES`, e.g.
`{"live.gameday": 30}`.

If Redis is unreachable, requests still succeed with `X-Cache: BYPASS`
(set `CACHE_BYPASS_ON_ERROR=false` to fail closed with 503 instead).

## MCP

`POST /mcp` speaks Streamable HTTP (stateless) with the same Bearer
authentication as REST, plus CORS for browser-based clients. 19 tools mirror
the REST endpoints (`get_teams`, `get_team_stats`, `get_schedules`,
`get_plays`, ...). Every tool returns the same `{meta, data}` envelope and
supports `limit`/`offset` paging.

```python
from mcp import Client


class Bearer(httpx2.Auth):  # or any auth that sets the header
    ...


async with Client("http://localhost:8000/mcp", auth=Bearer("<key>")) as client:
    tools = (await client.list_tools()).tools
    result = await client.call_tool("get_team_stats", {"team": "KC", "seasons": [2026]})
    print(result.structured_content["meta"]["rows"])
```

Configure the MCP endpoint's Host allowlist (DNS-rebinding protection) with
`MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` when serving behind a hostname;
locally the localhost default just works.

## Configuration

All settings come from environment variables or `.env` (see
[`.env.example`](.env.example)):

| Variable | Default | Purpose |
| --- | --- | --- |
| `NFLVERSE_API_KEY` / `NFLVERSE_API_KEYS` | *(unset — all data requests 401)* | accepted Bearer keys |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection |
| `REDIS_KEY_PREFIX` | `nflverse-api:v1` | cache key namespace |
| `CACHE_BYPASS_ON_ERROR` | `true` | degrade or fail when Redis is down |
| `NFLVERSE_TTL_OVERRIDES` | *(unset)* | JSON TTL overrides |
| `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` | *(localhost only)* | MCP transport security |
| `NFLREADPY_*` | filesystem cache, 1h | upstream library config |

## Development

```bash
uv sync                                   # install deps (incl. dev)
uv run pytest                             # fast test suite (62 tests)
uv run pytest -m network                  # include tests that download data
uv run ruff check . && uv run ruff format --check .
uv run python scripts/extract_schemas.py  # refresh docs schemas from real data
uv run python scripts/verify_live.py       # end-to-end checks vs a running server
docker compose up --build                 # full stack in Docker
```

Project layout:

```
src/nflverse_api/
├── main.py          # app factory, lifespan, mounts
├── config.py        # settings (env / .env)
├── auth.py          # Bearer dependency for REST routes
├── cache.py         # Redis client with graceful degradation
├── calendar.py      # NFL calendar phase + gameday-window logic
├── ttl.py           # TTL policy table + overrides
├── datasets.py      # registry: one spec per nflreadpy dataset
├── service.py       # load → filter → paginate → cache → serialize
├── mcp_server.py    # MCP tools, auth middleware, CORS
├── docs_page.py     # HTML docs generated from the live app
├── routers/         # public meta routes + authenticated data routes
└── data/dataset_schemas.json   # real column schemas (extracted)
```

## Data credits

Data by [nflverse](https://github.com/nflverse), downloaded by
[nflreadpy](https://github.com/nflverse/nflreadpy) from
[nflverse-data](https://github.com/nflverse/nflverse-data) and
[dynastyprocess](https://github.com/dynastyprocess/data), redistributed under
their licenses (CC-BY 4.0 for most datasets). Column documentation:
[nflverse.com/dictionary](https://nflverse.com/dictionary).
