"""Geocoding tests; Nominatim is replaced by httpx.MockTransport, no network calls (T-01)."""

import httpx
import pytest

from src import geocoding
from src.geocoding import GeocodingError, geocode_address, geocode_with_nominatim


@pytest.fixture
def nominatim(monkeypatch):
    """Route Nominatim requests to a handler set by the test; returns the captured requests."""
    requests = []
    state = {"payload": []}

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=state["payload"])

    real_client = httpx.Client
    monkeypatch.setattr(
        geocoding.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    monkeypatch.setattr(geocoding, "_respect_nominatim_rate_limit", lambda: None)
    monkeypatch.setattr(geocoding, "GEOCODING_PROVIDER", "nominatim")
    geocode_with_nominatim.cache_clear()
    yield state, requests
    geocode_with_nominatim.cache_clear()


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
