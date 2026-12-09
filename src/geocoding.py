from __future__ import annotations

import json
from functools import lru_cache
from threading import Lock
from time import monotonic, sleep

import httpx

from src.config import GEOCODING_PROVIDER, GEOCODING_USER_AGENT, GEOJSON_PATH


class GeocodingError(RuntimeError):
    """Raised when geocoding fails."""


_RATE_LIMIT_SECONDS = 1.05
_last_request_at = 0.0
_rate_limit_lock = Lock()


def get_geocoding_provider() -> str:
    return GEOCODING_PROVIDER


def _respect_nominatim_rate_limit() -> None:
    global _last_request_at
    with _rate_limit_lock:
        elapsed = monotonic() - _last_request_at
        if elapsed < _RATE_LIMIT_SECONDS:
            sleep(_RATE_LIMIT_SECONDS - elapsed)
        _last_request_at = monotonic()


def geocode_address(query: str) -> dict[str, float | str]:
    provider = get_geocoding_provider()
    if provider == "local":
        raise GeocodingError("目前使用 local provider，僅支援本地地址/地標映射，未啟用真實 geocoding API。")
    if provider == "nominatim":
        return geocode_with_nominatim(query)
    raise GeocodingError(f"不支援的 geocoding provider: {provider}")


def geocode_with_nominatim(query: str) -> dict[str, float | str]:
    top = _search_nominatim(query)
    if top is None:
        raise GeocodingError("查無 geocoding 結果。")
    return {
        "query": query,
        "latitude": float(top["lat"]),
        "longitude": float(top["lon"]),
        "display_name": top.get("display_name", query),
    }


@lru_cache(maxsize=256)
def _search_nominatim(query: str) -> dict | None:
    """Top Nominatim hit, or None. Empty results are cached too, so Streamlit reruns do not re-query them."""
    _respect_nominatim_rate_limit()
    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "tw", "accept-language": "zh-TW"}
    headers = {"User-Agent": GEOCODING_USER_AGENT}
    with httpx.Client(timeout=15.0) as client:
        response = client.get(url, params=params, headers=headers)
        response.raise_for_status()
        payload = response.json()
    return payload[0] if payload else None


@lru_cache(maxsize=1)
def _district_features() -> list[dict]:
    """District polygons with properties.region_name in the app's spelling (台中市北區).

    Prefers the unsimplified boundaries in data/raw/ (more accurate near borders); falls back to
    the simplified data/processed/districts.geojson.
    """
    from src.data_pipeline.common import RAW_DIR, RAW_GEOJSON, display_county, read_raw_geojson

    if (RAW_DIR / RAW_GEOJSON).exists():
        features = read_raw_geojson()["features"]
        for feature in features:
            props = feature["properties"]
            props["region_name"] = display_county(props["county"]) + props["district"]
        return features
    if GEOJSON_PATH.exists():
        return json.loads(GEOJSON_PATH.read_text(encoding="utf-8"))["features"]
    return []


@lru_cache(maxsize=256)
def district_at(latitude: float, longitude: float) -> str | None:
    """Region name of the district containing the point, or None (sea, outside Taiwan, no boundary data)."""
    from src.data_pipeline.common import assign_points

    features = _district_features()
    if not features:
        return None
    return assign_points([longitude], [latitude], features, key="region_name")[0]


def geocode_region(query: str) -> dict[str, float | str] | None:
    """region_name, display_name, latitude and longitude of an address via the geocoding provider.

    Returns None when the provider is local, finds nothing, fails (network, HTTP error) or the
    point lies outside every district, so callers can treat it as "not found".
    """
    if get_geocoding_provider() == "local":
        return None
    try:
        result = geocode_address(query)
    except (GeocodingError, httpx.HTTPError, ValueError, KeyError):
        return None
    latitude, longitude = float(result["latitude"]), float(result["longitude"])
    region_name = district_at(latitude, longitude)
    if not region_name:
        return None
    return {
        "region_name": region_name,
        "display_name": str(result["display_name"]),
        "latitude": latitude,
        "longitude": longitude,
    }
