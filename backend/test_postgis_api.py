import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))

from core import precomputed, road_interest, road_repository
from core import score_config
from core.section_config import SECTION_FIELDS
from core.geocoding_service import GeocodingRateLimitError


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
    def test_section_fields_are_optional_and_preserved_only_when_complete(self):
        fields=dict(section_id='path-08059',path_id='path',parent_stretch_id='stretch',
                    section_index=1,section_count=2,prev_section_id=None,next_section_id='path-08013',
                    title='CO 92',subtitle='CO-92 · Jefferson Co., CO',counties=['08059'],states=['CO'])
        row=SimpleNamespace(**{**ROAD_ROW.__dict__,**fields})
        details=road_repository.road_details_from_row(row)
        self.assertEqual(details['subtitle'],fields['subtitle'])
        self.assertEqual(details['next_section_id'],'path-08013')
        row.section_count=None
        summary=road_repository.road_summary_from_row(row)
        self.assertFalse(set(SECTION_FIELDS)&set(summary))

    def test_partial_score_row_does_not_serve_scored_colors_or_hairpins(self):
        row = SimpleNamespace(**{**ROAD_ROW.__dict__, 'peak_density': 1200,
                                  'heatmap_segments': [{'bucket':5,'color':'#3A0E60'}],
                                  'metrics': {'turn_score_version':'turn-radius-v1'}})
        summary = road_repository.road_summary_from_row(row)
        details = road_repository.road_details_from_row(row)
        self.assertNotIn('peak_density', summary)
        self.assertNotIn('hairpin_count', summary)
        self.assertEqual(details['heatmap'], [])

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
        self.executions = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, *args, **kwargs):
        statement = args[0] if args else None
        params = args[1] if len(args) > 1 else {}
        self.executions.append((statement, params))
        if statement is road_repository.DISCOVERY_SQL:
            min_length_mi = params.get("min_length_mi", 0)
            min_speed_kph = params.get("min_speed_kph", 0)
            min_curvature = params.get("min_interesting_curvature_peak", road_interest.min_interesting_curvature_peak())
            min_complexity = params.get("min_interesting_complexity", road_interest.min_interesting_complexity())
            max_roads = params.get("max_roads")
            candidate_limit = params.get("candidate_limit")
            filtered = [
                row
                for row in self.rows
                if (row.length_mi or 0) >= min_length_mi
                and (row.avg_speed_kph or 0) >= min_speed_kph
                and road_interest.is_interesting_road(
                    curvature_peak=row.curvature_peak,
                    fd_peak=row.fd_peak,
                    fd_overall=row.fd_overall,
                    min_curvature_peak=min_curvature,
                    min_complexity=min_complexity,
                )
            ]
            rows = sorted(
                filtered,
                key=lambda row: (
                    row.curvature_peak or 0,
                    row.curvature_avg or 0,
                    row.score or 0,
                    row.fd_peak or 0,
                    row.fd_overall or 0,
                ),
                reverse=True,
            )
            if candidate_limit is not None:
                rows = rows[:candidate_limit]
            if max_roads is not None:
                rows = rows[:max_roads]
            return FakeResult(rows)
        if statement is road_repository.DETAIL_SQL:
            road_id = params.get("road_id")
            road_name = params.get("road_name")
            if road_id:
                rows = [row for row in self.rows if row.id == road_id]
            else:
                rows = [row for row in self.rows if road_name and row.road_name == road_name]
            rows = sorted(
                rows,
                key=lambda row: (
                    row.curvature_peak or 0,
                    row.curvature_avg or 0,
                    row.score or 0,
                    row.fd_peak or 0,
                ),
                reverse=True,
            )
            return FakeResult(rows[:1])
        return FakeResult(self.rows)


class FakeEngine:
    def __init__(self, rows):
        self.rows = rows

    def connect(self):
        return FakeConnection(self.rows)


class RoadRepositoryQueryTest(unittest.TestCase):
    def test_complete_score_capability_selects_scored_sql(self):
        conn = FakeConnection([ROAD_ROW])
        original = conn.execute
        def execute(statement, *args):
            if statement is road_repository.SCORE_CAPABILITIES_SQL:
                return FakeResult([SimpleNamespace(table_name=table,column_name=field)
                                   for table in ('roads','road_search') for field in score_config.SCORE_COLUMNS])
            return original(statement,*args)
        conn.execute = execute
        engine = SimpleNamespace(connect=lambda:conn)
        with patch.object(road_repository,'get_engine',return_value=engine):
            road_repository.query_roads_by_bbox((-108,38,-107,39),0,0,1)
        statements = [statement for statement,_ in conn.executions]
        self.assertIn(road_repository.SCORED_DISCOVERY_SQL,statements)
        self.assertNotIn(road_repository.DISCOVERY_SQL,statements)
        self.assertIn('road_search.peak_density',str(road_repository.SCORED_DISCOVERY_SQL))
        self.assertEqual(conn.executions[-1][1]['min_step'],2)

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

    def test_query_roads_by_bbox_orders_by_curvature_before_complexity(self):
        curvy_road = SimpleNamespace(
            **{
                **ROAD_ROW.__dict__,
                "id": "11111111-1111-1111-1111-111111111111",
                "road_name": "Curvy Pass",
                "fd_peak": 1.1,
                "fd_overall": 1.05,
                "curvature_avg": 0.01,
                "curvature_peak": 0.04,
                "score": 1.1,
            }
        )
        complex_city_road = SimpleNamespace(
            **{
                **ROAD_ROW.__dict__,
                "id": "22222222-2222-2222-2222-222222222222",
                "road_name": "Grid Street",
                "fd_peak": 1.8,
                "fd_overall": 1.6,
                "curvature_avg": 0.001,
                "curvature_peak": 0.002,
                "score": 1.8,
            }
        )

        with patch.object(road_repository, "get_engine", return_value=FakeEngine([complex_city_road, curvy_road])):
            roads = road_repository.query_roads_by_bbox((-108, 38, -107, 39), 5.0, 40.0, 10)

        self.assertEqual(roads[0]["road_name"], "Curvy Pass")

    def test_query_roads_by_bbox_filters_straight_simple_roads(self):
        boring_road = SimpleNamespace(
            **{
                **ROAD_ROW.__dict__,
                "id": "33333333-3333-3333-3333-333333333333",
                "road_name": "Straight Local Road",
                "fd_peak": 1.03,
                "fd_overall": 1.01,
                "curvature_avg": 0.0002,
                "curvature_peak": 0.001,
                "score": 1.03,
            }
        )

        with patch.object(road_repository, "get_engine", return_value=FakeEngine([boring_road, ROAD_ROW])):
            roads = road_repository.query_roads_by_bbox((-108, 38, -107, 39), 5.0, 40.0, 10)

        self.assertEqual([road["road_name"] for road in roads], ["CO 92"])

    def test_query_roads_by_bbox_sets_candidate_limit(self):
        connection = FakeConnection([ROAD_ROW])
        with patch.object(road_repository, "get_engine", return_value=SimpleNamespace(connect=lambda: connection)):
            road_repository.query_roads_by_bbox((-108, 38, -107, 39), 5.0, 40.0, 50)

        discovery_calls = [call for call in connection.executions if call[0] is road_repository.DISCOVERY_SQL]
        _, first_params = discovery_calls[0]
        _, retry_params = discovery_calls[1]
        self.assertEqual(first_params["candidate_limit"], 1500)
        self.assertEqual(retry_params["candidate_limit"], 10000)

    def test_candidate_limit_defaults_are_tuned_for_city_search(self):
        self.assertEqual(road_repository.discovery_candidate_limit(50), 1500)
        self.assertEqual(road_repository.discovery_candidate_limit(1000), 3000)
        self.assertEqual(road_repository.discovery_retry_candidate_limit(1000), 10000)

    def test_candidate_limit_can_be_configured(self):
        env = {
            "SERPE_DISCOVERY_CANDIDATE_MULTIPLIER": "5",
            "SERPE_DISCOVERY_CANDIDATE_FLOOR": "2000",
            "SERPE_DISCOVERY_CANDIDATE_CAP": "6000",
            "SERPE_DISCOVERY_RETRY_CANDIDATE_CAP": "12000",
        }
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(road_repository.discovery_candidate_limit(1000), 5000)
            self.assertEqual(road_repository.discovery_retry_candidate_limit(1000), 12000)

    def test_discovery_sql_uses_narrow_search_table(self):
        sql = str(road_repository.DISCOVERY_SQL)

        self.assertIn("from road_search", sql)
        self.assertIn("join roads on roads.id = candidates.id", sql)
        self.assertNotIn("from roads, area", sql)

    def test_statement_timeout_can_be_configured(self):
        with patch.dict(os.environ, {"SERPE_POSTGIS_STATEMENT_TIMEOUT_MS": "45000"}, clear=False):
            self.assertEqual(road_repository.statement_timeout_ms(), 45000)

    def test_detail_lookup_by_id_or_name(self):
        with patch.object(road_repository, "get_engine", return_value=FakeEngine([ROAD_ROW])):
            by_id = road_repository.get_road_details(road_id=ROAD_ROW.id)
            by_name = road_repository.get_road_details(road_name="CO 92")

        self.assertEqual(by_id["road_name"], "CO 92")
        self.assertEqual(by_name["road_name"], "CO 92")

    def test_detail_lookup_id_takes_precedence_over_duplicate_name(self):
        colorado_lookout = SimpleNamespace(
            **{
                **ROAD_ROW.__dict__,
                "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "road_name": "Lookout Mountain Road",
                "region": "colorado",
                "curvature_avg": 0.004,
                "curvature_peak": 0.012,
                "score": 1.2,
                "geometry": {"type": "LineString", "coordinates": [[-105.253, 39.716], [-105.227, 39.749]]},
                "center_geojson": {"type": "Point", "coordinates": [-105.241, 39.736]},
            }
        )
        higher_ranked_duplicate = SimpleNamespace(
            **{
                **ROAD_ROW.__dict__,
                "id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "road_name": "Lookout Mountain Road",
                "region": "oregon",
                "curvature_avg": 0.02,
                "curvature_peak": 0.05,
                "score": 2.0,
                "geometry": {"type": "LineString", "coordinates": [[-121.792, 43.826], [-121.702, 43.836]]},
                "center_geojson": {"type": "Point", "coordinates": [-121.746, 43.829]},
            }
        )

        with patch.object(
            road_repository,
            "get_engine",
            return_value=FakeEngine([higher_ranked_duplicate, colorado_lookout]),
        ):
            by_id = road_repository.get_road_details(
                road_id=colorado_lookout.id,
                road_name="Lookout Mountain Road",
            )
            by_name = road_repository.get_road_details(road_name="Lookout Mountain Road")

        self.assertEqual(by_id["id"], colorado_lookout.id)
        self.assertEqual(by_id["geometry"]["center"], [39.736, -105.241])
        self.assertEqual(by_name["id"], higher_ranked_duplicate.id)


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


# These API tests mock every repository call, so they need PostGIS mode to look configured but must never
# reach a database. Pin the config they depend on instead of inheriting the shell's (test-hygiene 01): with
# DATABASE_URL unset, api/main.py's runtime-config guard correctly answers 500 before the route runs.
# The .invalid host (RFC 2606) can't resolve, so an unmocked query fails fast instead of touching a real DB.
API_TEST_ENV = {
    "SERPE_DATA_SOURCE": "postgis",
    "SERPE_ENABLE_PARQUET_FALLBACK": "false",
    "DATABASE_URL": "postgresql://serpe-api-test.invalid/serpe",
}


class ApiPostGISTest(unittest.TestCase):
    def setUp(self):
        from api import main

        env = patch.dict(os.environ, API_TEST_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.main = main
        self.client = main.app.test_client()

    def test_postgis_mode_without_database_url_fails_clearly(self):
        # The production guard the other tests configure around: no DATABASE_URL in PostGIS mode is a 500
        # that names the missing setting, on every route except /api/status and the browse blueprint.
        with patch.dict(os.environ):
            del os.environ["DATABASE_URL"]
            response = self.client.post("/api/discover-roads", json={})
            with patch.object(self.main.road_repository, "health_check", return_value={"configured": False}):
                status = self.client.get("/api/status")

        self.assertEqual(response.status_code, 500)
        self.assertIn("DATABASE_URL is required", response.get_json()["error"])
        self.assertEqual(status.status_code, 200)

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

    def test_load_roads_returns_geocoder_rate_limit_status(self):
        with patch.object(self.main, "is_postgis_enabled", return_value=True), patch.object(
            self.main,
            "geocode_place_bounds",
            side_effect=GeocodingRateLimitError("OpenRouteService geocoding rate limit reached; please try again later"),
        ):
            response = self.client.post("/api/load-roads", json={"place": "Golden, CO, USA"})

        self.assertEqual(response.status_code, 429)
        self.assertIn("rate limit", response.get_json()["error"])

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
