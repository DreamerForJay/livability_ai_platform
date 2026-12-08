from __future__ import annotations

import pandas as pd

from src.config import DEFAULT_WEIGHTS


def normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    total = sum(weights.values())
    if total <= 0:
        return DEFAULT_WEIGHTS.copy()
    return {key: value / total for key, value in weights.items()}


def effective_weights(weights: dict[str, float] | None) -> dict[str, float]:
    """Weights actually used for scoring: normalized to sum 1, or the defaults when all are 0 (B-02)."""
    selected = normalize_weights(weights or DEFAULT_WEIGHTS.copy())
    return {key: round(value, 6) for key, value in selected.items()}


def calculate_livability_score(
    df: pd.DataFrame,
    weights: dict[str, float] | None = None,
) -> pd.DataFrame:
    selected = normalize_weights(weights or DEFAULT_WEIGHTS.copy())
    scored = df.copy()
    scored["livability_score"] = (
        scored["air_quality_score"] * selected["air_quality_score"]
        + scored["facility_score"] * selected["facility_score"]
        + scored["transport_score"] * selected["transport_score"]
        + scored["public_service_score"] * selected["public_service_score"]
        + (100 - scored["risk_score"]) * selected["risk_score"]
    ).round(2)
    scored = scored.sort_values("livability_score", ascending=False).reset_index(drop=True)
    return add_relative_position(scored)


INDICATOR_COLUMNS = ["air_quality_score", "facility_score", "transport_score", "public_service_score", "risk_score"]


def add_relative_position(scored: pd.DataFrame) -> pd.DataFrame:
    """Add rank (1 = best) and percentile columns (0-1, 1 = highest value) among the given regions.

    Scores are relative positions among Taichung's districts, so summary labels use these
    percentiles instead of fixed score thresholds (F-01).
    """
    scored = scored.copy()
    scored["rank"] = scored["livability_score"].rank(ascending=False, method="min").astype(int)
    scored["livability_percentile"] = scored["livability_score"].rank(pct=True)
    for column in INDICATOR_COLUMNS:
        scored[f"{column.removesuffix('_score')}_percentile"] = scored[column].rank(pct=True)
    return scored


def build_breakdown(row: pd.Series, weights: dict[str, float]) -> dict[str, float]:
    selected = normalize_weights(weights)
    return {
        "空氣品質": round(row["air_quality_score"] * selected["air_quality_score"], 2),
        "生活機能": round(row["facility_score"] * selected["facility_score"], 2),
        "交通便利": round(row["transport_score"] * selected["transport_score"], 2),
        "公共服務": round(row["public_service_score"] * selected["public_service_score"], 2),
        "風險反向": round((100 - row["risk_score"]) * selected["risk_score"], 2),
    }
