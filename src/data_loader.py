import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from src.config import COUNTY_ORDER, DATA_PATH, DEFAULT_COUNTY, GEOJSON_PATH

NUMERIC_COLUMNS = [
    "air_quality_score",
    "facility_score",
    "transport_score",
    "public_service_score",
    "risk_score",
    "latitude",
    "longitude",
    "population",
]


def county_of(region_name: str) -> str:
    """County part of a region name: county names are always 3 characters (台中市西屯區 -> 台中市)."""
    return region_name[:3]


def load_all_regions() -> pd.DataFrame:
    """Every district in the data, all counties (F-06)."""
    df = pd.read_csv(DATA_PATH, dtype={"region_id": str})
    df[NUMERIC_COLUMNS] = df[NUMERIC_COLUMNS].apply(pd.to_numeric, errors="coerce")
    if "county" not in df.columns:  # data built before F-06 has no county column
        df.insert(2, "county", df["region_name"].map(county_of))
    return df


def load_regions(county: str | None = DEFAULT_COUNTY) -> pd.DataFrame:
    """Districts of one county (default 台中市); ``county=None`` returns all counties."""
    df = load_all_regions()
    if county is None:
        return df
    return df[df["county"] == county].reset_index(drop=True)


def list_counties(df: pd.DataFrame | None = None) -> list[str]:
    """Counties present in the data, in COUNTY_ORDER (unknown names last)."""
    counties = set((load_all_regions() if df is None else df)["county"])
    order = {name: i for i, name in enumerate(COUNTY_ORDER)}
    return sorted(counties, key=lambda name: (order.get(name, len(order)), name))


def load_district_geojson(county: str | None = None) -> dict:
    """Simplified district boundaries keyed by properties.region_name (F-04), optionally one county."""
    geojson = _read_geojson(GEOJSON_PATH)
    if county is None:
        return geojson
    return _county_geojson(GEOJSON_PATH, county)


@lru_cache(maxsize=4)
def _read_geojson(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=32)
def _county_geojson(path: Path, county: str) -> dict:
    features = [
        feature
        for feature in _read_geojson(path)["features"]
        if feature["properties"].get("county", county_of(feature["properties"]["region_name"])) == county
    ]
    return {"type": "FeatureCollection", "features": features}
