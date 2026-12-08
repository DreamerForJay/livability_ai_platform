"""Schema checks for the dataset the app ships with; independent of its values (T-01)."""

from src.data_loader import load_regions

SCORE_COLUMNS = [
    "air_quality_score",
    "facility_score",
    "transport_score",
    "public_service_score",
    "risk_score",
]


def test_dataset_schema():
    df = load_regions()
    assert not df.empty
    expected = {"region_id", "region_name", "latitude", "longitude", "population", *SCORE_COLUMNS}
    assert expected <= set(df.columns)
    assert df["region_id"].is_unique
    assert df["region_name"].is_unique
    assert df["region_name"].str.startswith("台中市").all()
    assert not df[sorted(expected)].isna().any().any()
    assert df[SCORE_COLUMNS].ge(0).all().all() and df[SCORE_COLUMNS].le(100).all().all()
    assert df["latitude"].between(23.9, 24.5).all() and df["longitude"].between(120.4, 121.5).all()
