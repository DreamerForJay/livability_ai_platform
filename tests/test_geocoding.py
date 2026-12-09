"""Geocoding tests; Nominatim is replaced by httpx.MockTransport, no network calls (T-01)."""

import httpx
import pytest

from src import geocoding
from src.geocoding import GeocodingError, district_at, geocode_address, geocode_region


@pytest.fixture
def nominatim(monkeypatch):
    """Route Nominatim requests to a handler set by the test; returns the captured requests."""
    requests = []
    state = {"payload": [], "status": 200}

    def handler(request):
        requests.append(request)
        return httpx.Response(state["status"], json=state["payload"])

    real_client = httpx.Client
    monkeypatch.setattr(
        geocoding.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    monkeypatch.setattr(geocoding, "_respect_nominatim_rate_limit", lambda: None)
    monkeypatch.setattr(geocoding, "GEOCODING_PROVIDER", "nominatim")
    geocoding._search_nominatim.cache_clear()
    yield state, requests
    geocoding._search_nominatim.cache_clear()


def test_local_provider_raises(monkeypatch):
    monkeypatch.setattr(geocoding, "GEOCODING_PROVIDER", "local")
    with pytest.raises(GeocodingError):
        geocode_address("台中市西屯區")


def test_unknown_provider_raises(monkeypatch):
    monkeypatch.setattr(geocoding, "GEOCODING_PROVIDER", "other")
    with pytest.raises(GeocodingError, match="other"):
        geocode_address("台中市西屯區")


def test_nominatim_returns_coordinates(nominatim):
    state, requests = nominatim
    state["payload"] = [{"lat": "24.1650", "lon": "120.6430", "display_name": "中友百貨, 北區, 臺中市"}]
    result = geocode_address("中友百貨")
    assert result == {
        "query": "中友百貨",
        "latitude": 24.165,
        "longitude": 120.643,
        "display_name": "中友百貨, 北區, 臺中市",
    }
    assert len(requests) == 1
    assert requests[0].url.params["q"] == "中友百貨"
    assert requests[0].url.params["countrycodes"] == "tw"
    assert requests[0].headers["User-Agent"] == geocoding.GEOCODING_USER_AGENT


def test_nominatim_caches_results(nominatim):
    state, requests = nominatim
    state["payload"] = [{"lat": "24.1", "lon": "120.6"}]
    first = geocode_address("草悟道")
    second = geocode_address("草悟道")
    assert first == second
    assert first["display_name"] == "草悟道"
    assert len(requests) == 1


def test_nominatim_empty_result_raises(nominatim):
    with pytest.raises(GeocodingError):
        geocode_address("不存在的地方")


def test_nominatim_caches_empty_results(nominatim):
    """Streamlit reruns the script on every interaction; a miss must not be re-queried each time."""
    state, requests = nominatim
    for _ in range(2):
        with pytest.raises(GeocodingError):
            geocode_address("不存在的地方")
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("latitude", "longitude", "expected"),
    [
        (24.1527, 120.6855, "台中市北區"),  # 中友百貨
        (24.1625, 120.6402, "台中市西屯區"),  # 台中市政府，台灣大道三段99號
        (25.0339, 121.5645, "台北市信義區"),  # 台北101
        (23.5, 119.0, None),  # Taiwan Strait
    ],
)
def test_district_at(latitude, longitude, expected):
    assert district_at(latitude, longitude) == expected


def test_geocode_region_maps_point_to_district(nominatim):
    state, _ = nominatim
    state["payload"] = [{"lat": "24.1527", "lon": "120.6855", "display_name": "中友百貨, 北區, 臺中市"}]
    assert geocode_region("中友百貨") == {
        "region_name": "台中市北區",
        "display_name": "中友百貨, 北區, 臺中市",
        "latitude": 24.1527,
        "longitude": 120.6855,
    }


def test_geocode_region_is_off_for_local_provider(monkeypatch):
    def fail(query):
        raise AssertionError("local provider must not geocode")

    monkeypatch.setattr(geocoding, "geocode_address", fail)
    assert geocode_region("中友百貨") is None


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (200, []),  # no result
        (500, {}),  # server error
        (200, [{"lat": "23.5", "lon": "119.0"}]),  # outside every district
    ],
)
def test_geocode_region_returns_none_on_failure(nominatim, status, payload):
    state, _ = nominatim
    state["status"], state["payload"] = status, payload
    assert geocode_region("某個地址") is None
