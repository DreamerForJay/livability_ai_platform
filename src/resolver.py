from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pandas as pd

from src.geocoding import geocode_region


@dataclass(frozen=True)
class AddressMatch:
    query: str
    region_name: str
    confidence: str
    matched_by: str
    # The geocoded point, when the match came from the geocoding provider; None otherwise.
    latitude: float | None = None
    longitude: float | None = None


ADDRESS_ALIASES = {
    "逢甲夜市": "台中市西屯區",
    "台中國家歌劇院": "台中市西屯區",
    "台中榮總": "台中市西屯區",
    "秋紅谷": "台中市西屯區",
    "中國醫藥大學": "台中市北區",
    "一中街": "台中市北區",
    "台中公園": "台中市中區",
    "台中火車站": "台中市東區",
    "大慶車站": "台中市南區",
    "文心森林公園": "台中市南屯區",
    "北屯好市多": "台中市北屯區",
    "草悟道": "台中市西區",
    "勤美": "台中市西區",
    "東海大學": "台中市西屯區",
    "中興大學": "台中市南區",
    "大坑": "台中市北屯區",
    "彩虹眷村": "台中市南屯區",
    "高鐵台中站": "台中市烏日區",
    "高美濕地": "台中市清水區",
    "大甲鎮瀾宮": "台中市大甲區",
    "麗寶樂園": "台中市后里區",
    "新社花海": "台中市新社區",
    "東勢林場": "台中市東勢區",
    "霧峰林家": "台中市霧峰區",
    "谷關": "台中市和平區",
}


# A short district name followed by one of these is a road or street name, not the district
# (e.g. 大雅路 is in 北區, 太平路 is in 東區), so it must not resolve to that district.
ROAD_SUFFIXES = ("路", "街", "大道", "巷", "弄", "橋")
DISTRICT_SUFFIXES = ("區", "鄉", "鎮", "市")


def county_of(region_name: str) -> str:
    """County names are always 3 characters: 台中市西屯區 -> 台中市."""
    return region_name[:3]


def normalize_query(query: str) -> str:
    text = unicodedata.normalize("NFKC", query or "")
    text = re.sub(r"\s+", "", text)
    return text.replace("臺", "台")


def _first_match(text: str, candidates: dict[str, str], skip_road_names: bool = False) -> str | None:
    """Return the region whose keyword occurs earliest in text (longest keyword wins ties)."""
    best: tuple[int, int, str] | None = None
    for keyword, region_name in candidates.items():
        start = text.find(keyword)
        while start != -1:
            end = start + len(keyword)
            if not (skip_road_names and text.startswith(ROAD_SUFFIXES, end)):
                key = (start, -len(keyword), region_name)
                if best is None or key < best:
                    best = key
                break
            start = text.find(keyword, start + 1)
    return best[2] if best else None


def _unique(pairs: list[tuple[str, str]]) -> dict[str, str]:
    """keyword -> region, dropping keywords shared by several regions (東區 is in 4 counties)."""
    seen: dict[str, set[str]] = {}
    for keyword, region in pairs:
        seen.setdefault(keyword, set()).add(region)
    return {keyword: regions.pop() for keyword, regions in seen.items() if len(regions) == 1}


def _full_names(regions: list[str]) -> dict[str, str]:
    # Keywords are normalized like the query: district names keep the official 臺 (台東縣臺東市).
    pairs = [(normalize_query(name), name) for name in regions] + [(normalize_query(name[3:]), name) for name in regions]
    return _unique(pairs)


def _short_names(regions: list[str]) -> dict[str, str]:
    # Single-character short names (中、東、南、西、北) are too ambiguous to match.
    pairs = [
        (normalize_query(name[3:-1]), name)
        for name in regions
        if name.endswith(DISTRICT_SUFFIXES) and len(name[3:-1]) >= 2
    ]
    return _unique(pairs)


def resolve_address(query: str, df: pd.DataFrame, county: str | None = None) -> AddressMatch | None:
    """Map a query to a region in df.

    df may hold one county or all of them (F-06). A county named in the query wins; otherwise
    ``county`` (the one the user is looking at) is searched first, then landmark aliases, then
    the whole of df, where a district name must be unique to count (大安區 is in two counties).
    """
    cleaned = query.strip()
    text = normalize_query(query)
    if not text:
        return None

    region_names = df["region_name"].tolist()
    counties = {county_of(name) for name in region_names}
    mentioned = _first_match(text, {normalize_query(name): name for name in counties})
    scope = mentioned or county
    scoped = [name for name in region_names if county_of(name) == scope] if scope else region_names
    if mentioned:
        # Match districts only in the rest of the query: a county name contains the short name of its
        # same-name city (彰化縣 -> 彰化市, 苗栗縣 -> 苗栗市), so 彰化縣新興國小 resolved to 彰化市 and
        # was never geocoded (it is in 鹿港鎮). 彰化縣彰化市 still matches through 彰化市.
        text = text.replace(normalize_query(mentioned), "", 1)

    region_name = _first_match(text, _full_names(scoped))
    if region_name:
        return AddressMatch(cleaned, region_name, "高", "行政區關鍵字")

    for alias, alias_region in ADDRESS_ALIASES.items():
        # Skip aliases whose region is missing from the data, so callers never get an unknown region.
        if normalize_query(alias) in text and alias_region in region_names and (not mentioned or county_of(alias_region) == mentioned):
            return AddressMatch(cleaned, alias_region, "中", f"地標別名：{alias}")

    region_name = _first_match(text, _short_names(scoped), skip_road_names=True)
    if region_name:
        return AddressMatch(cleaned, region_name, "中", "行政區簡稱")

    if scope and not mentioned:
        # Not in the selected county: try every county, e.g. 竹北 while looking at 台中市.
        region_name = _first_match(text, _full_names(region_names))
        if region_name:
            return AddressMatch(cleaned, region_name, "高", "行政區關鍵字")
        region_name = _first_match(text, _short_names(region_names), skip_road_names=True)
        if region_name:
            return AddressMatch(cleaned, region_name, "中", "行政區簡稱")

    return None



def locate_address(query: str, df: pd.DataFrame, county: str | None = None) -> AddressMatch | None:
    """resolve_address, then the geocoding provider for addresses and places it cannot match (F-03).

    With GEOCODING_PROVIDER=local (the default) this is exactly resolve_address.
    """
    match = resolve_address(query, df, county)
    if match or not normalize_query(query):
        return match
    found = geocode_region(query.strip())
    if not found or found["region_name"] not in set(df["region_name"]):
        return None
    return AddressMatch(
        query.strip(),
        str(found["region_name"]),
        "中",
        f"地址定位：{found['display_name']}",
        float(found["latitude"]),
        float(found["longitude"]),
    )

TAICHUNG_SUGGESTIONS = ["逢甲夜市", "草悟道", "台中火車站", "文心森林公園", "台中市西屯區"]


def suggested_queries(county: str = "台中市", region_names: list[str] | None = None) -> list[str]:
    """Example queries for the search box; landmark aliases only exist for 台中市."""
    if county == "台中市" or not region_names:
        return TAICHUNG_SUGGESTIONS
    names = [name for name in region_names if county_of(name) == county]
    return names[:3] + [name[3:-1] for name in names[3:5] if len(name[3:-1]) >= 2]
