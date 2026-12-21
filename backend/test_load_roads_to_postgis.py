import os
import json
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import ANY, patch

import geopandas as gpd
import pyarrow.parquet as pq
from shapely.geometry import LineString, MultiLineString

sys.path.insert(0, os.path.dirname(__file__))

from pipeline import build_precomputed_roads as builder
from pipeline import load_roads_to_postgis as loader


RUN_ID = "00000000-0000-0000-0000-000000000001"


def road_frame(rows):
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def road_row(name: str | None, offset: float = 0.0):
    return {
        "path_id": f"fixture:{name}:{offset}",
        "stretch_id": f"parent:{name}:{offset}",
        "road_name": name,
        "highway": "primary",
        "length_m": 1000.0,
        "length_mi": 0.62,
        "avg_speed_kph": 72.0,
        "fd_overall": 1.1,
        "fd_peak": 1.3,
        "curvature_avg": 0.004,
        "curvature_peak": 0.012,
        "geometry": LineString([(-107.0 - offset, 38.0), (-107.1 - offset, 38.1)]),
    }


def road_row_without_geometry(name: str):
    row = road_row(name)
    row["geometry"] = None
    return row


class FakeTransaction:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class FakeConnection:
    def __init__(self, fail_on_roads_upsert: int | None = None):
        self.executions = []
        self.commits = 0
        self.roads_upserts = 0
        self.fail_on_roads_upsert = fail_on_roads_upsert

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def begin(self):
        return FakeTransaction()

    def commit(self):
        self.commits += 1

    def execute(self, statement, params=None):
        self.executions.append((statement, params))
        if statement is loader.UPSERT_ROADS_FROM_STAGING_SQL:
            self.roads_upserts += 1
            if self.fail_on_roads_upsert == self.roads_upserts:
                raise RuntimeError("boom")
        return None


class FakeEngine:
    def __init__(self, connection: FakeConnection):
        self.connection = connection

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


class BatchLoaderTest(unittest.TestCase):
    def setUp(self):
        # These tests isolate batching/SQL dispatch; real census behavior is
        # verified against PostGIS in test_replace_postgis.py.
        for name in ('prepare_census','refresh_census'):
            patcher = patch.object(loader,name)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_road_search_migration_defines_serving_table_and_indexes(self):
        migration = Path(__file__).parent / "migrations" / "004_create_road_search.sql"
        sql = migration.read_text(encoding="utf-8")

        self.assertIn("create table if not exists road_search", sql)
        self.assertIn("road_id uuid primary key references roads(id)", sql)
        self.assertIn("road_search_bbox_gix", sql)
        self.assertIn("road_search_interesting_bbox_gix", sql)

    def test_loader_uses_pipeline_identity_and_preserves_attributes(self):
        row = road_row("CO 92")
        row.update(path_id="pipeline-path", stretch_id="pipeline-stretch", path_index=2, path_count=3,
                   way_ids=[103, 101], highway_dominant="secondary", ref="CO 92", lanes_min=2,
                   lanes_max=3, maxspeed_mph=45, properties='{"way_attributes":[{"surface":"asphalt"}]}')
        params = loader.road_params(road_frame([row]).iloc[0], RUN_ID, "CO", .0005)
        self.assertEqual(params["stable_id"], "pipeline-path")
        self.assertEqual(params["stretch_id"], "pipeline-stretch")
        self.assertEqual(params["way_ids"], [101, 103])
        self.assertEqual(params["path_index"], 2)
        self.assertEqual(params["maxspeed_mph"], 45)
        self.assertIn("way_attributes", json.loads(params["properties"]))
        row["section_id"] = "future-section"
        self.assertEqual(loader.road_params(road_frame([row]).iloc[0], RUN_ID, "CO", .0005)["stable_id"], "future-section")

    def test_loader_rejects_multipart_pipeline_row_without_truncation(self):
        row = road_row("Branched")
        row["geometry"] = MultiLineString([[(0, 0), (1, 0)], [(1, 0), (1, 1)]])
        with self.assertRaisesRegex(ValueError, "MultiLineString"):
            loader.road_params(road_frame([row]).iloc[0], RUN_ID, "CO", .0005)

    def test_loader_rejects_parent_id_for_a_multi_path_row(self):
        row = road_row("Branched")
        row.pop("path_id")
        row["path_count"] = 2
        with self.assertRaisesRegex(ValueError, "distinct pipeline path id"):
            loader.road_params(road_frame([row]).iloc[0], RUN_ID, "CO", .0005)

    def test_loader_rejects_missing_pipeline_identity(self):
        row = road_row("Legacy")
        row.pop("path_id")
        row.pop("stretch_id")
        with self.assertRaisesRegex(ValueError, "Missing pipeline identity"):
            loader.road_params(road_frame([row]).iloc[0], RUN_ID, "CO", .0005)

    def test_batch_loader_uses_one_staging_and_upsert_cycle_per_batch(self):
        rows = road_frame([road_row("CO 92", 0.0), road_row("US 50", 0.1), road_row("CO 141", 0.2)])
        connection = FakeConnection()

        loaded = loader.load_to_postgis(
            FakeEngine(connection),
            rows,
            RUN_ID,
            "CO",
            0.0005,
            skip_road_details=False,
            batch_size=2,
            progress_interval=0,
        )

        self.assertEqual(loaded, 3)
        self.assertEqual(self.count_statement(connection, loader.INSERT_STAGING_SQL), 2)
        self.assertEqual(self.count_statement(connection, loader.UPSERT_ROADS_FROM_STAGING_SQL), 2)
        self.assertEqual(self.count_statement(connection, loader.UPSERT_DETAILS_FROM_STAGING_SQL), 2)
        self.assertEqual(self.count_statement(connection, loader.REFRESH_ROAD_SEARCH_SQL), 1)

    def test_batch_loader_skips_rows_without_required_fields(self):
        rows = road_frame([road_row("CO 92", 0.0), road_row(None, 0.1), road_row_without_geometry("US 50")])
        connection = FakeConnection()

        loaded = loader.load_to_postgis(
            FakeEngine(connection),
            rows,
            RUN_ID,
            "CO",
            0.0005,
            skip_road_details=False,
            batch_size=100,
            progress_interval=0,
        )

        self.assertEqual(loaded, 1)
        stage_params = self.params_for_statement(connection, loader.INSERT_STAGING_SQL)
        self.assertEqual(len(stage_params), 1)
        self.assertEqual(stage_params[0]["road_name"], "CO 92")

    def test_batch_loader_can_skip_road_details(self):
        rows = road_frame([road_row("CO 92", 0.0), road_row("US 50", 0.1)])
        connection = FakeConnection()

        loaded = loader.load_to_postgis(
            FakeEngine(connection),
            rows,
            RUN_ID,
            "CO",
            0.0005,
            skip_road_details=True,
            batch_size=1,
            progress_interval=0,
        )

        self.assertEqual(loaded, 2)
        self.assertEqual(self.count_statement(connection, loader.UPSERT_ROADS_FROM_STAGING_SQL), 2)
        self.assertEqual(self.count_statement(connection, loader.UPSERT_DETAILS_FROM_STAGING_SQL), 0)

    def test_batch_loader_can_skip_road_search_refresh(self):
        rows = road_frame([road_row("CO 92", 0.0)])
        connection = FakeConnection()

        loaded = loader.load_to_postgis(
            FakeEngine(connection),
            rows,
            RUN_ID,
            "CO",
            0.0005,
            skip_road_details=True,
            batch_size=1,
            progress_interval=0,
            refresh_search=False,
        )

        self.assertEqual(loaded, 1)
        self.assertEqual(self.count_statement(connection, loader.REFRESH_ROAD_SEARCH_SQL), 0)

    def test_refresh_road_search_maintains_serving_table(self):
        connection = FakeConnection()

        loader.refresh_road_search(FakeEngine(connection))

        self.assertEqual(self.count_statement(connection, loader.CREATE_ROAD_SEARCH_SQL), 1)
        self.assertEqual(self.count_statement(connection, loader.REFRESH_ROAD_SEARCH_SQL), 1)
        self.assertEqual(self.count_statement(connection, loader.DELETE_STALE_ROAD_SEARCH_SQL), 1)
        for statement in loader.CREATE_ROAD_SEARCH_INDEX_SQL:
            self.assertEqual(self.count_statement(connection, statement), 1)

    def test_batch_loader_failure_reports_committed_count(self):
        rows = road_frame([road_row("CO 92", 0.0), road_row("US 50", 0.1)])
        connection = FakeConnection(fail_on_roads_upsert=2)

        with self.assertRaises(loader.LoadPostGISError) as error:
            loader.load_to_postgis(
                FakeEngine(connection),
                rows,
                RUN_ID,
                "CO",
                0.0005,
                skip_road_details=False,
                batch_size=1,
                progress_interval=0,
            )

        self.assertEqual(error.exception.loaded_count, 1)

    def test_main_marks_failed_run_with_partial_count(self):
        with tempfile.NamedTemporaryFile() as temp_file, patch.object(loader, "parse_args") as parse_args, patch.object(
            loader, "make_engine", return_value=object()
        ), patch.object(loader, "create_pipeline_run", return_value=RUN_ID), patch.object(
            loader, "iter_road_batches", return_value=[road_frame([road_row("CO 92")])]
        ) as iter_road_batches, patch.object(
            loader,
            "load_to_postgis",
            side_effect=loader.LoadPostGISError("Load failed after 17 committed rows", 17),
        ), patch.object(
            loader, "finish_pipeline_run"
        ) as finish_pipeline_run:
            parse_args.return_value = Namespace(
                database_url="postgresql://example/db",
                input=temp_file.name,
                region="CO",
                source_name="precomputed_roads.parquet",
                source_pbf_path=None,
                highways="primary,secondary",
                notes=None,
                simplify_tolerance=0.0005,
                skip_road_details=False,
                batch_size=1000,
                progress_interval=5000,
                skip_road_search_refresh=False,
                refresh_road_search_only=False,
            )

            result = loader.main()

        self.assertEqual(result, 1)
        iter_road_batches.assert_called_with(Path(temp_file.name), 1000)
        finish_pipeline_run.assert_called_with(
            ANY,
            RUN_ID,
            "failed",
            17,
            notes="Load failed after 17 committed rows",
        )

    def test_main_can_refresh_road_search_without_loading_parquet(self):
        engine = object()
        with patch.object(loader, "parse_args") as parse_args, patch.object(
            loader, "make_engine", return_value=engine
        ) as make_engine, patch.object(loader, "refresh_road_search") as refresh_road_search:
            parse_args.return_value = Namespace(
                database_url="postgresql://example/db",
                input="/does/not/matter.parquet",
                refresh_road_search_only=True,
            )

            result = loader.main()

        self.assertEqual(result, 0)
        make_engine.assert_called_once_with("postgresql://example/db")
        refresh_road_search.assert_called_once_with(engine)

    def test_iter_road_batches_reads_streaming_builder_geoparquet(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "roads.parquet"
            table = builder.rows_to_table(
                [
                    {
                        **road_row("CO 92"),
                        "region": "US",
                        "score": 1.3,
                        "geometry": road_row("CO 92")["geometry"].wkb,
                    }
                ]
            )
            pq.write_table(table, path)

            batches = list(loader.iter_road_batches(path, batch_size=1))

        self.assertEqual(len(batches), 1)
        self.assertEqual(len(batches[0]), 1)
        self.assertEqual(batches[0].crs.to_epsg(), 4326)
        self.assertEqual(batches[0].iloc[0]["road_name"], "CO 92")
        self.assertIsInstance(batches[0].iloc[0].geometry, LineString)

    def test_iter_road_batches_reads_existing_geopandas_parquet(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "roads.parquet"
            road_frame([road_row("CO 92"), road_row("US 50", 0.1)]).to_parquet(path, index=False)

            batches = list(loader.iter_road_batches(path, batch_size=1))

        self.assertEqual([len(batch) for batch in batches], [1, 1])
        self.assertEqual(batches[0].crs.to_epsg(), 4326)
        self.assertIsInstance(batches[0].iloc[0].geometry, LineString)

    @staticmethod
    def count_statement(connection: FakeConnection, statement) -> int:
        return sum(1 for executed, _ in connection.executions if executed is statement)

    @staticmethod
    def params_for_statement(connection: FakeConnection, statement):
        for executed, params in connection.executions:
            if executed is statement:
                return params
        return None


if __name__ == "__main__":
    unittest.main()
