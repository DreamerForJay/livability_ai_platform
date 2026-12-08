"""Schema checks for the dataset the app ships with; independent of its values (T-01)."""

from src.data_loader import load_regions
from src.resolver import ADDRESS_ALIASES, suggested_queries, resolve_address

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


def test_dataset_covers_all_29_taichung_districts():
    assert len(load_regions()) == 29


def test_every_landmark_alias_points_to_a_region_in_the_data():
    names = set(load_regions()["region_name"])
    assert set(ADDRESS_ALIASES.values()) <= names


def test_suggested_queries_resolve():
    df = load_regions()
    assert all(resolve_address(query, df) for query in suggested_queries())


def test_map_boundaries_match_regions():
    from src.data_loader import load_district_geojson

    features = load_district_geojson()["features"]
    by_name = {f["properties"]["region_name"]: f["properties"]["region_id"] for f in features}
    regions = load_regions()
    assert by_name == dict(zip(regions["region_name"], regions["region_id"].astype(str)))
    assert all(f["geometry"]["coordinates"] for f in features)
