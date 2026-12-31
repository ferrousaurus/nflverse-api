"""The documentation page served at ``/``.

Generated from the live FastAPI app (routes and their declared parameters),
the dataset registry, the extracted dataset schemas
(``data/dataset_schemas.json``), the TTL policy, and the MCP server's tool
list - so the documentation cannot drift from the implementation.
"""

from __future__ import annotations

import html
import json
import typing
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute

from . import __version__
from .calendar import calendar_snapshot
from .config import get_settings
from .datasets import REGISTRY
from .ttl import Volatility, cache_ttl, ttl_table

__all__ = ["get_docs_page"]

_SCHEMAS_PATH = Path(__file__).parent / "data" / "dataset_schemas.json"
# (weakref to the app, rendered page) keyed by id(app): if an app is garbage
# collected and its id is reused, the weakref no longer matches and the page
# is rebuilt for the new app.
_page_cache: dict[int, tuple[Any, str]] = {}


def _load_schemas() -> dict[str, Any]:
    if not _SCHEMAS_PATH.exists():
        return {}
    return json.loads(_SCHEMAS_PATH.read_text())


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _type_name(annotation: Any) -> str:
    """Human-readable rendering of a parameter annotation."""
    if annotation is None or annotation is type(None):
        return "string"
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is typing.Literal:
        return " / ".join(_esc(a) for a in args)
    if origin in (list, list):
        inner = f" of {_type_name(args[0])}" if args else ""
        return f"list{inner}"
    if origin is typing.Union:
        # Optionality is communicated by the Required/Default columns.
        parts = [_type_name(a) for a in args if a is not type(None)]
        return " | ".join(parts)
    name = getattr(annotation, "__name__", str(annotation))
    return {
        "int": "integer",
        "str": "string",
        "bool": "boolean",
        "float": "number",
    }.get(name, name)


def _iter_api_routes(app: Any) -> list[APIRoute]:
    """Collect APIRoutes recursively.

    FastAPI >= 0.170 wraps included routers in _IncludedRouter objects that
    keep their routes on `original_router`; older versions flatten everything
    into `app.routes`. Handle both.
    """

    def walk(routes: list[Any]) -> list[APIRoute]:
        found: list[APIRoute] = []
        for route in routes:
            if isinstance(route, APIRoute):
                found.append(route)
                continue
            original = getattr(route, "original_router", None)
            if original is not None:
                found.extend(walk(original.routes))
            elif getattr(route, "routes", None) is not None:
                found.extend(walk(route.routes))
        return found

    return walk(list(app.routes))


def _route_params(route: APIRoute) -> list[dict[str, str]]:
    from pydantic_core import PydanticUndefined

    rows: list[dict[str, str]] = []
    dependant = route.dependant
    for group in (dependant.path_params, dependant.query_params):
        for param in group:
            info = param.field_info
            description = getattr(info, "description", "") or ""
            default = getattr(param, "default", None)
            required = default is PydanticUndefined
            default_text = (
                "<em>required</em>" if required else _esc(default if default is not None else "null")
            )
            annotation = getattr(info, "annotation", None) or getattr(param, "type_", None)
            rows.append(
                {
                    "name": _esc(param.name),
                    "location": "path" if group is dependant.path_params else "query",
                    "type": _type_name(annotation),
                    "required": "yes" if required else "no",
                    "default": default_text,
                    "description": _esc(description),
                }
            )
    return rows


def _params_table(rows: list[dict[str, str]]) -> str:
    if not rows:
        return "<p><em>No parameters.</em></p>"
    body = "".join(
        f"<tr><td><code>{r['name']}</code></td><td>{r['location']}</td><td>{r['type']}</td>"
        f"<td>{r['required']}</td><td><code>{r['default']}</code></td>"
        f"<td>{r['description']}</td></tr>"
        for r in rows
    )
    return (
        "<table><thead><tr><th>Parameter</th><th>In</th><th>Type</th>"
        "<th>Required</th><th>Default</th><th>Description</th></tr></thead>"
        f"<tbody>{body}</tbody></table>"
    )


def _schema_section(spec: Any, schemas: dict[str, Any]) -> str:
    """Data shape for a dataset: column list + sample row, verified against real data."""
    dataset = schemas.get("datasets", {})
    reference_season = schemas.get("reference_season", "?")
    variants = spec.variant_schemas or (((), spec.dataset_id),)
    parts: list[str] = []
    seen: set[str] = set()
    for values, key in variants:
        if key in seen or key not in dataset:
            continue
        seen.add(key)
        record = dataset[key]
        label = (
            f"Columns ({len(record['columns'])})"
            if len(variants) == 1 or not values
            else f"Columns ({len(record['columns'])}) - {'/'.join(values)}"
        )
        column_rows = "".join(
            f"<tr><td><code>{_esc(name)}</code></td><td>{_esc(dtype)}</td></tr>"
            for name, dtype in record["columns"]
        )
        sample_items = list(record.get("sample", {}).items())
        shown, hidden = sample_items[:25], max(0, len(sample_items) - 25)
        sample_json = json.dumps(dict(shown), indent=2, ensure_ascii=False)
        if hidden:
            sample_json += f"\n… (+{hidden} more fields)"
        more = ""
        if len(variants) > 1 and len(seen) < len({k for _v, k in variants}):
            more = " Variant column sets are similar; each variant's exact schema is in the sample row."
        parts.append(
            f"<details><summary>{_esc(label)} - {record['n_rows']:,} rows in reference season "
            f"{_esc(reference_season)}{more}</summary><table><thead><tr><th>Column</th>"
            f"<th>Type</th></tr></thead><tbody>{column_rows}</tbody></table>"
            f"<p>Example row:</p><pre>{_esc(sample_json)}</pre></details>"
        )
    if parts:
        return "".join(parts)
    return (
        "<p><em>Schema not extracted yet. Run <code>uv run python scripts/extract_schemas.py</code> "
        "and restart.</em></p>"
    )


def _ttl_section() -> str:
    snapshot = calendar_snapshot()
    settings = get_settings()
    try:
        overrides = settings.ttl_overrides_map
    except ValueError:
        overrides = {}
    table = ttl_table(overrides)
    phases = ["offseason", "preseason", "regular", "gameday", "postseason"]
    header = "".join(f"<th>{p}</th>" for p in phases)
    rows = ""
    for volatility, row in table.items():
        cells = ""
        for phase in phases:
            seconds = row.get(phase, 0)
            active = snapshot["phase"] == phase or (snapshot["gameday_window"] and phase == "gameday")
            style = ' class="active"' if active else ""
            cells += f"<td{style}>{seconds:,}s</td>"
        rows += f"<tr><td><strong>{volatility}</strong><br><small>{_esc(row['description'])}</small></td>{cells}</tr>"
    example = {"live.gameday": 30, "daily.offseason": 86400}
    return f"""
<h2 id="caching">Caching</h2>
<p>Every response is cached in Redis. The TTL is chosen from the dataset's volatility
(how often the data changes) and where we are in the NFL calendar: much shorter when
games are likely in progress, much longer in the offseason. Right now it is
<strong>{_esc(snapshot["phase"])}</strong>{" with a live-game window in progress" if snapshot["gameday_window"] else ""},
so for example play-by-play responses are cached for
<strong>{cache_ttl(Volatility.LIVE, overrides=overrides).seconds:,} seconds</strong>.</p>
<table class="ttl"><thead><tr><th>TTL (seconds) by volatility</th>{header}</tr></thead><tbody>{rows}</tbody></table>
<p>The current calendar cell is highlighted. Phase boundaries are approximate
(<em>regular season</em> Sep 5 - Jan 7, <em>postseason</em> Jan 8 - Feb 15,
<em>offseason</em> Feb 16 - Jul 24, <em>preseason</em> Jul 25 - Sep 4; the
<em>gameday</em> column applies Thu/Mon 19:00-24:00, Sat/Sun 12:00-24:00 US/Eastern).</p>
<p>Inspect caching per response with the <code>X-Cache</code> (HIT / MISS / BYPASS) and
<code>X-Cache-TTL</code> response headers, or <code>meta.cache</code> in the body.
If Redis is unavailable the API serves fresh data with <code>X-Cache: BYPASS</code>
(set <code>CACHE_BYPASS_ON_ERROR=false</code> to fail closed instead). Override any
cell with the <code>NFLVERSE_TTL_OVERRIDES</code> environment variable as JSON, e.g.
<code>{_esc(json.dumps(example))}</code>.</p>
"""


async def _mcp_section(app: Any) -> str:
    tools: list[Any] = []
    server = getattr(app.state, "mcp_server", None)
    if server is not None:
        try:
            listed = await server.list_tools()
            tools = listed.tools if hasattr(listed, "tools") else list(listed)
        except Exception:  # pragma: no cover - docs must render regardless
            tools = []
    rows = "".join(
        f"<tr><td><code>{_esc(tool.name)}</code></td><td>{_esc(tool.description or '')}</td></tr>"
        for tool in sorted(tools, key=lambda t: t.name or "")
    )
    return f"""
<h2 id="mcp">MCP endpoint</h2>
<p>The same data is available as <a href="https://modelcontextprotocol.io">Model Context
Protocol</a> tools via Streamable HTTP (stateless) at <code>POST /mcp</code>. Authentication
is the same Bearer key as the REST API; CORS is enabled for browser-based clients.</p>
<p>Python example:</p>
<pre>from mcp import Client

async with Client("http://localhost:8000/mcp", headers={{"Authorization": "Bearer &lt;key&gt;"}}) as client:
    result = await client.call_tool("get_teams", {{}})
    print(result.structured_content)</pre>
<h3>Tools ({len(tools)})</h3>
<table><thead><tr><th>Tool</th><th>Description</th></tr></thead><tbody>{rows}</tbody></table>
"""


def _endpoint_sections(app: Any, schemas: dict[str, Any]) -> str:
    routes = [r for r in _iter_api_routes(app) if r.path.startswith("/api/")]
    by_tag: dict[str, list[APIRoute]] = {}
    for route in routes:
        tag = (route.tags or ["meta"])[0]
        by_tag.setdefault(tag, []).append(route)

    order = [t for t in REGISTRY if t in by_tag] + [t for t in by_tag if t not in REGISTRY]
    sections: list[str] = ['<h2 id="endpoints">Endpoints</h2>']
    nav: list[str] = []
    for tag in order:
        spec = REGISTRY.get(tag)
        tag_routes = sorted(by_tag[tag], key=lambda r: (len(r.path), r.path))
        anchor = f"endpoint-{tag}"
        nav.append(f'<a href="#{anchor}">{_esc(spec.label if spec else tag)}</a>')
        heading = _esc(spec.label if spec else tag)
        if spec:
            season_note = (
                "Not season-scoped."
                if spec.season_kind == "none"
                else (
                    f"Seasons {spec.min_season} - current"
                    if spec.min_season
                    else "Seasons: see request validation"
                )
                + (" (roster year: rolls over mid-March)" if spec.season_kind == "roster_season" else "")
            )
            sections.append(
                f"""
<section id="{anchor}">
<h3>{heading} <span class="chip {_esc(spec.volatility)}">{_esc(spec.volatility)} cache</span></h3>
<p>{_esc(spec.description)}</p>
<p><small>Availability: {_esc(season_note)} &middot;
nflreadpy loader: <code>{_esc(spec.loader)}</code> &middot;
<a href="{_esc(spec.data_dictionary)}">nflverse data dictionary</a></small></p>
"""
            )
        else:
            sections.append(f'<section id="{anchor}"><h3>{heading}</h3>')
        for route in tag_routes:
            method = ", ".join(sorted(m for m in route.methods if m != "HEAD"))
            params = _route_params(route)
            summary = route.summary or route.name or route.path
            sections.append(
                f"<h4><span class='method'>{_esc(method)}</span> <code>{_esc(route.path)}</code>"
                f" &mdash; {_esc(summary)}</h4>{_params_table(params)}"
            )
        if spec:
            sections.append(_schema_section(spec, schemas))
        sections.append("</section>")
    return "\n".join(sections) + f'<p class="nav">Jump to: {" &middot; ".join(nav)}</p>'


async def _build(app: Any) -> str:
    schemas = _load_schemas()
    settings = get_settings()
    auth_configured = bool(settings.accepted_api_keys)
    auth_note = (
        "The server currently has API keys configured."
        if auth_configured
        else "<strong>Warning:</strong> no API keys are configured on this server; protected endpoints will reject every request until NFLVERSE_API_KEY is set."
    )
    envelope_example = {
        "meta": {
            "dataset": "teams",
            "rows": {"matched": 32, "returned": 32, "limit": 1000, "offset": 0},
            "request": {"seasons": [2026], "params": {}, "filters": {}},
            "cache": {
                "status": "HIT",
                "ttl_seconds": 86400,
                "cached_at": "…",
                "expires_at": "…",
            },
            "source": {"library": "nflreadpy", "loader": "load_teams"},
        },
        "data": [{"team_abbr": "KC", "team_name": "Kansas City Chiefs", "…": "…"}],
    }
    body = f"""
<header>
<h1>nflverse API</h1>
<p class="sub">NFL data from <a href="https://github.com/nflverse">nflverse</a> via
<a href="https://github.com/nflverse/nflreadpy">nflreadpy</a>, served by FastAPI and cached in Redis.
Version {_esc(__version__)}.</p>
<nav>
<a href="#authentication">Authentication</a> &middot;
<a href="#conventions">Conventions</a> &middot;
<a href="#caching">Caching</a> &middot;
<a href="#endpoints">Endpoints</a> &middot;
<a href="#mcp">MCP</a> &middot;
<a href="/api/docs">Swagger UI</a> &middot;
<a href="/api/redoc">ReDoc</a> &middot;
<a href="/api/openapi.json">OpenAPI JSON</a>
</nav>
</header>

<h2 id="authentication">Authentication</h2>
<p>All endpoints that serve nflverse data (everything under <code>/api/</code> except
<code>/api</code> and <code>/api/health</code>) and the MCP endpoint require a Bearer token:</p>
<pre>curl -H "Authorization: Bearer &lt;key&gt;" http://localhost:8000/api/teams</pre>
<p>{auth_note} Keys are set with the <code>NFLVERSE_API_KEY</code> (single) or
<code>NFLVERSE_API_KEYS</code> (comma-separated) environment variables. This page,
<code>/api</code>, <code>/api/health</code> and the OpenAPI docs are public.</p>

<h2 id="conventions">Conventions</h2>
<h3>Response envelope</h3>
<p>Every data endpoint returns the same envelope:</p>
<pre>{_esc(json.dumps(envelope_example, indent=2))}</pre>
<p><code>meta.rows.matched</code> is the total number of rows matching your filters;
<code>data</code> holds at most <code>limit</code> of them starting at <code>offset</code>.</p>
<h3>Seasons</h3>
<p><code>season</code> is repeatable and accepts the literal <code>all</code>:</p>
<pre>GET /api/schedules?season=2024&amp;season=2025
GET /api/team-stats?season=all   (see each endpoint for availability)</pre>
<p>The default is the current NFL season. Roster-keyed datasets (rosters, injuries,
depth charts, transactions) use the roster year, which rolls over in mid-March.</p>
<h3>Identifiers</h3>
<ul>
<li>Teams: 2-4 letter abbreviations (<code>KC</code>, <code>SF</code>, <code>WAS</code>) - see <code>GET /api/teams</code>.</li>
<li>Players: GSIS ids (<code>00-0034741</code>) - see <code>GET /api/players</code>.</li>
<li>Games: nflverse game ids (<code>2026_01_KC_BAL</code> = season_week_away_home) - see <code>GET /api/schedules</code>.</li>
</ul>

{_ttl_section()}
{_endpoint_sections(app, schemas)}
{await _mcp_section(app)}

<h2 id="sources">Data sources &amp; licensing</h2>
<p>Data is downloaded and cached by <a href="https://github.com/nflverse/nflreadpy">nflreadpy</a>
from the <a href="https://github.com/nflverse/nflverse-data">nflverse-data</a> and
<a href="https://github.com/dynastyprocess/data">dynastyprocess</a> repositories, and
redistributed here under their licenses (CC-BY 4.0 for most datasets). Column
documentation: <a href="https://nflverse.com/dictionary">nflverse.com/dictionary</a>.
Schemas on this page were extracted from real data (reference season
{_esc(schemas.get("reference_season", "?"))}) by <code>scripts/extract_schemas.py</code>.</p>
<footer>nflverse-api {_esc(__version__)} &middot; <code>GET /api/health</code> for status</footer>
"""
    return _PAGE_TEMPLATE.replace("<!--BODY-->", body)


_PAGE_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>nflverse API documentation</title>
<style>
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { font: 16px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
       margin: 0 auto; max-width: 980px; padding: 0 20px 80px; color: #1a1a2e; background: #fafafa; }
header { border-bottom: 3px solid #026937; margin-bottom: 24px; padding-bottom: 12px; }
h1 { margin: 24px 0 4px; color: #026937; }
h2 { margin-top: 44px; border-bottom: 1px solid #ddd; padding-bottom: 6px; }
h3 { margin-top: 28px; }
h4 { margin: 20px 0 8px; }
code, pre { font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
code { background: #eef; padding: 1px 5px; border-radius: 4px; }
pre { background: #1a1a2e; color: #e8e8f0; padding: 14px; border-radius: 8px; overflow-x: auto; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; margin: 10px 0 18px; font-size: 14px; }
th, td { border: 1px solid #ddd; padding: 6px 9px; text-align: left; vertical-align: top; }
th { background: #f0f0f5; }
tr:nth-child(even) td { background: #f7f7fa; }
td.active { background: #d9f2e3; font-weight: 600; }
details { border: 1px solid #ddd; border-radius: 6px; padding: 8px 12px; margin: 8px 0; background: #fff; }
summary { cursor: pointer; font-weight: 600; }
.method { background: #026937; color: #fff; border-radius: 4px; padding: 2px 7px; font-size: 13px; }
.chip { font-size: 12px; border-radius: 10px; padding: 2px 9px; color: #fff; vertical-align: middle; }
.chip.static { background: #5a6472; } .chip.weekly { background: #026937; }
.chip.daily { background: #b3452c; } .chip.live { background: #8b1e3f; }
nav a, .nav a { margin-right: 6px; }
.sub { color: #555; margin-top: 0; }
footer { margin-top: 48px; color: #888; font-size: 13px; border-top: 1px solid #eee; padding-top: 12px; }
</style>
</head>
<body><!--BODY--></body>
</html>
"""


async def get_docs_page(app: Any) -> str:
    """Render (and cache) the documentation page for an app instance."""
    import weakref

    entry = _page_cache.get(id(app))
    if entry is not None and entry[0]() is app:
        return entry[1]
    page = await _build(app)
    _page_cache[id(app)] = (weakref.ref(app), page)
    return page
