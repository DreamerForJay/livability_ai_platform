"""Schema checks for the dataset the app ships with; independent of its values (T-01)."""

import pytest

from src.config import COUNTY_ORDER
from src.data_loader import list_counties, load_all_regions, load_regions
from src.resolver import ADDRESS_ALIASES, county_of, suggested_queries, resolve_address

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


def test_dataset_covers_all_22_counties():
    df = load_all_regions()
    assert len(df) == 368
    assert list_counties(df) == list(COUNTY_ORDER)
    assert df["region_id"].is_unique and df["region_name"].is_unique
    assert (df["region_name"].map(county_of) == df["county"]).all()
    assert not df[[*SCORE_COLUMNS, "latitude", "longitude", "population"]].isna().any().any()
    assert df[SCORE_COLUMNS].ge(0).all().all() and df[SCORE_COLUMNS].le(100).all().all()
    # every centre is in Taiwan proper or its islands (旗津區 must not sit near 東沙, F-06)
    assert df["latitude"].between(21.8, 26.5).all() and df["longitude"].between(118.1, 122.1).all()  # 金門 is at 118.2


def test_scores_are_scaled_within_each_county():
    df = load_all_regions()
    for county, group in df.groupby("county"):
        if group["facility_score"].nunique() > 1:
            assert group["facility_score"].min() == 0 and group["facility_score"].max() == 100, county


def test_every_landmark_alias_points_to_a_region_in_the_data():
    names = set(load_regions()["region_name"])
    assert set(ADDRESS_ALIASES.values()) <= names


def test_suggested_queries_resolve():
    df = load_regions()
    assert all(resolve_address(query, df) for query in suggested_queries())


@pytest.mark.parametrize("county", COUNTY_ORDER)
def test_suggested_queries_resolve_in_every_county(county):
    df = load_all_regions()
    names = df[df["county"] == county].sort_values("population", ascending=False)["region_name"].tolist()
    for query in suggested_queries(county, names):
        match = resolve_address(query, df, county)
        assert match is not None and county_of(match.region_name) == county, query


def test_map_boundaries_match_regions():
    from src.data_loader import load_district_geojson

    features = load_district_geojson()["features"]
    by_name = {f["properties"]["region_name"]: f["properties"]["region_id"] for f in features}
    regions = load_all_regions()
    assert by_name == dict(zip(regions["region_name"], regions["region_id"].astype(str)))
    assert all(f["geometry"]["coordinates"] for f in features)
    taipei = load_district_geojson("台北市")["features"]
    assert len(taipei) == 12 and {f["properties"]["county"] for f in taipei} == {"台北市"}
