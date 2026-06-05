import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))

from core import precomputed, road_repository


ROAD_ROW = SimpleNamespace(
    id="4f9ad6bc-c727-4a19-bae6-bf4ed2db6fb3",
    road_name="CO 92",
    highway="primary",
    region="colorado",
    length_mi=12.5,
    avg_speed_kph=72.0,
    fd_overall=1.12,
    fd_peak=1.35,
    curvature_avg=0.004,
    curvature_peak=0.012,
    score=1.35,
    geometry={"type": "LineString", "coordinates": [[-107.0, 38.5], [-107.1, 38.6]]},
    center_geojson={"type": "Point", "coordinates": [-107.05, 38.55]},
    heatmap_segments=None,
    metrics={"fd_overall": 1.12, "curvature_avg": 0.004, "curvature_peak": 0.012},
)


class RoadRepositoryConversionTest(unittest.TestCase):
    def test_summary_conversion_preserves_frontend_fields(self):
        road = road_repository.road_summary_from_row(ROAD_ROW)

        self.assertEqual(road["id"], ROAD_ROW.id)
        self.assertEqual(road["source"], "postgis")
        self.assertEqual(road["road_name"], "CO 92")
        self.assertEqual(road["geometry"]["coordinates"], [[-107.0, 38.5], [-107.1, 38.6]])
        self.assertEqual(road["geometry"]["center"], [38.55, -107.05])
        for field in ("length_mi", "avg_speed_kph", "fd_overall", "fd_peak", "curvature_avg", "curvature_peak"):
            self.assertIn(field, road)

    def test_detail_conversion_matches_api_shape(self):
        details = road_repository.road_details_from_row(ROAD_ROW)

        self.assertEqual(details["source"], "postgis")
        self.assertEqual(details["road_name"], "CO 92")
        self.assertIn("metrics", details)
        self.assertIn("geometry", details)
        self.assertIn("heatmap", details)
        self.assertEqual(details["metrics"]["peak_curvature"], 0.012)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, *args, **kwargs):
        return FakeResult(self.rows)


class FakeEngine:
    def __init__(self, rows):
        self.rows = rows

    def connect(self):
        return FakeConnection(self.rows)


class RoadRepositoryQueryTest(unittest.TestCase):
    def test_query_roads_by_bbox_returns_serialized_rows(self):
        with patch.object(road_repository, "get_engine", return_value=FakeEngine([ROAD_ROW])):
            roads = road_repository.query_roads_by_bbox((-108, 38, -107, 39), 5.0, 40.0, 10)

        self.assertEqual(len(roads), 1)
        self.assertEqual(roads[0]["road_name"], "CO 92")
        self.assertEqual(roads[0]["source"], "postgis")

    def test_query_roads_by_bbox_handles_empty_results(self):
        with patch.object(road_repository, "get_engine", return_value=FakeEngine([])):
            roads = road_repository.query_roads_by_bbox((-108, 38, -107, 39), 5.0, 40.0, 10)

        self.assertEqual(roads, [])

    def test_detail_lookup_by_id_or_name(self):
        with patch.object(road_repository, "get_engine", return_value=FakeEngine([ROAD_ROW])):
            by_id = road_repository.get_road_details(road_id=ROAD_ROW.id)
            by_name = road_repository.get_road_details(road_name="CO 92")

        self.assertEqual(by_id["road_name"], "CO 92")
        self.assertEqual(by_name["road_name"], "CO 92")


class PrecomputedSourceSelectionTest(unittest.TestCase):
    def test_postgis_source_uses_repository(self):
        with patch.dict(os.environ, {"SERPE_DATA_SOURCE": "postgis"}, clear=False), patch.object(
            precomputed.road_repository,
            "query_roads_by_bbox",
            return_value=[{"road_name": "CO 92", "source": "postgis"}],
        ):
            roads = precomputed.query_precomputed((-108, 38, -107, 39), 5.0, 40.0, 10)

        self.assertEqual(roads[0]["source"], "postgis")
        self.assertEqual(precomputed.get_last_query_source(), "postgis")

    def test_empty_postgis_result_does_not_trigger_parquet_fallback(self):
        with patch.dict(os.environ, {"SERPE_DATA_SOURCE": "postgis"}, clear=False), patch.object(
            precomputed.road_repository,
            "query_roads_by_bbox",
            return_value=[],
        ), patch.object(precomputed, "load_precomputed") as load_precomputed:
            roads = precomputed.query_precomputed((-108, 38, -107, 39), 5.0, 40.0, 10)

        self.assertEqual(roads, [])
        load_precomputed.assert_not_called()
        self.assertEqual(precomputed.get_last_query_source(), "postgis")

    def test_postgis_missing_database_without_fallback_raises(self):
        with patch.dict(
            os.environ,
            {"SERPE_DATA_SOURCE": "postgis", "SERPE_ENABLE_PARQUET_FALLBACK": "false"},
            clear=False,
        ), patch.object(
            precomputed.road_repository,
            "query_roads_by_bbox",
            side_effect=road_repository.PostGISQueryError("missing database"),
        ):
            with self.assertRaises(road_repository.PostGISQueryError):
                precomputed.query_precomputed((-108, 38, -107, 39), 5.0, 40.0, 10)


class ApiPostGISTest(unittest.TestCase):
    def setUp(self):
        from api import main

        self.main = main
        self.client = main.app.test_client()

    def tearDown(self):
        self.main.road_data["G"] = None
        self.main.road_data["edges"] = None
        self.main.road_data["bounds"] = None

    def test_discover_roads_uses_postgis_result(self):
        self.main.road_data["bounds"] = (-108.0, 38.0, -107.0, 39.0)
        road = road_repository.road_summary_from_row(ROAD_ROW)

        with patch.object(self.main.road_repository, "query_roads_by_bbox", return_value=[road]):
            response = self.client.post("/api/discover-roads", json={"min_len": 5, "min_speed": 30})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["source"], "postgis")
        self.assertEqual(payload["roads"][0]["road_name"], "CO 92")

    def test_discover_roads_accepts_postgis_bbox_without_loaded_state(self):
        road = road_repository.road_summary_from_row(ROAD_ROW)
        bounds = (-109.1, 36.9, -102.0, 41.1)

        with patch.object(self.main, "is_postgis_enabled", return_value=True), patch.object(
            self.main.road_repository,
            "query_roads_by_bbox",
            return_value=[road],
        ) as query_roads:
            response = self.client.post(
                "/api/discover-roads",
                json={"bbox": list(bounds), "min_len": 0, "min_speed": 0, "max_roads": 10},
            )

        self.assertEqual(response.status_code, 200)
        query_roads.assert_called_once_with(bounds, min_len_mi=0, min_speed_kph=0.0, max_roads=10)
        payload = response.get_json()
        self.assertEqual(payload["source"], "postgis")
        self.assertEqual(payload["roads"][0]["road_name"], "CO 92")

    def test_discover_roads_rejects_invalid_postgis_bbox(self):
        with patch.object(self.main, "is_postgis_enabled", return_value=True):
            response = self.client.post(
                "/api/discover-roads",
                json={"bbox": [-102.0, 36.9, -109.1, 41.1]},
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("bbox", response.get_json()["error"])

    def test_load_roads_returns_postgis_roads_with_filters(self):
        road = road_repository.road_summary_from_row(ROAD_ROW)
        bounds = (-108.0, 38.0, -107.0, 39.0)

        with patch.object(self.main, "is_postgis_enabled", return_value=True), patch.object(
            self.main.road_repository,
            "is_configured",
            return_value=True,
        ), patch.object(
            self.main,
            "geocode_place_bounds",
            return_value=bounds,
        ), patch.object(
            self.main.road_repository,
            "query_roads_by_bbox",
            return_value=[road],
        ) as query_roads:
            response = self.client.post(
                "/api/load-roads",
                json={"place": "Golden, CO, USA", "min_len": 5, "min_speed": 30, "max_roads": 25},
            )

        self.assertEqual(response.status_code, 200)
        query_roads.assert_called_once_with(bounds, min_len_mi=5, min_speed_kph=48.2802, max_roads=25)
        payload = response.get_json()
        self.assertEqual(payload["source"], "postgis")
        self.assertEqual(payload["bounds"], list(bounds))
        self.assertEqual(payload["roads"][0]["road_name"], "CO 92")

    def test_status_reports_postgis_without_secret(self):
        with patch.object(self.main, "get_data_source", return_value="postgis"), patch.object(
            self.main.road_repository,
            "health_check",
            return_value={"configured": True, "available": True},
        ):
            response = self.client.get("/api/status")

        payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["data_source"], "postgis")
        self.assertTrue(payload["postgis"]["available"])
        self.assertNotIn("DATABASE_URL", str(payload))

    def test_cors_origins_default_preserves_local_dev_access(self):
        with patch.dict(os.environ, {}, clear=True):
            origins = self.main.get_cors_origins()

        self.assertIn("http://localhost:3000", origins)
        self.assertIn("*", origins)

    def test_cors_origins_can_be_configured_for_production(self):
        with patch.dict(
            os.environ,
            {"SERPE_CORS_ORIGINS": "https://serpe.onrender.com, https://preview.example.com "},
            clear=False,
        ):
            origins = self.main.get_cors_origins()

        self.assertEqual(origins, ["https://serpe.onrender.com", "https://preview.example.com"])

    def test_road_details_returns_postgis_shape(self):
        details = road_repository.road_details_from_row(ROAD_ROW)
        details["heatmap"] = [{"coordinates": [[38.5, -107.0], [38.6, -107.1]], "curvature": 0.1}]

        with patch.object(self.main, "is_postgis_enabled", return_value=True), patch.object(
            self.main.road_repository,
            "get_road_details",
            return_value=details,
        ):
            response = self.client.post("/api/road-details", json={"road_name": "CO 92"})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["source"], "postgis")
        self.assertIn("metrics", payload)
        self.assertIn("geometry", payload)
        self.assertIn("heatmap", payload)


if __name__ == "__main__":
    unittest.main()
