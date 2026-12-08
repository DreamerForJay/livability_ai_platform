"""Turn data/raw/ into district scores (F-01 step 2). Reads local files only, no network.

Metrics are computed for every town in Taiwan; min-max scaling is done within each county, so
scores compare a district with the other districts of the same county (F-06 phase 1).

Usage: python -m src.data_pipeline.build
Outputs in data/processed/:
  regions.csv          columns used by the app (scores 0-100)
  regions_metrics.csv  the raw metric behind every score, for tracing
  regions_meta.json    sources, periods and the scoring method of each indicator
  districts.geojson    simplified district boundaries for the map (F-04)
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from src.data_pipeline.common import (
    EARTH_RADIUS_KM,
    PROCESSED_DIR,
    RAW_DIR,
    assign_points,
    display_county,
    read_raw_geojson,
    simplify_geojson,
)

SCORE_COLUMNS = ["air_quality_score", "facility_score", "transport_score", "public_service_score", "risk_score"]
OUTPUT_COLUMNS = ["region_id", "region_name", "county", *SCORE_COLUMNS, "latitude", "longitude", "population"]

# Air: a station needs valid PM2.5 for at least 75% of the hours in the window.
AIR_MIN_COVERAGE = 0.75
IDW_NEIGHBOURS = 4
IDW_POWER = 2
# PM2.5 varies by only ~2 µg/m3 within a county such as Taichung, so min-max would exaggerate it. Use an absolute
# scale instead: WHO 2021 annual guideline (5) = 100, WHO interim target 1 (35) = 0.
PM25_BEST, PM25_WORST = 5.0, 35.0
# Transport: bus service density carries most of the weight; few districts have rail stations.
BUS_WEIGHT, RAIL_WEIGHT = 0.7, 0.3

# 健保特約類別: 1 醫學中心, 2 區域醫院, 3 地區醫院, 4 診所 (5 藥局 and others are excluded)
MEDICAL_CONTRACT_TYPES = {"1", "2", "3", "4"}

METHODS = {
    "facility_score": "每平方公里的五大超商（含全聯）門市數，取 log(1+x) 後以同一縣市的鄉鎮市區做 min-max 轉為 0–100。",
    "public_service_score": "每萬人的健保特約醫院與診所數，以同一縣市的鄉鎮市區做 min-max 轉為 0–100。",
    "risk_score": (
        "兩項各占一半，皆在同一縣市內比較：土石流潛勢溪流條數取 log(1+x) 後 min-max；"
        "每千人年化交通事故件數（A1＋A2）min-max。分數越高風險越高。"
    ),
    "air_quality_score": (
        "各測站 12 個月 PM2.5 小時值平均（有效時數須達 75%），以區中心點對最近 4 站做反距離平方加權，"
        "再以絕對標準轉為 0–100：5 µg/m³（WHO 年均建議值）為 100 分，35 µg/m³（WHO 第一階段過渡目標）為 0 分，線性內插。"
    ),
    "transport_score": (
        "皆在同一縣市內比較：每平方公里公車站位×路線數取 log(1+x) 後 min-max 占 70%；"
        "區內臺鐵、高鐵、捷運車站數取 log(1+x) 後 min-max 占 30%。"
    ),
}


def min_max(series: pd.Series, *, log: bool = False, reverse: bool = False) -> pd.Series:
    values = series.astype(float).map(math.log1p) if log else series.astype(float)
    span = values.max() - values.min()
    scaled = (values - values.min()) / span * 100 if span else pd.Series(50.0, index=series.index)
    return (100 - scaled if reverse else scaled).round(2)


def pm25_score(pm25: pd.Series) -> pd.Series:
    return ((PM25_WORST - pm25) / (PM25_WORST - PM25_BEST) * 100).clip(0, 100).round(2)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def station_pm25(hourly: pd.DataFrame) -> pd.DataFrame:
    """Mean PM2.5 and hour coverage per station; invalid readings (x, #, *, blank) are dropped."""
    value_columns = [c for c in hourly.columns if c.startswith("monitorvalue")]
    values = hourly[value_columns].apply(pd.to_numeric, errors="coerce")
    values = values.where(values >= 0)
    dates = pd.to_datetime(hourly["monitordate"])
    hours = ((dates.max() - dates.min()).days + 1) * 24
    grouped = values.assign(site=hourly["sitename"].values).groupby("site")
    total = grouped.sum().sum(axis=1)
    count = grouped.count().sum(axis=1)
    return pd.DataFrame({"pm25": (total / count).round(3), "coverage": (count / hours).round(4)})


def idw(lat: float, lon: float, stations: pd.DataFrame, value: str) -> float:
    distances = stations.apply(lambda r: haversine_km(lat, lon, r["lat"], r["lon"]), axis=1)
    nearest = distances.nsmallest(IDW_NEIGHBOURS)
    if nearest.iloc[0] < 0.01:
        return float(stations.loc[nearest.index[0], value])
    weights = 1 / nearest**IDW_POWER
    return float((stations.loc[nearest.index, value] * weights).sum() / weights.sum())


def _count_by_town(df: pd.DataFrame, towns: pd.Index) -> pd.Series:
    return df.groupby("town_code").size().reindex(towns, fill_value=0)


def min_max_by_county(metrics: pd.DataFrame, column: str, **kwargs) -> pd.Series:
    """min_max within each county, so every county has its own 0-100 range."""
    return metrics.groupby("county")[column].transform(lambda s: min_max(s, **kwargs))


def compute_metrics(raw_dir: Path = RAW_DIR) -> tuple[pd.DataFrame, dict]:
    sources = json.loads((raw_dir / "sources.json").read_text(encoding="utf-8"))
    districts = pd.read_csv(raw_dir / "districts.csv", dtype={"town_code": str}).set_index("town_code")
    index = districts.index

    population = (
        pd.read_csv(raw_dir / "population.csv", dtype={"town_code": str}).groupby("town_code")["people_total"].sum().reindex(index)
    )

    stores = _count_by_town(pd.read_csv(raw_dir / "convenience_stores.csv", dtype=str), index)

    medical = pd.read_csv(raw_dir / "medical_institutions.csv", dtype=str)
    as_of = sources["medical"]["retrieved_at"][:10].replace("-", "")
    end = medical["終止合約或歇業日期"].fillna("")
    active = medical[medical["特約類別"].isin(MEDICAL_CONTRACT_TYPES) & ((end == "") | (end > as_of))]
    medical_count = _count_by_town(active, index)

    debris = _count_by_town(pd.read_csv(raw_dir / "debris_flow_streams.csv", dtype=str), index)

    accidents = pd.read_csv(raw_dir / "traffic_accidents.csv.gz", dtype=str)
    dates = pd.to_datetime(accidents["發生日期"], format="%Y%m%d")
    days = (dates.max() - dates.min()).days + 1
    accident_count = _count_by_town(accidents, index)

    hourly = pd.read_csv(raw_dir / "air_pm25_hourly.csv.gz", dtype=str)
    air_stations = pd.read_csv(raw_dir / "air_stations.csv", dtype=str).set_index("sitename")
    pm25 = station_pm25(hourly).join(air_stations[["twd97lat", "twd97lon"]].astype(float))
    pm25 = pm25[pm25["coverage"] >= AIR_MIN_COVERAGE].rename(columns={"twd97lat": "lat", "twd97lon": "lon"})
    district_pm25 = pd.Series(
        [idw(r.centroid_lat, r.centroid_lon, pm25, "pm25") for r in districts.itertuples()], index=index
    )

    features = read_raw_geojson(raw_dir)["features"]
    transit = pd.read_csv(raw_dir / "transit_stations.csv")
    transit["town_code"] = assign_points(transit["lon"], transit["lat"], features)
    bus = transit[transit["kind"] == "bus"]
    bus_route_stops = bus.groupby("town_code")["routes"].sum().reindex(index, fill_value=0)
    bus_stations = _count_by_town(bus, index)
    rail_stations = _count_by_town(transit[transit["kind"] != "bus"], index)

    metrics = pd.DataFrame(
        {
            "county": districts["county"],
            "district": districts["district"],
            "area_km2": districts["area_km2"],
            "population": population,
            "stores": stores,
            "stores_per_km2": (stores / districts["area_km2"]).round(4),
            "medical_institutions": medical_count,
            "medical_per_10k": (medical_count / population * 10_000).round(4),
            "debris_flow_streams": debris,
            "traffic_accidents": accident_count,
            "accidents_per_1k_per_year": (accident_count / population * 1_000 * 365 / days).round(4),
            "pm25_ugm3": district_pm25.round(3),
            "bus_stations": bus_stations,
            "bus_route_stops": bus_route_stops.astype(int),
            "bus_route_stops_per_km2": (bus_route_stops / districts["area_km2"]).round(4),
            "rail_stations": rail_stations,
            "latitude": districts["centroid_lat"],
            "longitude": districts["centroid_lon"],
        }
    )
    periods = {
        "medical_as_of": as_of,
        "accidents": f"{dates.min():%Y-%m-%d}～{dates.max():%Y-%m-%d}（{days} 天）",
        "air": f"{hourly['monitordate'].min()}～{hourly['monitordate'].max()}",
        "air_stations_used": {name: {"pm25": row.pm25, "coverage": row.coverage} for name, row in pm25.iterrows()},
    }
    return metrics, {"sources": sources, "periods": periods}


def compute_scores(metrics: pd.DataFrame) -> pd.DataFrame:
    risk = (
        min_max_by_county(metrics, "debris_flow_streams", log=True)
        + min_max_by_county(metrics, "accidents_per_1k_per_year")
    ) / 2
    county = metrics["county"].map(display_county)
    scores = pd.DataFrame(
        {
            "region_id": metrics.index,
            "region_name": county + metrics["district"],
            "county": county,
            "air_quality_score": pm25_score(metrics["pm25_ugm3"]),
            "facility_score": min_max_by_county(metrics, "stores_per_km2", log=True),
            "transport_score": (
                BUS_WEIGHT * min_max_by_county(metrics, "bus_route_stops_per_km2", log=True)
                + RAIL_WEIGHT * min_max_by_county(metrics, "rail_stations", log=True)
            ).round(2),
            "public_service_score": min_max_by_county(metrics, "medical_per_10k"),
            "risk_score": risk.round(2),
            "latitude": metrics["latitude"],
            "longitude": metrics["longitude"],
            "population": metrics["population"].astype(int),
        }
    )
    return scores[OUTPUT_COLUMNS].sort_values("region_id").reset_index(drop=True)


# ~30 m; keeps district shapes at city zoom while cutting vertices from ~47k to a few thousand.
MAP_TOLERANCE_DEG = 0.0003


def build_map_geojson(raw_dir: Path = RAW_DIR) -> dict:
    """Simplified boundaries keyed by the app's region name (properties.region_name)."""
    geojson = read_raw_geojson(raw_dir)
    simplified = simplify_geojson(geojson, MAP_TOLERANCE_DEG)
    for feature in simplified["features"]:
        props = feature["properties"]
        county = display_county(props["county"])
        feature["properties"] = {"region_id": props["town_code"], "region_name": county + props["district"], "county": county}
    return simplified


def main() -> None:
    metrics, meta = compute_metrics()
    scores = compute_scores(metrics)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    scores.to_csv(PROCESSED_DIR / "regions.csv", index=False, lineterminator="\n")
    metrics.reset_index().to_csv(
        PROCESSED_DIR / "regions_metrics.csv", index=False, lineterminator="\n"
    )
    (PROCESSED_DIR / "districts.geojson").write_text(
        json.dumps(build_map_geojson(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n"
    )
    missing = [c for c in SCORE_COLUMNS if scores[c].isna().any()]
    meta.update(methods=METHODS, missing_scores=missing)
    (PROCESSED_DIR / "regions_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {len(scores)} regions in {scores['county'].nunique()} counties; missing scores: {missing or 'none'}")


if __name__ == "__main__":
    main()
