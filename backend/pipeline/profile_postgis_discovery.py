#!/usr/bin/env python3
"""Read-only PostGIS discovery profiler for Render/local databases."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import json
import math
import time
import types
import subprocess
import re
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core import road_repository  # noqa: E402

LOGGER = logging.getLogger("profile_postgis_discovery")

PROFILE_BBOXES = {
    "golden_25km": (-105.55, 39.52, -104.95, 39.98),
    "la_25km": (-118.55, 33.90, -117.95, 34.35),
    "front_range_z8": (-106.4,38.5,-104.0,41.1),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Profile Serpe PostGIS discovery queries without modifying data.")
    parser.add_argument("--env-file", default=str(REPO_ROOT / ".env"), help="Optional .env file to load first.")
    parser.add_argument("--database-url", default=None, help="Database URL. Defaults to DATABASE_URL/.env.")
    parser.add_argument("--max-roads", type=int, default=1000)
    parser.add_argument("--statement-timeout-ms", type=int, default=25000)
    parser.add_argument('--iterations',type=int,default=30)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--baseline-ref',help='Full trusted repository commit SHA for before measurement.')
    parser.add_argument('--mode',choices=('legacy','browse'),default='legacy')
    parser.add_argument('--measure-only',action='store_true')
    return parser.parse_args()


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def engine_url(database_url: str) -> str:
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    return database_url


def redacted_url(database_url: str) -> str:
    parsed = urlsplit(database_url)
    if not parsed.scheme:
        return "<configured>"
    host = parsed.hostname or "unknown-host"
    port = f":{parsed.port}" if parsed.port else ""
    database = parsed.path or ""
    return f"{parsed.scheme}://<redacted>@{host}{port}{database}"


def make_engine(database_url: str) -> Engine:
    return create_engine(engine_url(database_url), future=True, connect_args={"connect_timeout": 8})


def base_params(bbox: tuple[float, float, float, float], max_roads: int) -> dict[str, float | int]:
    min_lon, min_lat, max_lon, max_lat = bbox
    return {
        "min_lon": min_lon,
        "min_lat": min_lat,
        "max_lon": max_lon,
        "max_lat": max_lat,
        "min_length_mi": 0,
        "min_speed_kph": 0,
        "max_roads": max_roads,
        "candidate_limit": road_repository.discovery_candidate_limit(max_roads),
        "min_interesting_curvature_peak": road_repository.min_interesting_curvature_peak(),
        "min_interesting_complexity": road_repository.min_interesting_complexity(),
    }


CANDIDATE_ONLY_SQL = text(
    """
    explain (analyze, buffers, timing, summary)
    select
      road_search.road_id as id,
      road_search.road_name,
      road_search.highway,
      road_search.region,
      road_search.length_mi,
      road_search.avg_speed_kph,
      road_search.fd_overall,
      road_search.fd_peak,
      road_search.curvature_avg,
      road_search.curvature_peak,
      road_search.score
    from road_search
    where road_search.bbox && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
      and coalesce(road_search.length_mi, 0) >= :min_length_mi
      and coalesce(road_search.avg_speed_kph, 0) >= :min_speed_kph
      and (
        coalesce(road_search.curvature_peak, 0) >= :min_interesting_curvature_peak
        or coalesce(road_search.fd_peak, 1) >= :min_interesting_complexity
        or coalesce(road_search.fd_overall, 1) >= :min_interesting_complexity
      )
    order by road_search.curvature_peak desc nulls last,
             road_search.curvature_avg desc nulls last,
             road_search.score desc nulls last,
             road_search.fd_peak desc nulls last,
             road_search.fd_overall desc nulls last
    limit :candidate_limit
    """
)


FULL_DISCOVERY_EXPLAIN_SQL = text(f"explain (analyze, buffers, timing, summary)\n{road_repository.DISCOVERY_SQL.text}")


def print_table_stats(conn) -> None:
    LOGGER.info("Table sizes")
    rows = conn.execute(
        text(
            """
            select c.relname,
                   c.reltuples::bigint as estimated_rows,
                   pg_size_pretty(pg_total_relation_size(c.oid)) as total_size
            from pg_class c
            join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = :schema
              and c.relname = any(:relations)
            order by c.relname
            """
        ),
        {"schema": "public", "relations": ["roads", "road_details", "road_search", "road_segments"]},
    ).all()
    for row in rows:
        LOGGER.info("  %-14s rows=%s size=%s", row.relname, row.estimated_rows, row.total_size)

    LOGGER.info("Stats freshness")
    stats = conn.execute(
        text(
            """
            select relname, last_analyze, last_autoanalyze, n_live_tup, n_dead_tup
            from pg_stat_user_tables
            where relname = any(:relations)
            order by relname
            """
        ),
        {"relations": ["roads", "road_details", "road_search", "road_segments"]},
    ).all()
    for row in stats:
        LOGGER.info(
            "  %-14s live=%s dead=%s analyze=%s autoanalyze=%s",
            row.relname,
            row.n_live_tup,
            row.n_dead_tup,
            row.last_analyze,
            row.last_autoanalyze,
        )


def summarize_plan(lines: list[str]) -> list[str]:
    needles = (
        "Execution Time",
        "Planning Time",
        "Sort Method",
        "Rows Removed",
        "Index Scan",
        "Bitmap",
        "Limit",
        "Buffers:",
        "actual time",
    )
    return [line for line in lines if any(needle in line for needle in needles)][-35:]


def run_explain(conn, label: str, statement, params: dict[str, float | int], timeout_ms: int) -> None:
    LOGGER.info("%s", label)
    with conn.begin():
        conn.execute(text("set transaction read only"))
        conn.execute(
            text("select set_config(:name, :value, true)"),
            {"name": "statement_timeout", "value": str(timeout_ms)},
        )
        lines = [row[0] for row in conn.execute(statement, params)]
    for line in summarize_plan(lines):
        LOGGER.info("  %s", line)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args()
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    load_env_file(Path(args.env_file))
    database_url = args.database_url or os.environ.get("DATABASE_URL")
    if not database_url:
        LOGGER.error("Missing --database-url or DATABASE_URL")
        return 2

    if args.iterations<2:raise ValueError('At least2 iterations required')
    os.environ['DATABASE_URL']=database_url
    module=road_repository
    if args.baseline_ref:
        if not re.fullmatch('[0-9a-f]{40}',args.baseline_ref):raise ValueError('Use a full trusted commit SHA')
        source=subprocess.check_output(['git','show',args.baseline_ref+':backend/core/road_repository.py'],cwd=REPO_ROOT,text=True)
        module=types.ModuleType('core._profile_baseline');module.__package__='core'
        exec(compile(source,'<trusted baseline road_repository>','exec'),module.__dict__)
    module.reset_engine_cache()
    report={'source':args.baseline_ref or 'working-checkout','mode':args.mode,'iterations':args.iterations,'warmup':3,'regions':{}}
    for name,bbox in PROFILE_BBOXES.items():
        if args.mode=='browse':
            from core.browse_repository import browse
            from api.browse import parse_filters
            filters=parse_filters({'bbox':','.join(map(str,bbox)),'zoom':'8'})
            call=lambda:browse(filters)
        else:
            call=lambda:module.query_roads_by_bbox(bbox,0,0,args.max_roads)
        for _ in range(3):call()
        samples=[]
        for _ in range(args.iterations):
            start=time.perf_counter();result=call();samples.append((time.perf_counter()-start)*1000)
        ordered=sorted(samples)
        report['regions'][name]={'p95_ms':ordered[math.ceil(.95*len(ordered))-1],
                                 'min_ms':ordered[0],'max_ms':ordered[-1],'rows':len(result['roads']) if isinstance(result,dict) else len(result)}
    if args.output:args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    if args.measure_only:return 0

    LOGGER.info("Database: %s", redacted_url(database_url))
    engine = make_engine(database_url)
    with engine.connect() as conn:
        print_table_stats(conn)
        conn.rollback()
        for name, bbox in PROFILE_BBOXES.items():
            params = base_params(bbox, args.max_roads)
            run_explain(conn, f"{name} candidate_only", CANDIDATE_ONLY_SQL, params, args.statement_timeout_ms)
            run_explain(conn, f"{name} full_discovery", FULL_DISCOVERY_EXPLAIN_SQL, params, args.statement_timeout_ms)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
