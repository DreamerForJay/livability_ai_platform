import pandas as pd
import pytest

from src import geocoding, llm


@pytest.fixture(autouse=True)
def local_geocoding(monkeypatch):
    """Never call a real geocoding service in tests, even if GEOCODING_PROVIDER is set in the shell."""
    monkeypatch.setattr(geocoding, "GEOCODING_PROVIDER", "local")


LLM_ENV = ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODELS", "CF_ACCESS_CLIENT_ID", "CF_ACCESS_CLIENT_SECRET")


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """Never call a real LLM in tests: start without LLM settings and with an empty answer cache (F-02)."""
    for name in LLM_ENV:
        monkeypatch.delenv(name, raising=False)
    llm._cached_answer.cache_clear()
    yield
    llm._cached_answer.cache_clear()


@pytest.fixture
def llm_env(monkeypatch):
    """LLM settings pointing at a fake server; tests replace llm.chat or pass a MockTransport."""
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.test/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODELS", "Luna:gpt-luna, haiku")


@pytest.fixture
def sample_regions():
    return pd.DataFrame(
        [
            {
                "region_id": "A",
                "region_name": "A區",
                "air_quality_score": 90,
                "facility_score": 90,
                "transport_score": 90,
                "public_service_score": 90,
                "risk_score": 10,
            },
            {
                "region_id": "B",
                "region_name": "B區",
                "air_quality_score": 70,
                "facility_score": 70,
                "transport_score": 70,
                "public_service_score": 70,
                "risk_score": 50,
            },
        ]
    )
