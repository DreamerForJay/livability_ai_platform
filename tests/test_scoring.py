from src.config import DEFAULT_WEIGHTS
from src.scoring import calculate_livability_score, effective_weights, normalize_weights


def test_normalize_weights_returns_unit_sum():
    weights = normalize_weights({"air_quality_score": 1, "facility_score": 1, "transport_score": 1, "public_service_score": 1, "risk_score": 1})
    assert round(sum(weights.values()), 6) == 1.0


def test_calculate_livability_score_uses_reverse_risk(sample_regions):
    scored = calculate_livability_score(sample_regions)
    assert "livability_score" in scored.columns
    assert scored.iloc[0]["region_name"] == "A區"


def test_calculate_livability_score_adds_rank_and_percentiles(sample_regions):
    scored = calculate_livability_score(sample_regions)
    assert scored["rank"].tolist() == [1, 2]
    assert scored["livability_percentile"].tolist() == [1.0, 0.5]
    # risk percentile follows the raw risk score: B has the higher risk
    assert scored.set_index("region_name")["risk_percentile"].to_dict() == {"A區": 0.5, "B區": 1.0}


def test_effective_weights_falls_back_to_defaults_when_all_zero():
    zero = {key: 0.0 for key in DEFAULT_WEIGHTS}
    assert effective_weights(zero) == DEFAULT_WEIGHTS


def test_effective_weights_matches_scoring(sample_regions):
    raw = {"air_quality_score": 2, "facility_score": 0, "transport_score": 0, "public_service_score": 0, "risk_score": 2}
    used = effective_weights(raw)
    assert used == {"air_quality_score": 0.5, "facility_score": 0.0, "transport_score": 0.0, "public_service_score": 0.0, "risk_score": 0.5}
    assert calculate_livability_score(sample_regions, raw).equals(calculate_livability_score(sample_regions, used))
