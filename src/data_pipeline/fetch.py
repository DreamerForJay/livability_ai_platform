"""Download open data for all 22 counties into data/raw/ (F-01 step 1, nationwide since F-06).

Usage: python -m src.data_pipeline.fetch [--only NAME ...]
Needs network access and ``pyshp`` (see requirements-pipeline.txt).
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

from src.data_pipeline.common import (
    RAW_DIR,
    RAW_GEOJSON,
    TownIndex,
    district_centre,
    match_town,
    normalize_text,
    require_env,
    rings_to_multipolygon,
    town_index,
)

DATA_GOV_API = "https://data.gov.tw/api/v2/rest/dataset/{}"
TIMEOUT = httpx.Timeout(300.0, connect=60.0)

POPULATION_PERIOD = "11511"  # ROC year 115, month 11 (2026-11)
ACCIDENT_YEAR = "115"  # 2026
AIR_START, AIR_END = "2025-12-01", "2026-11-30"  # 12 months of hourly PM2.5
# Industrial and traffic stations measure local sources, not the general living environment.
AIR_EXCLUDED_TYPES = {"工業站", "交通站"}

MOENV_API = "https://data.moenv.gov.tw/api/v2/{}"
TDX_TOKEN_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
TDX_API = "https://tdx.transportdata.tw/api/basic{}"

SOURCES: dict[str, dict[str, str]] = {
    "districts": {
        "title": "鄉鎮市區界線(TWD97經緯度)",
        "publisher": "內政部國土測繪中心",
        "dataset": "https://data.gov.tw/dataset/7441",
        "file": "districts.csv",
    },
    "population": {
        "title": "村里戶數、單一年齡人口（新增區域代碼），API 代碼 ODRP014",
        "publisher": "內政部戶政司",
        "dataset": "https://data.gov.tw/dataset/77132",
        "url": f"https://www.ris.gov.tw/rs-opendata/api/v1/datastore/ODRP014/{POPULATION_PERIOD}",
        "period": "2026-11（民國 115 年 11 月）",
        "file": "population.csv",
    },
    "stores": {
        "title": "全國5大超商資料集",
        "publisher": "經濟部商業發展署",
        "dataset": "https://data.gov.tw/dataset/32086",
        "url": "https://data.gcis.nat.gov.tw/od/file?oid=C054F05C-0A6B-428C-B388-288BDB0618E4",
        "file": "convenience_stores.csv",
    },
    "medical": {
        "title": "健保特約醫療院所名冊",
        "publisher": "衛生福利部中央健康保險署",
        "dataset": "https://data.gov.tw/dataset/168341",
        "url": "https://info.nhi.gov.tw/api/iode0000s01/Dataset?rId=A21030000I-D2100G-001",
        "file": "medical_institutions.csv",
    },
    "debris": {
        "title": "113年度1736條土石流潛勢溪流圖",
        "publisher": "農業部農村發展及水土保持署",
        "dataset": "https://data.gov.tw/dataset/167440",
        "url": "https://data.moa.gov.tw/OpenData/GetOpenDataFile.aspx?id=I88&FileType=SHP&RID=32743",
        "file": "debris_flow_streams.csv",
    },
    "accidents": {
        "title": "即時交通事故資料（A1類、A2類）",
        "publisher": "內政部警政署",
        "dataset": "https://data.gov.tw/dataset/12818 ; https://data.gov.tw/dataset/13139",
        "period": "2026 年（民國 115 年）已公布月份",
        "file": "traffic_accidents.csv.gz",
    },
    "air": {
        "title": "空氣品質監測小時值（一般污染物，每日更新）aqx_p_15；測站基本資料 aqx_p_07",
        "publisher": "環境部",
        "dataset": "https://data.gov.tw/dataset/35131",
        "period": f"{AIR_START}～{AIR_END}",
        "file": "air_pm25_hourly.csv.gz",
    },
    "transit": {
        "title": "公車站位（22 縣市市區公車）、臺鐵車站、高鐵車站、各捷運與輕軌車站",
        "publisher": "交通部 TDX 運輸資料流通服務",
        "dataset": "https://tdx.transportdata.tw/",
        "file": "transit_stations.csv",
    },
}


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": "livability-ai-platform-pipeline"})


def _get(url: str) -> bytes:
    with _client() as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content


def _resources(dataset_id: int) -> list[dict]:
    payload = json.loads(_get(DATA_GOV_API.format(dataset_id)))
    return payload["result"]["distribution"]


def _write_csv(df: pd.DataFrame, name: str) -> Path:
    path = RAW_DIR / name
    df.to_csv(path, index=False, lineterminator="\n")
    return path


def towns() -> TownIndex:
    path = RAW_DIR / SOURCES["districts"]["file"]
    if not path.exists():
        raise SystemExit("Run `--only districts` first: data/raw/districts.csv is missing.")
    df = pd.read_csv(path, dtype=str)
    return town_index(zip(df["county"], df["district"], df["town_code"]))


def _with_town_code(df: pd.DataFrame, address_column: str, meta: dict) -> pd.DataFrame:
    """Add town_code from the address; rows that match no current county + district are dropped."""
    index = towns()
    df = df.assign(town_code=df[address_column].map(lambda a: match_town(a, index)))
    meta.update(unmatched_rows=int(df["town_code"].isna().sum()))
    return df[df["town_code"].notna()]


def fetch_districts(meta: dict) -> pd.DataFrame:
    import shapefile  # pyshp; pipeline-only dependency

    resource = _resources(7441)[0]
    url = resource["resourceDownloadUrl"]
    archive = zipfile.ZipFile(io.BytesIO(_get(url)))
    stem = next(n[:-4] for n in archive.namelist() if n.upper().startswith("TOWN_MOI") and n.endswith(".shp"))
    reader = shapefile.Reader(
        shp=io.BytesIO(archive.read(stem + ".shp")),
        shx=io.BytesIO(archive.read(stem + ".shx")),
        dbf=io.BytesIO(archive.read(stem + ".dbf")),
        encoding="utf-8",
    )
    rows, features = [], []
    for shape_record in reader.iterShapeRecords():
        record = shape_record.record
        points = shape_record.shape.points
        parts = list(shape_record.shape.parts) + [len(points)]
        rings = [points[a:b] for a, b in zip(parts, parts[1:])]
        area, lon, lat = district_centre(rings)
        features.append(
            {
                "type": "Feature",
                "properties": {"town_code": record["TOWNCODE"], "county": record["COUNTYNAME"], "district": record["TOWNNAME"]},
                "geometry": {"type": "MultiPolygon", "coordinates": rings_to_multipolygon(rings)},
            }
        )
        rows.append(
            {
                "town_code": record["TOWNCODE"],
                "county": record["COUNTYNAME"],
                "district": record["TOWNNAME"],
                "district_en": record["TOWNENG"],
                "area_km2": round(area, 3),
                "centroid_lat": round(lat, 5),
                "centroid_lon": round(lon, 5),
            }
        )
    features.sort(key=lambda f: f["properties"]["town_code"])
    geojson = {"type": "FeatureCollection", "features": features}
    # Nationwide boundaries are ~26 MB as text; gzip (mtime 0, so identical input gives identical bytes).
    text = json.dumps(geojson, ensure_ascii=False, separators=(",", ":")) + "\n"
    (RAW_DIR / RAW_GEOJSON).write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
    meta.update(url=url, version=stem, geojson=RAW_GEOJSON)
    return pd.DataFrame(rows).sort_values("town_code")


def fetch_population(meta: dict) -> pd.DataFrame:
    base = SOURCES["population"]["url"]
    frames, page, total = [], 1, 1
    while page <= total:
        payload = json.loads(_get(f"{base}?page={page}"))
        total = int(payload["totalPage"])
        frames.append(pd.DataFrame(payload["responseData"]))
        page += 1
    df = pd.concat(frames)
    # district_code is the 8-digit town code plus a 3-digit village number
    df = df.assign(town_code=df["district_code"].str[:8])
    return df[["statistic_yyymm", "town_code", "site_id", "village", "household_no", "people_total"]].sort_values(["town_code", "village"])


def fetch_stores(meta: dict) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(_get(SOURCES["stores"]["url"])), dtype=str, encoding="utf-8-sig")
    # 01 = 核准設立 (operating); 03/06 = 廢止 etc.
    df = _with_town_code(df[df["分公司狀態"] == "01"], "分公司地址", meta)
    return df[["公司名稱", "分公司統一編號", "分公司名稱", "分公司地址", "town_code"]].sort_values("分公司統一編號")


def fetch_medical(meta: dict) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(_get(SOURCES["medical"]["url"])), dtype=str, encoding="utf-8-sig")
    df = _with_town_code(df, "機構地址", meta)
    columns = ["醫事機構代碼", "醫事機構名稱", "權屬別名稱", "特約類別", "醫事機構種類", "機構地址", "終止合約或歇業日期", "town_code"]
    return df[columns].sort_values("醫事機構代碼")


def fetch_debris(meta: dict) -> pd.DataFrame:
    import shapefile

    archive = zipfile.ZipFile(io.BytesIO(_get(SOURCES["debris"]["url"])))
    stem = next(n[:-4] for n in archive.namelist() if n.endswith(".shp"))
    reader = shapefile.Reader(
        shp=io.BytesIO(archive.read(stem + ".shp")),
        shx=io.BytesIO(archive.read(stem + ".shx")),
        dbf=io.BytesIO(archive.read(stem + ".dbf")),
        encoding="utf-8",
    )
    index = towns()
    rows = [
        {
            "debris_no": r["Debrisno"],
            "town_code": match_town(normalize_text(r["County01"]) + normalize_text(r["Town01"]), index),
            "county": r["County01"],
            "district": r["Town01"],
            "village": r["Vill01"],
            "risk": r["Risk"],
            "households": r["TRes_Class"],
        }
        for r in reader.records()
    ]
    df = pd.DataFrame(rows)
    meta.update(version=stem, unmatched_rows=int(df["town_code"].isna().sum()))
    return df[df["town_code"].notna()].sort_values("debris_no")


ACCIDENT_COLUMNS = ["發生日期", "發生時間", "事故類別名稱", "發生地點", "當事者順位"]


def _accident_rows(csv_bytes: bytes, index: TownIndex) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(csv_bytes), dtype=str, encoding="utf-8-sig", usecols=ACCIDENT_COLUMNS)
    df = df[df["當事者順位"] == "1"]  # one row per accident
    df = df.assign(town_code=df["發生地點"].map(lambda a: match_town(a, index)))
    # Nationwide data is large: keep only what build needs (date and town); the address text and
    # coordinates are dropped to keep data/raw small.
    return df[df["town_code"].notna()][["發生日期", "發生時間", "事故類別名稱", "town_code"]]


def fetch_accidents(meta: dict) -> pd.DataFrame:
    index = towns()
    frames, files = [], []
    for resource in _resources(12818):  # A1, current year, one CSV
        if resource["resourceFormat"].upper() == "CSV":
            frames.append(_accident_rows(_get(resource["resourceDownloadUrl"]), index))
            files.append(resource["resourceDescription"])
    a2 = sorted(
        (r for r in _resources(13139) if r["resourceDescription"].startswith(f"{ACCIDENT_YEAR}_NPA_TMA2_")),
        key=lambda r: r["resourceDescription"],
    )
    for resource in a2:
        archive = zipfile.ZipFile(io.BytesIO(_get(resource["resourceDownloadUrl"])))
        name = next(n for n in archive.namelist() if n.startswith("NPA_TMA2"))
        frames.append(_accident_rows(archive.read(name), index))
        files.append(resource["resourceDescription"])
        print(f"  {resource['resourceDescription']}: {len(frames[-1])} rows")
    df = pd.concat(frames)
    df = df[df["發生日期"].str.startswith(str(int(ACCIDENT_YEAR) + 1911))]
    meta.update(files=files, date_range=f"{df['發生日期'].min()}-{df['發生日期'].max()}")
    return df.sort_values(["發生日期", "發生時間", "town_code"])


def _moenv(dataset: str, **params) -> list[dict]:
    key = require_env("MOENV_API_KEY")
    with _client() as client:
        response = client.get(MOENV_API.format(dataset), params={"api_key": key, "format": "json", **params})
        response.raise_for_status()
        return response.json()


def fetch_air(meta: dict) -> pd.DataFrame:
    stations = pd.DataFrame(_moenv("aqx_p_07", limit=1000))
    stations = stations[~stations["sitetype"].isin(AIR_EXCLUDED_TYPES)]
    stations = stations[["siteid", "sitename", "county", "township", "sitetype", "twd97lat", "twd97lon"]]
    _write_csv(stations.sort_values("siteid", key=lambda c: c.astype(int)), "air_stations.csv")
    frames = []
    for name in stations["sitename"]:
        # newest first; 1000 daily rows cover more than the 12-month window
        rows = _moenv("aqx_p_15", limit=1000, sort="monitordate desc", filters=f"itemengname,EQ,PM2.5|sitename,EQ,{name}")
        df = pd.DataFrame(rows)
        df["monitordate"] = df["monitordate"].str.strip()
        df = df[(df["monitordate"] >= AIR_START) & (df["monitordate"] <= AIR_END)]
        frames.append(df)
        print(f"  {name}: {len(df)} days")
    hourly = [f"monitorvalue{h:02d}" for h in range(24)]
    df = pd.concat(frames)[["siteid", "sitename", "monitordate", *hourly]]
    meta.update(stations_file="air_stations.csv", stations=len(stations))
    return df.sort_values(["sitename", "monitordate"])


def _tdx(path: str, token: str, **params) -> object:
    """GET a TDX endpoint. The free tier allows 5 calls a minute: on 429, wait for the reset it reports."""
    with _client() as client:
        for _ in range(5):
            response = client.get(TDX_API.format(path), params={"$format": "JSON", **params}, headers={"authorization": f"Bearer {token}"})
            if response.status_code != 429:
                break
            time.sleep(int(response.headers.get("ratelimit-reset", 60)) + 1)
        response.raise_for_status()
        return response.json()


# TDX city codes for city bus data. TDX has none for 連江縣 (LienchiangCounty is rejected with 400),
# so its districts score on rail only, i.e. all of them are equal in transport.
TDX_BUS_CITIES = (
    "Taipei", "NewTaipei", "Taoyuan", "Taichung", "Tainan", "Kaohsiung", "Keelung", "Hsinchu", "Chiayi",
    "HsinchuCounty", "MiaoliCounty", "ChanghuaCounty", "NantouCounty", "YunlinCounty", "ChiayiCounty",
    "PingtungCounty", "YilanCounty", "HualienCounty", "TaitungCounty", "PenghuCounty", "KinmenCounty",
)
# Metro and light rail operators on TDX (the Maokong gondola TRTCMG is not counted as rail).
TDX_METRO_OPERATORS = ("TRTC", "NTMC", "TYMC", "TMRT", "KRTC", "KLRT", "NTDLRT", "NTALRT")


def fetch_transit(meta: dict) -> pd.DataFrame:
    with _client() as client:
        response = client.post(
            TDX_TOKEN_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": require_env("TDX_CLIENT_ID"),
                "client_secret": require_env("TDX_CLIENT_SECRET"),
            },
        )
        response.raise_for_status()
        token = response.json()["access_token"]
    rows = []
    for city in TDX_BUS_CITIES:
        stations = _tdx(f"/v2/Bus/Station/City/{city}", token)
        for station in stations:
            position = station["StationPosition"]
            rows.append(
                {
                    "kind": "bus",
                    "uid": station["StationUID"],
                    "name": station["StationName"]["Zh_tw"],
                    "lon": position["PositionLon"],
                    "lat": position["PositionLat"],
                    "routes": len({stop["RouteUID"] for stop in station.get("Stops", [])}),
                }
            )
        print(f"  bus {city}: {len(stations)} stations")
    rail = [
        ("tra", _tdx("/v3/Rail/TRA/Station", token)["Stations"]),
        ("thsr", _tdx("/v2/Rail/THSR/Station", token)),
    ]
    for operator in TDX_METRO_OPERATORS:
        rail.append((operator.lower(), _tdx(f"/v2/Rail/Metro/Station/{operator}", token)))
    for kind, stations in rail:
        for station in stations:
            position = station["StationPosition"]
            rows.append(
                {
                    "kind": kind,
                    "uid": station["StationUID"],
                    "name": station["StationName"]["Zh_tw"],
                    "lon": position["PositionLon"],
                    "lat": position["PositionLat"],
                    "routes": "",
                }
            )
    df = pd.DataFrame(rows)
    meta.update(counts=df["kind"].value_counts().to_dict(), bus_missing=["連江縣（TDX 無市區公車資料）"])
    return df.sort_values(["kind", "uid"])


FETCHERS = {
    "districts": fetch_districts,
    "population": fetch_population,
    "stores": fetch_stores,
    "medical": fetch_medical,
    "debris": fetch_debris,
    "accidents": fetch_accidents,
    "air": fetch_air,
    "transit": fetch_transit,
}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=list(FETCHERS), help="fetch only these sources")
    args = parser.parse_args(argv)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    sources_path = RAW_DIR / "sources.json"
    for name in args.only or list(FETCHERS):
        print(f"fetching {name} ...")
        meta = {k: v for k, v in SOURCES[name].items()}
        df = FETCHERS[name](meta)
        _write_csv(df, SOURCES[name]["file"])
        meta.update(rows=len(df), retrieved_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        # Save after every source, so a failure later in the run leaves correct metadata behind.
        sources = json.loads(sources_path.read_text(encoding="utf-8")) if sources_path.exists() else {}
        sources[name] = meta
        sources_path.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"  {SOURCES[name]['file']}: {len(df)} rows")


if __name__ == "__main__":
    main()
