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
    load_env,
    match_district,
    polygon_area_centroid,
    rings_to_multipolygon,
    simplify_geojson,
    simplify_ring,
)

DISTRICTS = ["中區", "東區", "東勢區", "西屯區"]


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("臺中市西屯區台灣大道三段99號", "西屯區"),
        ("台中市西屯區福星路", "西屯區"),
        ("臺中市東勢區豐勢路１２３號", "東勢區"),
        ("臺中市東區自由路", "東區"),
        ("臺中市中區三民路", "中區"),
        ("彰化縣彰化市中山路", None),
        ("臺中市大里區中興路", None),  # not in the given list
        (None, None),
    ],
)
def test_match_district(address, expected):
    assert match_district(address, DISTRICTS) == expected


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


def test_pm25_score_uses_absolute_scale():
    assert build.pm25_score(pd.Series([5.0, 20.0, 35.0, 2.0, 50.0])).tolist() == [100.0, 50.0, 0.0, 100.0, 0.0]


def test_assign_points_handles_holes():
    outer = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    hole = [[4, 4], [4, 6], [6, 6], [6, 4], [4, 4]]
    features = [{"properties": {"district": "A"}, "geometry": {"coordinates": [[outer, hole]]}}]
    assert assign_points([1, 5, 11], [1, 5, 5], features) == ["A", None, None]


def test_min_max():
    s = pd.Series([0.0, 5.0, 10.0])
    assert build.min_max(s).tolist() == [0.0, 50.0, 100.0]
    assert build.min_max(s, reverse=True).tolist() == [100.0, 50.0, 0.0]
    assert build.min_max(pd.Series([3.0, 3.0])).tolist() == [50.0, 50.0]
    assert build.min_max(pd.Series([0.0, 1.0, 3.0]), log=True).tolist() == [0.0, 50.0, 100.0]


@pytest.fixture
def raw_dir(tmp_path):
    pd.DataFrame(
        [
            {"town_code": "66000010", "district": "中區", "district_en": "Central", "area_km2": 1.0, "centroid_lat": 24.14, "centroid_lon": 120.68},
            {"town_code": "66000290", "district": "和平區", "district_en": "Heping", "area_km2": 100.0, "centroid_lat": 24.28, "centroid_lon": 121.14},
        ]
    ).to_csv(tmp_path / "districts.csv", index=False)
    pd.DataFrame({"district": ["中區", "中區", "和平區"], "people_total": [6000, 4000, 2000]}).to_csv(
        tmp_path / "population.csv", index=False
    )
    pd.DataFrame({"district": ["中區"] * 3 + ["和平區"]}).to_csv(tmp_path / "convenience_stores.csv", index=False)
    pd.DataFrame(
        {
            "特約類別": ["4", "4", "5", "4", "1"],
            "終止合約或歇業日期": ["", "20200101", "", "20991231", ""],
            "district": ["中區", "中區", "中區", "和平區", "和平區"],
        }
    ).to_csv(tmp_path / "medical_institutions.csv", index=False)
    pd.DataFrame({"district": ["和平區"] * 3}).to_csv(tmp_path / "debris_flow_streams.csv", index=False)
    with gzip.open(tmp_path / "traffic_accidents.csv.gz", "wt", encoding="utf-8") as f:
        pd.DataFrame(
            {"發生日期": ["20260101", "20260102", "20260110"], "district": ["中區", "中區", "中區"]}
        ).to_csv(f, index=False)
    # two 0.1° squares; 中區 around (120.65, 24.15), 和平區 around (121.15, 24.25)
    def square(lon, lat):
        return [[[lon, lat], [lon + 0.1, lat], [lon + 0.1, lat + 0.1], [lon, lat + 0.1], [lon, lat]]]

    geojson = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"district": "中區"}, "geometry": {"type": "MultiPolygon", "coordinates": [square(120.6, 24.1)]}},
            {"type": "Feature", "properties": {"district": "和平區"}, "geometry": {"type": "MultiPolygon", "coordinates": [square(121.1, 24.2)]}},
        ],
    }
    (tmp_path / "districts.geojson").write_text(json.dumps(geojson), encoding="utf-8")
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
    central, heping = metrics.loc["中區"], metrics.loc["和平區"]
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
    assert scores.loc["台中市中區", "facility_score"] == 100 and scores.loc["台中市和平區", "facility_score"] == 0
    assert scores.loc["台中市和平區", "public_service_score"] == 100
    # 中區 tops accidents, 和平區 tops debris flows: each gets half of the risk score
    assert scores["risk_score"].tolist() == [50.0, 50.0]
    assert scores.loc["台中市中區", "region_id"] == "66000010"
    assert scores.loc["台中市中區", "transport_score"] == 100 and scores.loc["台中市和平區", "transport_score"] == 0
    assert scores.loc["台中市和平區", "air_quality_score"] > scores.loc["台中市中區", "air_quality_score"]


@pytest.mark.skipif(not (RAW_DIR / "sources.json").exists(), reason="data/raw not fetched")
def test_committed_output_matches_raw_data():
    """data/processed/regions.csv must be exactly what build produces from data/raw (reproducible)."""
    metrics, _ = build.compute_metrics()
    expected = build.compute_scores(metrics)
    committed = pd.read_csv(PROCESSED_DIR / "regions.csv", dtype={"region_id": str})
    assert len(committed) == 29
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


@pytest.mark.skipif(not (RAW_DIR / "districts.geojson").exists(), reason="data/raw not fetched")
def test_committed_map_geojson_matches_raw_data():
    committed = json.loads((PROCESSED_DIR / "districts.geojson").read_text(encoding="utf-8"))
    assert committed == build.build_map_geojson()
