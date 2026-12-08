from __future__ import annotations

import pandas as pd

import json

from src.config import DATA_META_PATH, DEFAULT_COUNTY, DEFAULT_WEIGHTS
from src.data_loader import list_counties, load_all_regions, load_regions
from src.resolver import county_of, resolve_address
from src.scoring import calculate_livability_score, normalize_weights
from src.summary import generate_region_summary, persona_recommendations, score_badges


class UnknownCountyError(ValueError):
    pass


def check_county(county: str | None) -> str:
    """The county to use (default 台中市); raises UnknownCountyError for a name not in the data."""
    county = county or DEFAULT_COUNTY
    if county not in list_counties():
        raise UnknownCountyError(county)
    return county


def load_ranked_regions(weights: dict[str, float] | None = None, county: str | None = DEFAULT_COUNTY) -> pd.DataFrame:
    """Districts of one county ranked among themselves; scores compare districts in the same county (F-06)."""
    selected = normalize_weights(weights or DEFAULT_WEIGHTS.copy())
    return calculate_livability_score(load_regions(county), selected)


def counties() -> list[dict[str, object]]:
    df = load_all_regions()
    sizes = df.groupby("county").size()
    return [{"county": name, "regions": int(sizes[name])} for name in list_counties(df)]


def serialize_region(row: pd.Series) -> dict[str, object]:
    population = int(float(row["population"])) if pd.notna(row["population"]) else 0
    return {
        "region_id": str(row["region_id"]),
        "region_name": str(row["region_name"]),
        "county": str(row["county"]),
        "air_quality_score": float(row["air_quality_score"]),
        "facility_score": float(row["facility_score"]),
        "transport_score": float(row["transport_score"]),
        "public_service_score": float(row["public_service_score"]),
        "risk_score": float(row["risk_score"]),
        "latitude": float(row["latitude"]),
        "longitude": float(row["longitude"]),
        "population": population,
        "livability_score": float(row["livability_score"]),
        "summary_text": generate_region_summary(row),
        "badges": score_badges(row),
        "recommendations": persona_recommendations(row),
    }


def list_regions(weights: dict[str, float] | None = None, county: str | None = DEFAULT_COUNTY) -> list[dict[str, object]]:
    ranked = load_ranked_regions(weights, county)
    return [serialize_region(row) for _, row in ranked.iterrows()]


def get_region(identifier: str, weights: dict[str, float] | None = None) -> dict[str, object] | None:
    """Look a region up by id or name in any county; it is ranked within its own county."""
    regions = load_all_regions()
    found = regions[(regions["region_id"] == identifier) | (regions["region_name"] == identifier)]
    if found.empty:
        return None
    ranked = load_ranked_regions(weights, found.iloc[0]["county"])
    return serialize_region(ranked[ranked["region_id"] == found.iloc[0]["region_id"]].iloc[0])


def resolve_query(
    query: str, weights: dict[str, float] | None = None, county: str | None = DEFAULT_COUNTY
) -> dict[str, object] | None:
    """Resolve within ``county`` first, then the whole country; the region is ranked within its own county."""
    match = resolve_address(query, load_all_regions(), county)
    if not match:
        return None
    ranked = load_ranked_regions(weights, county_of(match.region_name))
    matched = ranked[ranked["region_name"] == match.region_name]
    if matched.empty:
        return None
    return {
        "query": match.query,
        "region_name": match.region_name,
        "confidence": match.confidence,
        "matched_by": match.matched_by,
        "region": serialize_region(matched.iloc[0]),
    }


def metadata() -> dict[str, object]:
    meta = json.loads(DATA_META_PATH.read_text(encoding="utf-8")) if DATA_META_PATH.exists() else {}
    sources = meta.get("sources", {})
    return {
        "city": DEFAULT_COUNTY,
        "default_county": DEFAULT_COUNTY,
        "counties": list_counties(),
        "data_status": "open_data" if sources else "unknown",
        "current_sources": [
            {
                "title": source.get("title"),
                "publisher": source.get("publisher"),
                "dataset": source.get("dataset"),
                "period": source.get("period") or source.get("version"),
                "retrieved_at": source.get("retrieved_at"),
            }
            for source in sources.values()
        ],
        "periods": {key: value for key, value in meta.get("periods", {}).items() if isinstance(value, str)},
        "methods": meta.get("methods", {}),
        "next_sources": [
            "內政部 TGOS 或其他 geocoding 服務（F-03）",
            "淹水潛勢、土壤液化潛勢等其他災害資料",
        ],
    }
