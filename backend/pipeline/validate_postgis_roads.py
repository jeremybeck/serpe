#!/usr/bin/env python3
"""Validate Serpe road data loaded into PostGIS."""

from __future__ import annotations

import argparse
import logging
import os
from dataclasses import dataclass

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

LOGGER = logging.getLogger("validate_postgis_roads")


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate loaded Serpe PostGIS roads.")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="Postgres/PostGIS URL. Defaults to DATABASE_URL.",
    )
    parser.add_argument("--min-road-count", type=int, default=1)
    parser.add_argument(
        "--bbox",
        default="-109.1,36.9,-102.0,41.1",
        help="Known-area smoke bbox as min_lon,min_lat,max_lon,max_lat.",
    )
    parser.add_argument("--known-road", default="CO 92")
    parser.add_argument("--top-limit", type=int, default=10)
    return parser.parse_args()


def engine_url(database_url: str) -> str:
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    return database_url


def make_engine(database_url: str) -> Engine:
    return create_engine(engine_url(database_url), future=True)


def parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = [float(part.strip()) for part in value.split(",")]
    if len(parts) != 4:
        raise ValueError("--bbox must be min_lon,min_lat,max_lon,max_lat")
    return parts[0], parts[1], parts[2], parts[3]


def run_checks(engine: Engine, min_road_count: int, bbox: str, known_road: str, top_limit: int) -> list[CheckResult]:
    min_lon, min_lat, max_lon, max_lat = parse_bbox(bbox)
    checks: list[CheckResult] = []
    with engine.begin() as conn:
        total = conn.execute(text("select count(*) from roads")).scalar_one()
        checks.append(CheckResult("road_count", total >= min_road_count, f"{total} roads loaded"))

        road_search_table = conn.execute(text("select to_regclass('public.road_search')")).scalar_one()
        if road_search_table:
            search_total = conn.execute(text("select count(*) from road_search")).scalar_one()
            checks.append(
                CheckResult(
                    "road_search_count",
                    search_total >= min_road_count,
                    f"{search_total} searchable roads",
                )
            )
        else:
            checks.append(CheckResult("road_search_count", False, "road_search table is missing"))

        invalid = conn.execute(
            text("select count(*) from roads where geom is not null and not ST_IsValid(geom)")
        ).scalar_one()
        checks.append(CheckResult("valid_geometries", invalid == 0, f"{invalid} invalid geometries"))

        srids = conn.execute(
            text(
                """
                select coalesce(ST_SRID(geom), 0) as srid, count(*)
                from roads
                group by coalesce(ST_SRID(geom), 0)
                order by srid
                """
            )
        ).all()
        bad_srids = [f"{row.srid}:{row.count}" for row in srids if row.srid != 4326]
        checks.append(
            CheckResult(
                "srid_4326",
                not bad_srids and bool(srids),
                "distribution " + ", ".join(f"{row.srid}:{row.count}" for row in srids),
            )
        )

        null_names = conn.execute(text("select count(*) from roads where road_name is null or road_name = ''")).scalar_one()
        checks.append(CheckResult("road_names", null_names == 0, f"{null_names} missing names"))

        missing_scores = conn.execute(text("select count(*) from roads where score is null")).scalar_one()
        checks.append(CheckResult("scores", missing_scores == 0, f"{missing_scores} missing scores"))

        bbox_count = conn.execute(
            text(
                """
                with area as (
                  select ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326) as geom
                )
                select count(*)
                from roads, area
                where roads.geom && area.geom
                  and ST_Intersects(roads.geom, area.geom)
                """
            ),
            {
                "min_lon": min_lon,
                "min_lat": min_lat,
                "max_lon": max_lon,
                "max_lat": max_lat,
            },
        ).scalar_one()
        checks.append(CheckResult("bbox_smoke", bbox_count > 0, f"{bbox_count} roads intersect bbox {bbox}"))

        known_count = conn.execute(
            text("select count(*) from roads where road_name ilike :known_road"),
            {"known_road": f"%{known_road}%"},
        ).scalar_one()
        checks.append(CheckResult("known_road", known_count > 0, f"{known_count} rows match {known_road!r}"))

        top_roads = conn.execute(
            text(
                """
                select road_name, highway, length_mi, fd_peak, score
                from roads
                order by score desc nulls last, fd_peak desc nulls last
                limit :top_limit
                """
            ),
            {"top_limit": top_limit},
        ).all()
        top_detail = "; ".join(
            f"{row.road_name} ({row.highway}, score={row.score:.4f})"
            for row in top_roads
            if row.score is not None
        )
        checks.append(CheckResult("top_roads", bool(top_roads), top_detail or "no top roads"))

        latest_run = conn.execute(
            text(
                """
                select id, status, road_count, finished_at
                from pipeline_runs
                order by started_at desc
                limit 1
                """
            )
        ).first()
        if latest_run:
            checks.append(
                CheckResult(
                    "latest_pipeline_run",
                    latest_run.status == "completed",
                    f"{latest_run.id} status={latest_run.status} road_count={latest_run.road_count}",
                )
            )
        else:
            checks.append(CheckResult("latest_pipeline_run", False, "no pipeline_runs rows"))
    return checks


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args()
    if not args.database_url:
        LOGGER.error("Missing --database-url or DATABASE_URL")
        return 2

    checks = run_checks(make_engine(args.database_url), args.min_road_count, args.bbox, args.known_road, args.top_limit)
    failed = [check for check in checks if not check.passed]
    for check in checks:
        status = "PASS" if check.passed else "FAIL"
        LOGGER.info("%s %-22s %s", status, check.name, check.detail)
    if failed:
        LOGGER.error("Validation failed: %s check(s) failed", len(failed))
        return 1
    LOGGER.info("Validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
