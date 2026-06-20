from __future__ import annotations

import logging
import math
import os
import re
from collections import OrderedDict
from typing import Any

import requests
from geopy.geocoders import Nominatim

from utils.secrets import secrets

LOGGER = logging.getLogger(__name__)

ORS_GEOCODE_URL = "https://api.openrouteservice.org/geocode/search"
DEFAULT_FALLBACK_RADIUS_KM = 25.0
DEFAULT_MIN_BOUNDS_RADIUS_KM = 25.0
DEFAULT_MAX_BOUNDS_RADIUS_KM = 25.0
DEFAULT_CACHE_MAX = 256
US_STATE_ABBREVIATIONS = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id",
    "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn", "ms",
    "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok",
    "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv",
    "wi", "wy", "dc",
}
US_COUNTRY_TOKENS = {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"}

_geocode_cache: OrderedDict[str, tuple[float, float, float, float]] = OrderedDict()


class GeocodingError(Exception):
    status_code = 502


class GeocodingConfigError(GeocodingError):
    status_code = 500


class GeocodingRateLimitError(GeocodingError):
    status_code = 429


class GeocodingNotFoundError(GeocodingError):
    status_code = 404


class GeocodingUpstreamError(GeocodingError):
    status_code = 502


def clear_geocode_cache() -> None:
    _geocode_cache.clear()


def normalize_place(place: str) -> str:
    return re.sub(r"\s+", " ", place.strip().lower())


def get_geocoder_provider() -> str:
    return os.environ.get("SERPE_GEOCODER_PROVIDER", "openrouteservice").strip().lower()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _cache_get(cache_key: str) -> tuple[float, float, float, float] | None:
    value = _geocode_cache.get(cache_key)
    if value is None:
        return None
    _geocode_cache.move_to_end(cache_key)
    return value


def _cache_put(cache_key: str, bounds: tuple[float, float, float, float]) -> None:
    cache_max = _env_int("SERPE_GEOCODE_CACHE_MAX", DEFAULT_CACHE_MAX)
    if cache_max <= 0:
        return
    _geocode_cache[cache_key] = bounds
    _geocode_cache.move_to_end(cache_key)
    while len(_geocode_cache) > cache_max:
        _geocode_cache.popitem(last=False)


def geocode_place_bounds(place: str) -> tuple[float, float, float, float]:
    cache_key = normalize_place(place)
    if not cache_key:
        raise GeocodingNotFoundError("Place is required")

    cached = _cache_get(cache_key)
    if cached is not None:
        LOGGER.info("Using cached geocode bounds for %s", place)
        return cached

    provider = get_geocoder_provider()
    if provider == "openrouteservice":
        bounds = _geocode_openrouteservice(place)
    elif provider == "nominatim":
        bounds = _geocode_nominatim(place)
    else:
        raise GeocodingConfigError(f"Unsupported geocoder provider: {provider}")

    _cache_put(cache_key, bounds)
    return bounds


def _geocode_openrouteservice(place: str) -> tuple[float, float, float, float]:
    api_key = secrets.get_openrouteservice_key()
    if not api_key:
        raise GeocodingConfigError("OPENROUTESERVICE_API_KEY is required for OpenRouteService geocoding")

    for candidate in _geocode_candidates(place):
        try:
            response = requests.get(
                ORS_GEOCODE_URL,
                headers={
                    "Accept": "application/json",
                    "Authorization": api_key,
                },
                params=_ors_params(candidate),
                timeout=10,
            )
        except requests.RequestException as exc:
            raise GeocodingUpstreamError(f"OpenRouteService geocoding request failed: {exc}") from exc

        if response.status_code == 429:
            raise GeocodingRateLimitError("OpenRouteService geocoding rate limit reached; please try again later")
        if response.status_code >= 400:
            raise GeocodingUpstreamError(f"OpenRouteService geocoding failed with status {response.status_code}")

        try:
            data = response.json()
        except ValueError as exc:
            raise GeocodingUpstreamError("OpenRouteService geocoding returned invalid JSON") from exc

        features = data.get("features") or []
        if features:
            LOGGER.info("OpenRouteService geocoded %s using query %s", place, candidate)
            return _bounds_from_feature(features[0], place)

    raise GeocodingNotFoundError(f"Could not geocode '{place}'")


def _geocode_candidates(place: str) -> list[str]:
    stripped = place.strip()
    normalized = normalize_place(stripped)
    if not normalized:
        return []

    candidates: list[str] = []
    if _is_los_angeles_shorthand(normalized):
        candidates.append("Los Angeles, CA, USA")

    if _is_us_state_query(normalized) and not _has_us_country_token(normalized):
        candidates.append(f"{stripped}, USA")

    candidates.append(stripped)
    return list(dict.fromkeys(candidates))


def _ors_params(place: str) -> dict[str, Any]:
    normalized = normalize_place(place)
    params: dict[str, Any] = {"text": place, "size": 1}
    if _is_us_query(normalized):
        params["boundary.country"] = "USA"
    return params


def _is_us_query(normalized: str) -> bool:
    return _has_us_country_token(normalized) or _is_us_state_query(normalized)


def _has_us_country_token(normalized: str) -> bool:
    tokens = set(_place_tokens(normalized))
    return any(token in tokens or token in normalized for token in US_COUNTRY_TOKENS)


def _is_us_state_query(normalized: str) -> bool:
    tokens = set(_place_tokens(normalized))
    return any(token in US_STATE_ABBREVIATIONS for token in tokens)


def _is_los_angeles_shorthand(normalized: str) -> bool:
    tokens = _place_tokens(normalized)
    if not tokens or tokens[0] != "la":
        return False
    return "ca" in tokens or "california" in tokens


def _place_tokens(normalized: str) -> list[str]:
    return [
        token.strip(". ")
        for token in re.split(r"[,;/]|\s+", normalized)
        if token.strip(". ")
    ]


def _bounds_from_feature(feature: dict[str, Any], place: str) -> tuple[float, float, float, float]:
    coords = ((feature.get("geometry") or {}).get("coordinates") or [])
    center = (float(coords[0]), float(coords[1])) if len(coords) >= 2 else None
    bbox = feature.get("bbox")
    if bbox and len(bbox) == 4:
        bounds = _expand_bounds_to_min_radius(
            _parse_bbox(bbox),
            _env_float("SERPE_GEOCODE_MIN_BOUNDS_RADIUS_KM", DEFAULT_MIN_BOUNDS_RADIUS_KM),
        )
        return _cap_bounds_to_max_radius(
            bounds,
            _env_float("SERPE_GEOCODE_MAX_BOUNDS_RADIUS_KM", DEFAULT_MAX_BOUNDS_RADIUS_KM),
            center=center,
        )

    if center is not None:
        radius_km = _env_float("SERPE_GEOCODE_FALLBACK_RADIUS_KM", DEFAULT_FALLBACK_RADIUS_KM)
        return _bounds_around_point(center[0], center[1], radius_km)

    raise GeocodingNotFoundError(f"Could not geocode '{place}'")


def _geocode_nominatim(place: str) -> tuple[float, float, float, float]:
    geolocator = Nominatim(user_agent="serpe-road-discovery-local")
    location = geolocator.geocode(place, exactly_one=True, timeout=10)
    if location is None:
        raise GeocodingNotFoundError(f"Could not geocode '{place}'")
    south, north, west, east = [float(value) for value in location.raw["boundingbox"]]
    return west, south, east, north


def _parse_bbox(value: list[Any]) -> tuple[float, float, float, float]:
    min_lon, min_lat, max_lon, max_lat = [float(part) for part in value]
    if min_lon >= max_lon or min_lat >= max_lat:
        raise GeocodingUpstreamError("Geocoder returned an invalid bbox")
    return min_lon, min_lat, max_lon, max_lat


def _expand_bounds_to_min_radius(
    bounds: tuple[float, float, float, float],
    min_radius_km: float,
) -> tuple[float, float, float, float]:
    if min_radius_km <= 0:
        return bounds

    min_lon, min_lat, max_lon, max_lat = bounds
    center_lon = (min_lon + max_lon) / 2
    center_lat = (min_lat + max_lat) / 2
    radius_bounds = _bounds_around_point(center_lon, center_lat, min_radius_km)
    return (
        min(min_lon, radius_bounds[0]),
        min(min_lat, radius_bounds[1]),
        max(max_lon, radius_bounds[2]),
        max(max_lat, radius_bounds[3]),
    )


def _cap_bounds_to_max_radius(
    bounds: tuple[float, float, float, float],
    max_radius_km: float,
    center: tuple[float, float] | None = None,
) -> tuple[float, float, float, float]:
    if max_radius_km <= 0:
        return bounds

    min_lon, min_lat, max_lon, max_lat = bounds
    center_lon, center_lat = center or ((min_lon + max_lon) / 2, (min_lat + max_lat) / 2)
    radius_bounds = _bounds_around_point(center_lon, center_lat, max_radius_km)
    return (
        max(min_lon, radius_bounds[0]),
        max(min_lat, radius_bounds[1]),
        min(max_lon, radius_bounds[2]),
        min(max_lat, radius_bounds[3]),
    )


def _bounds_around_point(lon: float, lat: float, radius_km: float) -> tuple[float, float, float, float]:
    radius_km = max(radius_km, 0.1)
    lat_delta = radius_km / 111.32
    cos_lat = max(math.cos(math.radians(lat)), 0.01)
    lon_delta = radius_km / (111.32 * cos_lat)
    return lon - lon_delta, lat - lat_delta, lon + lon_delta, lat + lat_delta
