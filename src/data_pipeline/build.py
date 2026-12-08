"""Turn data/raw/ into district scores (F-01 step 2). Reads local files only, no network.

Usage: python -m src.data_pipeline.build
Outputs in data/processed/:
  regions.csv          columns used by the app (scores 0-100)
  regions_metrics.csv  the raw metric behind every score, for tracing
  regions_meta.json    sources, periods and the scoring method of each indicator
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from src.data_pipeline.common import APP_CITY, PROCESSED_DIR, RAW_DIR

SCORE_COLUMNS = ["air_quality_score", "facility_score", "transport_score", "public_service_score", "risk_score"]
OUTPUT_COLUMNS = ["region_id", "region_name", *SCORE_COLUMNS, "latitude", "longitude", "population"]

# 健保特約類別: 1 醫學中心, 2 區域醫院, 3 地區醫院, 4 診所 (5 藥局 and others are excluded)
MEDICAL_CONTRACT_TYPES = {"1", "2", "3", "4"}

METHODS = {
    "facility_score": "每平方公里的五大超商（含全聯）門市數，取 log(1+x) 後以 29 區做 min-max 轉為 0–100。",
    "public_service_score": "每萬人的健保特約醫院與診所數，以 29 區做 min-max 轉為 0–100。",
    "risk_score": (
        "兩項各占一半：土石流潛勢溪流條數取 log(1+x) 後 min-max；"
        "每千人年化交通事故件數（A1＋A2）min-max。分數越高風險越高。"
    ),
    "air_quality_score": "尚未計算（需要環境部 API 金鑰）。",
    "transport_score": "尚未計算（需要 TDX API 金鑰）。",
}


def min_max(series: pd.Series, *, log: bool = False, reverse: bool = False) -> pd.Series:
    values = series.astype(float).map(math.log1p) if log else series.astype(float)
    span = values.max() - values.min()
    scaled = (values - values.min()) / span * 100 if span else pd.Series(50.0, index=series.index)
    return (100 - scaled if reverse else scaled).round(2)


def _count_by_district(df: pd.DataFrame, districts: pd.Index) -> pd.Series:
    return df.groupby("district").size().reindex(districts, fill_value=0)


def compute_metrics(raw_dir: Path = RAW_DIR) -> tuple[pd.DataFrame, dict]:
    sources = json.loads((raw_dir / "sources.json").read_text(encoding="utf-8"))
    districts = pd.read_csv(raw_dir / "districts.csv", dtype={"town_code": str}).set_index("district")
    index = districts.index

    population = pd.read_csv(raw_dir / "population.csv").groupby("district")["people_total"].sum().reindex(index)

    stores = _count_by_district(pd.read_csv(raw_dir / "convenience_stores.csv", dtype=str), index)

    medical = pd.read_csv(raw_dir / "medical_institutions.csv", dtype=str)
    as_of = sources["medical"]["retrieved_at"][:10].replace("-", "")
    end = medical["終止合約或歇業日期"].fillna("")
    active = medical[medical["特約類別"].isin(MEDICAL_CONTRACT_TYPES) & ((end == "") | (end > as_of))]
    medical_count = _count_by_district(active, index)

    debris = _count_by_district(pd.read_csv(raw_dir / "debris_flow_streams.csv", dtype=str), index)

    accidents = pd.read_csv(raw_dir / "traffic_accidents.csv.gz", dtype=str)
    dates = pd.to_datetime(accidents["發生日期"], format="%Y%m%d")
    days = (dates.max() - dates.min()).days + 1
    accident_count = _count_by_district(accidents, index)

    metrics = pd.DataFrame(
        {
            "town_code": districts["town_code"],
            "area_km2": districts["area_km2"],
            "population": population,
            "stores": stores,
            "stores_per_km2": (stores / districts["area_km2"]).round(4),
            "medical_institutions": medical_count,
            "medical_per_10k": (medical_count / population * 10_000).round(4),
            "debris_flow_streams": debris,
            "traffic_accidents": accident_count,
            "accidents_per_1k_per_year": (accident_count / population * 1_000 * 365 / days).round(4),
            "latitude": districts["centroid_lat"],
            "longitude": districts["centroid_lon"],
        }
    )
    periods = {
        "medical_as_of": as_of,
        "accidents": f"{dates.min():%Y-%m-%d}～{dates.max():%Y-%m-%d}（{days} 天）",
    }
    return metrics, {"sources": sources, "periods": periods}


def compute_scores(metrics: pd.DataFrame) -> pd.DataFrame:
    risk = (
        min_max(metrics["debris_flow_streams"], log=True) + min_max(metrics["accidents_per_1k_per_year"])
    ) / 2
    scores = pd.DataFrame(
        {
            "region_id": metrics["town_code"],
            "region_name": APP_CITY + metrics.index,
            "air_quality_score": float("nan"),
            "facility_score": min_max(metrics["stores_per_km2"], log=True),
            "transport_score": float("nan"),
            "public_service_score": min_max(metrics["medical_per_10k"]),
            "risk_score": risk.round(2),
            "latitude": metrics["latitude"],
            "longitude": metrics["longitude"],
            "population": metrics["population"].astype(int),
        }
    )
    return scores[OUTPUT_COLUMNS].sort_values("region_id").reset_index(drop=True)


def main() -> None:
    metrics, meta = compute_metrics()
    scores = compute_scores(metrics)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    scores.to_csv(PROCESSED_DIR / "regions.csv", index=False, lineterminator="\n")
    metrics.reset_index().rename(columns={"index": "district"}).to_csv(
        PROCESSED_DIR / "regions_metrics.csv", index=False, lineterminator="\n"
    )
    missing = [c for c in SCORE_COLUMNS if scores[c].isna().any()]
    meta.update(methods=METHODS, missing_scores=missing)
    (PROCESSED_DIR / "regions_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {len(scores)} regions; missing scores: {missing or 'none'}")


if __name__ == "__main__":
    main()
