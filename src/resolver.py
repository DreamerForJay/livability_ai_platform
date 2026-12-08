from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class AddressMatch:
    query: str
    region_name: str
    confidence: str
    matched_by: str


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


CITY_PREFIX = "台中市"

# A short district name followed by one of these is a road or street name, not the district
# (e.g. 大雅路 is in 北區, 太平路 is in 東區), so it must not resolve to that district.
ROAD_SUFFIXES = ("路", "街", "大道", "巷", "弄", "橋")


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


def resolve_address(query: str, df: pd.DataFrame) -> AddressMatch | None:
    cleaned = query.strip()
    text = normalize_query(query)
    if not text:
        return None

    region_names = df["region_name"].tolist()
    districts = {name.removeprefix(CITY_PREFIX): name for name in region_names}

    full_names = {**{name: name for name in region_names}, **districts}
    region_name = _first_match(text, full_names)
    if region_name:
        return AddressMatch(cleaned, region_name, "高", "行政區關鍵字")

    for alias, alias_region in ADDRESS_ALIASES.items():
        # Skip aliases whose region is missing from the data, so callers never get an unknown region.
        if alias in text and alias_region in region_names:
            return AddressMatch(cleaned, alias_region, "中", f"地標別名：{alias}")

    # Single-character short names (中、東、南、西、北) are too ambiguous to match.
    short_names = {
        district.removesuffix("區"): name
        for district, name in districts.items()
        if len(district.removesuffix("區")) >= 2
    }
    region_name = _first_match(text, short_names, skip_road_names=True)
    if region_name:
        return AddressMatch(cleaned, region_name, "中", "行政區簡稱")

    return None


def suggested_queries() -> list[str]:
    return [
        "逢甲夜市",
        "草悟道",
        "台中火車站",
        "文心森林公園",
        "台中市西屯區",
    ]
