"""API tests run against a small fixture CSV, not data/processed/ (T-01)."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import src.data_loader
import src.llm
import src.resolver
from src.api.app import app
from src.config import DEFAULT_WEIGHTS

# Default-weight ranking: 北屯 88.5 > 大里 75.5 > 西屯 60.5. Lowest risk is 大里.
# 大里區 is not in the demo CSV, so these tests break if the app ignores the fixture.
FIXTURE_ROWS = [
    ("TST-001", "台中市西屯區", 50, 70, 70, 60, 50, 24.18, 120.64, 231000),
    ("TST-002", "台中市北屯區", 90, 90, 90, 90, 20, 24.18, 120.72, 300000),
    ("TST-003", "台中市大里區", 95, 60, 60, 70, 5, 24.10, 120.68, 210000),
    # a second county (F-06): never part of the default 台中市 results
    ("TST-101", "台北市大安區", 60, 95, 95, 90, 30, 25.03, 121.54, 300000),
    ("TST-102", "台北市信義區", 60, 90, 90, 80, 30, 25.03, 121.57, 220000),
]
COLUMNS = [
    "region_id", "region_name", "air_quality_score", "facility_score", "transport_score",
    "public_service_score", "risk_score", "latitude", "longitude", "population",
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "regions.csv"
    pd.DataFrame(FIXTURE_ROWS, columns=COLUMNS).to_csv(path, index=False)
    monkeypatch.setattr(src.data_loader, "DATA_PATH", path)
    return TestClient(app)


def names(payload):
    return [item["region_name"] for item in payload["items"]]


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_metadata(client):
    response = client.get("/metadata")
    assert response.status_code == 200
    payload = response.json()
    assert payload["city"] == "台中市"
    assert payload["data_status"] == "open_data"
    assert {"data_status", "current_sources", "next_sources", "methods"} <= payload.keys()
    assert all(source["title"] and source["publisher"] for source in payload["current_sources"])


def test_regions_ranked_with_default_weights(client):
    response = client.get("/regions")
    assert response.status_code == 200
    payload = response.json()
    assert names(payload) == ["台中市北屯區", "台中市大里區", "台中市西屯區"]
    assert payload["weights"] == DEFAULT_WEIGHTS
    top = payload["items"][0]
    assert top["livability_score"] == 88.5
    assert top["population"] == 300000
    assert top["summary_text"] and top["recommendations"]


def test_score_uses_custom_weights(client):
    weights = {key: 0.0 for key in DEFAULT_WEIGHTS} | {"air_quality_score": 1.0}
    response = client.post("/score", json=weights)
    assert response.status_code == 200
    payload = response.json()
    assert names(payload) == ["台中市大里區", "台中市北屯區", "台中市西屯區"]
    assert payload["items"][0]["livability_score"] == 95.0
    assert payload["weights"] == weights


def test_score_all_zero_weights_reports_default_weights_used(client):
    zero = {key: 0.0 for key in DEFAULT_WEIGHTS}
    response = client.post("/score", json=zero)
    assert response.status_code == 200
    payload = response.json()
    assert payload["weights"] == pytest.approx(DEFAULT_WEIGHTS)
    default = client.get("/regions").json()
    assert names(payload) == names(default)
    assert [item["livability_score"] for item in payload["items"]] == [
        item["livability_score"] for item in default["items"]
    ]


def test_score_reports_normalized_weights(client):
    doubled = {key: value * 2 for key, value in DEFAULT_WEIGHTS.items()}
    payload = client.post("/score", json=doubled).json()
    assert payload["weights"] == pytest.approx(DEFAULT_WEIGHTS)
    assert sum(payload["weights"].values()) == pytest.approx(1.0)


def test_score_rejects_negative_weight(client):
    response = client.post("/score", json={"air_quality_score": -1})
    assert response.status_code == 422


@pytest.mark.parametrize("identifier", ["TST-003", "台中市大里區"])
def test_region_detail_by_id_or_name(client, identifier):
    response = client.get(f"/regions/{identifier}")
    assert response.status_code == 200
    assert response.json()["region_id"] == "TST-003"


def test_region_detail_not_found(client):
    response = client.get("/regions/NOPE")
    assert response.status_code == 404


def test_resolve_by_district_keyword(client):
    response = client.post("/resolve", json={"query": "台中市大里區中興路"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["region_name"] == "台中市大里區"
    assert payload["matched_by"] == "行政區關鍵字"
    assert payload["region"]["region_id"] == "TST-003"


def test_resolve_by_landmark_alias(client):
    response = client.post("/resolve", json={"query": "逢甲夜市"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["region_name"] == "台中市西屯區"
    assert payload["matched_by"] == "地標別名：逢甲夜市"


@pytest.mark.parametrize(
    "query",
    [
        "未知地址",
        # alias exists (台中公園 -> 台中市中區) but the region is not in the data
        "台中公園",
    ],
)
def test_resolve_not_found(client, query):
    response = client.post("/resolve", json={"query": query})
    assert response.status_code == 404


def test_ask_recommendation(client):
    response = client.post("/ask", json={"question": "最推薦哪一區？"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["recommended_region"] == "台中市北屯區"
    assert "台中市北屯區" in payload["answer"]


def test_ask_risk_names_safest_region(client):
    response = client.post("/ask", json={"question": "哪區最安全？"})
    assert response.status_code == 200
    assert "台中市大里區" in response.json()["answer"]


def test_ask_recommended_region_follows_weights(client):
    weights = {key: 0.0 for key in DEFAULT_WEIGHTS} | {"air_quality_score": 1.0}
    response = client.post("/ask", json={"question": "推薦哪裡？", "weights": weights})
    assert response.status_code == 200
    assert response.json()["recommended_region"] == "台中市大里區"


def test_ask_requires_question(client):
    response = client.post("/ask", json={})
    assert response.status_code == 422


def test_counties(client):
    response = client.get("/counties")
    assert response.status_code == 200
    assert response.json() == [{"county": "台北市", "regions": 2}, {"county": "台中市", "regions": 3}]


def test_regions_default_to_taichung(client):
    payload = client.get("/regions").json()
    assert payload["county"] == "台中市"
    assert {item["county"] for item in payload["items"]} == {"台中市"}


def test_regions_of_another_county(client):
    response = client.get("/regions", params={"county": "台北市"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["county"] == "台北市"
    assert names(payload) == ["台北市大安區", "台北市信義區"]


def test_score_of_another_county(client):
    weights = {key: 0.0 for key in DEFAULT_WEIGHTS} | {"public_service_score": 1.0}
    response = client.post("/score", params={"county": "台北市"}, json=weights)
    assert response.status_code == 200
    assert names(response.json()) == ["台北市大安區", "台北市信義區"]


@pytest.mark.parametrize("path", ["/regions", "/score"])
def test_unknown_county_is_404(client, path):
    if path == "/score":
        response = client.post(path, params={"county": "火星市"}, json={})
    else:
        response = client.get(path, params={"county": "火星市"})
    assert response.status_code == 404


def test_region_detail_in_another_county(client):
    payload = client.get("/regions/TST-101").json()
    assert payload["county"] == "台北市"
    assert payload["region_name"] == "台北市大安區"


@pytest.mark.parametrize(
    ("query", "county", "expected"),
    [
        ("台北市大安區", None, "台北市大安區"),  # the county in the query wins over the default
        ("信義", "台中市", "台北市信義區"),  # not in 台中市: falls back to the only 信義區
        ("逢甲夜市", "台北市", "台中市西屯區"),  # landmark aliases work from any county
        ("大安區", "台北市", "台北市大安區"),
    ],
)
def test_resolve_across_counties(client, query, county, expected):
    response = client.post("/resolve", json={"query": query, "county": county})
    assert response.status_code == 200
    payload = response.json()
    assert payload["region_name"] == expected
    assert payload["region"]["county"] == expected[:3]


def test_resolve_unknown_county_is_404(client):
    assert client.post("/resolve", json={"query": "大安區", "county": "火星市"}).status_code == 404


def test_ask_in_another_county(client):
    response = client.post("/ask", json={"question": "最推薦哪一區？", "county": "台北市"})
    assert response.status_code == 200
    assert response.json()["recommended_region"] == "台北市大安區"


def test_metadata_lists_counties(client):
    payload = client.get("/metadata").json()
    assert payload["default_county"] == "台中市"
    assert payload["counties"] == ["台北市", "台中市"]


def test_demo_flow(client):
    response = client.get("/demo-flow")
    assert response.status_code == 200
    steps = response.json()["steps"]
    assert steps and all(step["title"] and step["instruction"] for step in steps)


def test_resolve_with_geocoding(client, monkeypatch):
    monkeypatch.setattr(
        src.resolver,
        "geocode_region",
        lambda query: {"region_name": "台中市北屯區", "display_name": "某地址, 北屯區, 臺中市", "latitude": 24.18, "longitude": 120.72},
    )
    payload = client.post("/resolve", json={"query": "某某百貨"}).json()
    assert payload["region_name"] == "台中市北屯區"
    assert payload["matched_by"].startswith("地址定位")


# --- F-02: /models and the model field of /ask --------------------------------------------


def test_models_empty_without_llm(client):
    response = client.get("/models")
    assert response.status_code == 200
    assert response.json() == []


def test_models_lists_configured_models(client, llm_env):
    assert client.get("/models").json() == [
        {"name": "Luna", "model": "gpt-luna", "default": True},
        {"name": "haiku", "model": "haiku", "default": False},
    ]


def test_ask_without_llm_is_rule_based(client):
    response = client.post("/ask", json={"question": "哪區空氣最好？"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["model"] is None
    assert payload["fallback"] is False
    assert "空氣品質最好的是 台中市大里區（95）" in payload["answer"]


def test_ask_with_llm_sends_county_data(client, llm_env, monkeypatch):
    sent = []
    monkeypatch.setattr(src.llm, "chat", lambda model, messages: sent.append((model, messages)) or "AI：北屯區")
    response = client.post("/ask", json={"question": "哪區最好？", "county": "台中市", "model": "haiku"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["answer"] == "AI：北屯區"
    assert payload["model"] == "haiku"
    model, messages = sent[0]
    assert model == "haiku"
    data = messages[1]["content"]
    assert "1,台中市北屯區,88.5" in data
    assert "台北市" not in data


def test_ask_rule_based_model_option(client, llm_env, monkeypatch):
    monkeypatch.setattr(src.llm, "chat", lambda *args: pytest.fail("LLM must not be called"))
    response = client.post("/ask", json={"question": "最推薦哪一區？", "model": "none"})
    assert response.status_code == 200
    assert response.json()["model"] is None


def test_ask_unknown_model_is_422(client, llm_env):
    response = client.post("/ask", json={"question": "最推薦哪一區？", "model": "gpt-unknown"})
    assert response.status_code == 422
    assert "Luna" in response.json()["detail"]


def test_ask_llm_failure_falls_back(client, llm_env, monkeypatch):
    def fail(model, messages):
        raise src.llm.LLMError("down")

    monkeypatch.setattr(src.llm, "chat", fail)
    response = client.post("/ask", json={"question": "最推薦哪一區？"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["fallback"] is True
    assert "台中市北屯區" in payload["answer"]
