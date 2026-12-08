"""Tests for the open-data pipeline (F-01). No network: fetch is not exercised here."""

import gzip
import json

import pandas as pd
import pytest

from src.data_pipeline import build
from src.data_pipeline.common import (
    PROCESSED_DIR,
    RAW_DIR,
    assign_points,
    display_county,
    district_centre,
    load_env,
    match_town,
    normalize_text,
    polygon_area_centroid,
    rings_to_multipolygon,
    simplify_geojson,
    simplify_ring,
    town_index,
)

TOWNS = town_index(
    [
        ("臺中市", "中區", "66000010"),
        ("臺中市", "東區", "66000020"),
        ("臺中市", "東勢區", "66000100"),
        ("臺中市", "西屯區", "66000060"),
        ("臺中市", "大安區", "66000220"),
        ("臺北市", "大安區", "63000030"),
        ("新竹市", "東區", "10018010"),
        ("彰化縣", "彰化市", "10007010"),
    ]
)


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("臺中市西屯區台灣大道三段99號", "66000060"),
        ("台中市西屯區福星路", "66000060"),
        ("407臺中市西屯區福星路", "66000060"),  # leading postal code
        ("臺中市東勢區豐勢路１２３號", "66000100"),
        ("臺中市東區自由路", "66000020"),
        ("臺中市中區三民路", "66000010"),
        # the same district name in different counties maps to different towns
        ("台北市大安區忠孝東路", "63000030"),
        ("臺中市大安區中山南路", "66000220"),
        ("新竹市東區光復路", "10018010"),
        ("彰化縣彰化市中山路", "10007010"),
        ("臺中市大里區中興路", None),  # not in the given list
        ("臺中縣大里市中興路", None),  # pre-2010 county name
        (None, None),
    ],
)
def test_match_town(address, expected):
    assert match_town(address, TOWNS) == expected


def test_county_spelling():
    assert normalize_text("台北市大安區") == "臺北市大安區"
    assert normalize_text("台東縣台東市") == "臺東縣台東市"  # only county names are unified
    assert display_county("臺中市") == "台中市"


def test_polygon_area_centroid_with_hole():
    # 0.1° x 0.1° square at lat 24 (clockwise) with a 0.05° x 0.05° hole (counter-clockwise)
    outer = [(120.0, 24.0), (120.0, 24.1), (120.1, 24.1), (120.1, 24.0), (120.0, 24.0)]
    hole = [(120.0, 24.0), (120.05, 24.0), (120.05, 24.05), (120.0, 24.05), (120.0, 24.0)]
    full, lon, lat = polygon_area_centroid([outer])
    assert full == pytest.approx(11.12 * 10.16, rel=0.01)  # ~11.12 km (lat) x ~10.16 km (lon at 24°)
    assert (lon, lat) == pytest.approx((120.05, 24.05), abs=1e-3)
    holed, lon, lat = polygon_area_centroid([outer, hole])
    assert holed == pytest.approx(full * 0.75, rel=0.01)
    assert lon > 120.05 and lat > 24.05  # centroid moves away from the hole


def test_district_centre_stays_inside_when_islands_pull_the_centroid_away():
    # mainland 0.1° x 0.1° (clockwise) plus a larger island far to the south-west, like 旗津區 and 東沙
    mainland = [(120.2, 22.6), (120.2, 22.7), (120.3, 22.7), (120.3, 22.6), (120.2, 22.6)]
    island = [(116.6, 20.6), (116.6, 20.75), (116.75, 20.75), (116.75, 20.6), (116.6, 20.6)]
    area, lon, lat = district_centre([mainland, island])
    assert area == polygon_area_centroid([mainland, island])[0]  # area is unchanged
    # the area-weighted centroid would be in the sea between them; the island is the larger polygon
    assert (lon, lat) == pytest.approx((116.675, 20.675), abs=1e-3)


def test_district_centre_keeps_the_centroid_when_it_is_inside():
    square = [(120.0, 24.0), (120.0, 24.1), (120.1, 24.1), (120.1, 24.0), (120.0, 24.0)]
    assert district_centre([square]) == polygon_area_centroid([square])


def test_pm25_score_uses_absolute_scale():
    assert build.pm25_score(pd.Series([5.0, 20.0, 35.0, 2.0, 50.0])).tolist() == [100.0, 50.0, 0.0, 100.0, 0.0]


def test_assign_points_handles_holes():
    outer = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    hole = [[4, 4], [4, 6], [6, 6], [6, 4], [4, 4]]
    features = [{"properties": {"town_code": "A"}, "geometry": {"coordinates": [[outer, hole]]}}]
    assert assign_points([1, 5, 11], [1, 5, 5], features) == ["A", None, None]


def test_min_max():
    s = pd.Series([0.0, 5.0, 10.0])
    assert build.min_max(s).tolist() == [0.0, 50.0, 100.0]
    assert build.min_max(s, reverse=True).tolist() == [100.0, 50.0, 0.0]
    assert build.min_max(pd.Series([3.0, 3.0])).tolist() == [50.0, 50.0]
    assert build.min_max(pd.Series([0.0, 1.0, 3.0]), log=True).tolist() == [0.0, 50.0, 100.0]


CENTRAL, HEPING, HSINCHU_EAST, HSINCHU_NORTH = "66000010", "66000290", "10018010", "10018020"


@pytest.fixture
def raw_dir(tmp_path):
    pd.DataFrame(
        [
            {"town_code": CENTRAL, "county": "臺中市", "district": "中區", "district_en": "Central", "area_km2": 1.0, "centroid_lat": 24.14, "centroid_lon": 120.68},
            {"town_code": HEPING, "county": "臺中市", "district": "和平區", "district_en": "Heping", "area_km2": 100.0, "centroid_lat": 24.28, "centroid_lon": 121.14},
            # a second county: scores are scaled within each county
            {"town_code": HSINCHU_EAST, "county": "新竹市", "district": "東區", "district_en": "East", "area_km2": 10.0, "centroid_lat": 24.80, "centroid_lon": 120.97},
            {"town_code": HSINCHU_NORTH, "county": "新竹市", "district": "北區", "district_en": "North", "area_km2": 10.0, "centroid_lat": 24.82, "centroid_lon": 120.95},
        ]
    ).to_csv(tmp_path / "districts.csv", index=False)
    pd.DataFrame(
        {"town_code": [CENTRAL, CENTRAL, HEPING, HSINCHU_EAST, HSINCHU_NORTH], "people_total": [6000, 4000, 2000, 1000, 1000]}
    ).to_csv(tmp_path / "population.csv", index=False)
    # 新竹市: 東區 has 1 store per km2, 北區 2; both far fewer than 臺中市中區 (3 per km2)
    pd.DataFrame({"town_code": [CENTRAL] * 3 + [HEPING] + [HSINCHU_EAST] * 10 + [HSINCHU_NORTH] * 20}).to_csv(
        tmp_path / "convenience_stores.csv", index=False
    )
    pd.DataFrame(
        {
            "特約類別": ["4", "4", "5", "4", "1"],
            "終止合約或歇業日期": ["", "20200101", "", "20991231", ""],
            "town_code": [CENTRAL, CENTRAL, CENTRAL, HEPING, HEPING],
        }
    ).to_csv(tmp_path / "medical_institutions.csv", index=False)
    pd.DataFrame({"town_code": [HEPING] * 3}).to_csv(tmp_path / "debris_flow_streams.csv", index=False)
    with gzip.open(tmp_path / "traffic_accidents.csv.gz", "wt", encoding="utf-8") as f:
        pd.DataFrame(
            {"發生日期": ["20260101", "20260102", "20260110"], "town_code": [CENTRAL, CENTRAL, CENTRAL]}
        ).to_csv(f, index=False)
    # two 0.1° squares; 中區 around (120.65, 24.15), 和平區 around (121.15, 24.25)
    def square(lon, lat):
        return [[[lon, lat], [lon + 0.1, lat], [lon + 0.1, lat + 0.1], [lon, lat + 0.1], [lon, lat]]]

    geojson = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"town_code": CENTRAL}, "geometry": {"type": "MultiPolygon", "coordinates": [square(120.6, 24.1)]}},
            {"type": "Feature", "properties": {"town_code": HEPING}, "geometry": {"type": "MultiPolygon", "coordinates": [square(121.1, 24.2)]}},
        ],
    }
    (tmp_path / "districts.geojson.gz").write_bytes(gzip.compress(json.dumps(geojson).encode("utf-8")))
    pd.DataFrame(
        [
            {"kind": "bus", "uid": "B1", "name": "a", "lon": 120.65, "lat": 24.15, "routes": 3},
            {"kind": "bus", "uid": "B2", "name": "b", "lon": 120.66, "lat": 24.16, "routes": 2},
            {"kind": "bus", "uid": "B3", "name": "c", "lon": 121.15, "lat": 24.25, "routes": 1},
            {"kind": "bus", "uid": "B4", "name": "outside", "lon": 120.0, "lat": 24.0, "routes": 9},
            {"kind": "tra", "uid": "T1", "name": "d", "lon": 120.65, "lat": 24.12, "routes": None},
        ]
    ).to_csv(tmp_path / "transit_stations.csv", index=False)
    pd.DataFrame(
        [
            {"siteid": "1", "sitename": "近中區", "twd97lat": 24.16, "twd97lon": 120.70},
            {"siteid": "2", "sitename": "近和平", "twd97lat": 24.25, "twd97lon": 121.10},
            {"siteid": "3", "sitename": "缺資料", "twd97lat": 24.20, "twd97lon": 120.90},
        ]
    ).to_csv(tmp_path / "air_stations.csv", index=False)
    hours = {f"monitorvalue{h:02d}": None for h in range(24)}
    air = []
    for day in ("2026-01-01", "2026-01-02"):
        air.append({"siteid": "1", "sitename": "近中區", "monitordate": day, **hours, **{f"monitorvalue{h:02d}": 20 for h in range(24)}})
        air.append({"siteid": "2", "sitename": "近和平", "monitordate": day, **hours, **{f"monitorvalue{h:02d}": 5 for h in range(23)}, "monitorvalue23": "x"})
        air.append({"siteid": "3", "sitename": "缺資料", "monitordate": day, **hours, "monitorvalue00": 99})
    with gzip.open(tmp_path / "air_pm25_hourly.csv.gz", "wt", encoding="utf-8") as f:
        pd.DataFrame(air).to_csv(f, index=False)
    (tmp_path / "sources.json").write_text(
        json.dumps({"medical": {"retrieved_at": "2026-12-08T00:00:00Z"}}), encoding="utf-8"
    )
    return tmp_path


def test_compute_metrics(raw_dir):
    metrics, meta = build.compute_metrics(raw_dir)
    central, heping = metrics.loc[CENTRAL], metrics.loc[HEPING]
    assert central["county"] == "臺中市" and central["district"] == "中區"
    assert central["population"] == 10000
    assert central["stores_per_km2"] == 3.0 and heping["stores_per_km2"] == 0.01
    # 中區: clinic closed in 2020 and the pharmacy (類別 5) are excluded; 和平區 keeps both
    assert central["medical_institutions"] == 1 and heping["medical_institutions"] == 2
    assert central["medical_per_10k"] == 1.0 and heping["medical_per_10k"] == 10.0
    assert heping["debris_flow_streams"] == 3 and central["debris_flow_streams"] == 0
    # 10 days of data, annualised: 3 / 10000 * 1000 * 365 / 10
    assert central["accidents_per_1k_per_year"] == pytest.approx(10.95)
    assert heping["traffic_accidents"] == 0
    assert meta["periods"]["accidents"].startswith("2026-01-01～2026-01-10")
    # bus: route-stops summed per district, the point outside every polygon is dropped
    assert central["bus_route_stops"] == 5 and heping["bus_route_stops"] == 1
    assert central["rail_stations"] == 1 and heping["rail_stations"] == 0
    # air: the station with 1/24 coverage is excluded; the invalid "x" reading is ignored
    assert set(meta["periods"]["air_stations_used"]) == {"近中區", "近和平"}
    assert meta["periods"]["air_stations_used"]["近和平"]["pm25"] == 5.0
    assert 5.0 < heping["pm25_ugm3"] < central["pm25_ugm3"] < 20.0


def test_compute_scores(raw_dir):
    metrics, _ = build.compute_metrics(raw_dir)
    scores = build.compute_scores(metrics)
    assert list(scores.columns) == build.OUTPUT_COLUMNS
    scores = scores.set_index("region_name")
    assert scores.loc["台中市中區", "county"] == "台中市" and scores.loc["新竹市東區", "county"] == "新竹市"
    assert scores.loc["台中市中區", "facility_score"] == 100 and scores.loc["台中市和平區", "facility_score"] == 0
    # min-max is within each county: 新竹市北區 has fewer stores than 台中市中區 but tops its own county
    assert scores.loc["新竹市北區", "facility_score"] == 100 and scores.loc["新竹市東區", "facility_score"] == 0
    assert scores.loc["台中市和平區", "public_service_score"] == 100
    # 中區 tops accidents, 和平區 tops debris flows: each gets half of the risk score
    assert scores.loc[["台中市中區", "台中市和平區"], "risk_score"].tolist() == [50.0, 50.0]
    assert scores.loc["台中市中區", "region_id"] == "66000010"
    assert scores.loc["台中市中區", "transport_score"] == 100 and scores.loc["台中市和平區", "transport_score"] == 0
    assert scores.loc["台中市和平區", "air_quality_score"] > scores.loc["台中市中區", "air_quality_score"]


@pytest.mark.skipif(not (RAW_DIR / "sources.json").exists(), reason="data/raw not fetched")
def test_committed_output_matches_raw_data():
    """data/processed/regions.csv must be exactly what build produces from data/raw (reproducible)."""
    metrics, _ = build.compute_metrics()
    expected = build.compute_scores(metrics)
    committed = pd.read_csv(PROCESSED_DIR / "regions.csv", dtype={"region_id": str})
    assert committed["county"].nunique() == 22
    pd.testing.assert_frame_equal(committed, expected, check_dtype=False)


def test_rings_to_multipolygon_groups_holes():
    outer_cw = [(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]
    hole_ccw = [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8), (0.2, 0.2)]
    second_cw = [(2, 0), (2, 1), (3, 1), (3, 0), (2, 0)]
    polygons = rings_to_multipolygon([outer_cw, hole_ccw, second_cw])
    assert [len(p) for p in polygons] == [2, 1]
    assert polygons[0][0] == [list(p) for p in outer_cw[::-1]]  # exterior becomes counter-clockwise


def test_load_env(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_bytes(b"# comment\r\nPIPELINE_TEST_A=one\r\nPIPELINE_TEST_B = 'two'\r\nPIPELINE_TEST_C=keep\r\n")
    monkeypatch.delenv("PIPELINE_TEST_A", raising=False)
    monkeypatch.delenv("PIPELINE_TEST_B", raising=False)
    monkeypatch.setenv("PIPELINE_TEST_C", "existing")
    load_env(env)
    import os

    assert os.environ["PIPELINE_TEST_A"] == "one"
    assert os.environ["PIPELINE_TEST_B"] == "two"
    assert os.environ["PIPELINE_TEST_C"] == "existing"
    monkeypatch.delenv("PIPELINE_TEST_A")
    monkeypatch.delenv("PIPELINE_TEST_B")


def test_simplify_ring_drops_near_collinear_points():
    # a 1° square whose edges carry tiny wiggles (1e-5°) that are below the tolerance
    ring = [[0, 0], [0.5, 0.00001], [1, 0], [1, 0.5], [1, 1], [0.5, 1], [0, 1], [0, 0.5], [0, 0]]
    simplified = simplify_ring(ring, tolerance=0.001)
    assert simplified[0] == simplified[-1] == [0, 0]
    assert sorted(map(tuple, simplified[:-1])) == [(0, 0), (0, 1), (1, 0), (1, 1)]


def test_simplify_ring_keeps_real_corners():
    ring = [[0, 0], [1, 0], [1, 1], [0.5, 0.2], [0, 1], [0, 0]]  # a notch at (0.5, 0.2)
    assert [0.5, 0.2] in simplify_ring(ring, tolerance=0.01)


def test_simplify_geojson_drops_collapsed_polygons():
    big = [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]
    # 6-point sliver narrower than the tolerance: simplifies to fewer than 4 points
    sliver = [[[5, 5], [5.1, 5.00001], [5.2, 5], [5.1, 4.99999], [5.05, 5.000005], [5, 5]]]
    geojson = {"features": [{"properties": {"x": 1}, "geometry": {"type": "MultiPolygon", "coordinates": [big, sliver]}}]}
    out = simplify_geojson(geojson, tolerance=0.001)
    assert out["features"][0]["properties"] == {"x": 1}
    assert len(out["features"][0]["geometry"]["coordinates"]) == 1


@pytest.mark.skipif(not (RAW_DIR / "districts.geojson.gz").exists(), reason="data/raw not fetched")
def test_committed_map_geojson_matches_raw_data():
    committed = json.loads((PROCESSED_DIR / "districts.geojson").read_text(encoding="utf-8"))
    assert committed == build.build_map_geojson()
