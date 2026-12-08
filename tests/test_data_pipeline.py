"""Tests for the open-data pipeline (F-01). No network: fetch is not exercised here."""

import gzip
import json

import pandas as pd
import pytest

from src.data_pipeline import build
from src.data_pipeline.common import RAW_DIR, PROCESSED_DIR, match_district, polygon_area_centroid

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


@pytest.mark.skipif(not (RAW_DIR / "sources.json").exists(), reason="data/raw not fetched")
def test_committed_output_matches_raw_data():
    """data/processed/regions.csv must be exactly what build produces from data/raw (reproducible)."""
    metrics, _ = build.compute_metrics()
    expected = build.compute_scores(metrics)
    committed = pd.read_csv(PROCESSED_DIR / "regions.csv", dtype={"region_id": str})
    assert len(committed) == 29
    pd.testing.assert_frame_equal(committed, expected, check_dtype=False)
