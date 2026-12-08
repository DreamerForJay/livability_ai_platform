import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from src.config import DATA_PATH, GEOJSON_PATH


def load_regions() -> pd.DataFrame:
    df = pd.read_csv(DATA_PATH)
    numeric_columns = [
        "air_quality_score",
        "facility_score",
        "transport_score",
        "public_service_score",
        "risk_score",
        "latitude",
        "longitude",
        "population",
    ]
    df[numeric_columns] = df[numeric_columns].apply(pd.to_numeric, errors="coerce")
    return df


def load_district_geojson() -> dict:
    """Simplified district boundaries; features are keyed by properties.region_name (F-04)."""
    return _read_geojson(GEOJSON_PATH)


@lru_cache(maxsize=4)
def _read_geojson(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
