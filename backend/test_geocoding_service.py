import os
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(__file__))

from core import geocoding_service


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload or {}

    def json(self):
        return self.payload


class GeocodingServiceTest(unittest.TestCase):
    def setUp(self):
        self.env_patch = patch.dict(
            os.environ,
            {
                "SERPE_GEOCODER_PROVIDER": "openrouteservice",
                "SERPE_GEOCODE_MIN_BOUNDS_RADIUS_KM": "0",
                "SERPE_GEOCODE_MAX_BOUNDS_RADIUS_KM": "0",
            },
            clear=False,
        )
        self.env_patch.start()
        geocoding_service.clear_geocode_cache()

    def tearDown(self):
        geocoding_service.clear_geocode_cache()
        self.env_patch.stop()

    def test_openrouteservice_bbox_returns_exact_bounds(self):
        payload = {
            "features": [
                {
                    "bbox": [-108.0, 38.0, -107.0, 39.0],
                    "geometry": {"coordinates": [-107.5, 38.5]},
                }
            ]
        }

        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value="key"), patch.object(
            geocoding_service.requests,
            "get",
            return_value=FakeResponse(payload=payload),
        ):
            bounds = geocoding_service.geocode_place_bounds("Golden, CO")

        self.assertEqual(bounds, (-108.0, 38.0, -107.0, 39.0))

    def test_openrouteservice_bbox_expands_to_min_radius(self):
        payload = {
            "features": [
                {
                    "bbox": [-107.51, 39.74, -107.49, 39.76],
                    "geometry": {"coordinates": [-107.5, 39.75]},
                }
            ]
        }

        with patch.dict(os.environ, {"SERPE_GEOCODE_MIN_BOUNDS_RADIUS_KM": "25"}, clear=False), patch.object(
            geocoding_service.secrets,
            "get_openrouteservice_key",
            return_value="key",
        ), patch.object(
            geocoding_service.requests,
            "get",
            return_value=FakeResponse(payload=payload),
        ):
            min_lon, min_lat, max_lon, max_lat = geocoding_service.geocode_place_bounds("Glenwood Springs, CO")

        self.assertLess(min_lon, -107.51)
        self.assertLess(min_lat, 39.74)
        self.assertGreater(max_lon, -107.49)
        self.assertGreater(max_lat, 39.76)

    def test_openrouteservice_bbox_caps_to_max_radius(self):
        payload = {
            "features": [
                {
                    "bbox": [-84.0, 33.0, -75.0, 37.0],
                    "geometry": {"coordinates": [-80.0, 35.0]},
                }
            ]
        }

        with patch.dict(os.environ, {"SERPE_GEOCODE_MAX_BOUNDS_RADIUS_KM": "25"}, clear=False), patch.object(
            geocoding_service.secrets,
            "get_openrouteservice_key",
            return_value="key",
        ), patch.object(
            geocoding_service.requests,
            "get",
            return_value=FakeResponse(payload=payload),
        ):
            min_lon, min_lat, max_lon, max_lat = geocoding_service.geocode_place_bounds("Example, NC")

        self.assertGreater(min_lon, -84.0)
        self.assertGreater(min_lat, 33.0)
        self.assertLess(max_lon, -75.0)
        self.assertLess(max_lat, 37.0)
        self.assertLess(max_lat - min_lat, 0.6)

    def test_openrouteservice_point_result_uses_fallback_radius(self):
        payload = {"features": [{"geometry": {"coordinates": [-107.5, 38.5]}}]}

        with patch.dict(os.environ, {"SERPE_GEOCODE_FALLBACK_RADIUS_KM": "10"}, clear=False), patch.object(
            geocoding_service.secrets,
            "get_openrouteservice_key",
            return_value="key",
        ), patch.object(
            geocoding_service.requests,
            "get",
            return_value=FakeResponse(payload=payload),
        ):
            min_lon, min_lat, max_lon, max_lat = geocoding_service.geocode_place_bounds("Golden, CO")

        self.assertLess(min_lon, -107.5)
        self.assertLess(min_lat, 38.5)
        self.assertGreater(max_lon, -107.5)
        self.assertGreater(max_lat, 38.5)

    def test_openrouteservice_cache_reuses_normalized_place(self):
        payload = {
            "features": [
                {
                    "bbox": [-108.0, 38.0, -107.0, 39.0],
                    "geometry": {"coordinates": [-107.5, 38.5]},
                }
            ]
        }
        get_request = Mock(return_value=FakeResponse(payload=payload))

        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value="key"), patch.object(
            geocoding_service.requests,
            "get",
            get_request,
        ):
            first = geocoding_service.geocode_place_bounds(" Golden,   CO ")
            second = geocoding_service.geocode_place_bounds("golden, co")

        self.assertEqual(first, second)
        self.assertEqual(get_request.call_count, 1)

    def test_los_angeles_shorthand_expands_before_geocoding(self):
        payload = {
            "features": [
                {
                    "bbox": [-118.668188, 33.703651, -118.15537, 34.337311],
                    "geometry": {"coordinates": [-118.25703, 34.05513]},
                }
            ]
        }
        get_request = Mock(return_value=FakeResponse(payload=payload))

        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value="key"), patch.object(
            geocoding_service.requests,
            "get",
            get_request,
        ):
            bounds = geocoding_service.geocode_place_bounds("la, ca, usa")

        self.assertEqual(bounds, (-118.668188, 33.703651, -118.15537, 34.337311))
        params = get_request.call_args.kwargs["params"]
        self.assertEqual(params["text"], "Los Angeles, CA, USA")
        self.assertEqual(params["boundary.country"], "USA")

    def test_us_city_state_query_adds_country_candidate_and_boundary(self):
        payload = {
            "features": [
                {
                    "bbox": [-118.668188, 33.703651, -118.15537, 34.337311],
                    "geometry": {"coordinates": [-118.25703, 34.05513]},
                }
            ]
        }
        get_request = Mock(return_value=FakeResponse(payload=payload))

        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value="key"), patch.object(
            geocoding_service.requests,
            "get",
            get_request,
        ):
            geocoding_service.geocode_place_bounds("los angeles, CA")

        params = get_request.call_args.kwargs["params"]
        self.assertEqual(params["text"], "los angeles, CA, USA")
        self.assertEqual(params["boundary.country"], "USA")

    def test_openrouteservice_tries_next_candidate_when_first_has_no_results(self):
        empty_payload = {"features": []}
        match_payload = {
            "features": [
                {
                    "bbox": [-118.668188, 33.703651, -118.15537, 34.337311],
                    "geometry": {"coordinates": [-118.25703, 34.05513]},
                }
            ]
        }
        get_request = Mock(side_effect=[FakeResponse(payload=empty_payload), FakeResponse(payload=match_payload)])

        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value="key"), patch.object(
            geocoding_service.requests,
            "get",
            get_request,
        ):
            bounds = geocoding_service.geocode_place_bounds("Los Angeles, CA")

        self.assertEqual(bounds, (-118.668188, 33.703651, -118.15537, 34.337311))
        call_texts = [call.kwargs["params"]["text"] for call in get_request.call_args_list]
        self.assertEqual(call_texts, ["Los Angeles, CA, USA", "Los Angeles, CA"])

    def test_openrouteservice_rate_limit_raises_typed_error(self):
        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value="key"), patch.object(
            geocoding_service.requests,
            "get",
            return_value=FakeResponse(status_code=429),
        ):
            with self.assertRaises(geocoding_service.GeocodingRateLimitError):
                geocoding_service.geocode_place_bounds("Golden, CO")

    def test_openrouteservice_missing_key_raises_config_error(self):
        with patch.object(geocoding_service.secrets, "get_openrouteservice_key", return_value=None), patch.object(
            geocoding_service.requests,
            "get",
        ) as get_request:
            with self.assertRaises(geocoding_service.GeocodingConfigError):
                geocoding_service.geocode_place_bounds("Golden, CO")

        get_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
