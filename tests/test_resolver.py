import pytest
import pandas as pd

import src.resolver
from src.resolver import locate_address, resolve_address, suggested_queries


def test_resolve_address_matches_district():
    df = pd.DataFrame([{"region_name": "台中市西屯區"}, {"region_name": "台中市北區"}])
    match = resolve_address("台中市西屯區福星路", df)
    assert match is not None
    assert match.region_name == "台中市西屯區"


def test_resolve_address_returns_none_for_unknown():
    df = pd.DataFrame([{"region_name": "台中市西屯區"}])
    match = resolve_address("未知地址", df)
    assert match is None


def test_resolve_address_matches_alias():
    df = pd.DataFrame([{"region_name": "台中市西屯區"}])
    match = resolve_address("逢甲夜市", df)
    assert match is not None
    assert match.region_name == "台中市西屯區"
    assert match.matched_by == "地標別名：逢甲夜市"


def test_resolve_address_ignores_alias_for_region_not_in_data():
    # 逢甲夜市 maps to 台中市西屯區; if that region is absent the UI used to crash (T-01).
    df = pd.DataFrame([{"region_name": "台中市北區"}])
    assert resolve_address("逢甲夜市", df) is None


def _taichung_df():
    districts = [
        "中", "東", "南", "西", "北", "西屯", "南屯", "北屯", "豐原", "東勢", "大甲", "清水", "沙鹿", "梧棲",
        "后里", "神岡", "潭子", "大雅", "新社", "石岡", "外埔", "大安", "烏日", "大肚", "龍井", "霧峰",
        "太平", "大里", "和平",
    ]
    return pd.DataFrame([{"region_name": f"台中市{name}區"} for name in districts])


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("西屯", "台中市西屯區"),
        ("北屯", "台中市北屯區"),
        ("  大里 ", "台中市大里區"),
        ("西屯 福星路", "台中市西屯區"),
        ("臺中市西屯區", "台中市西屯區"),
        ("臺中市北區", "台中市北區"),
        ("台中市北屯區", "台中市北屯區"),
        ("台中市南屯區", "台中市南屯區"),
        ("台中市中區", "台中市中區"),
        ("北區", "台中市北區"),
        ("台中市大里區，近太平區", "台中市大里區"),
    ],
)
def test_resolve_address_short_names_and_variants(query, expected):
    match = resolve_address(query, _taichung_df())
    assert match is not None
    assert match.region_name == expected


def test_resolve_address_short_name_label():
    match = resolve_address("西屯", _taichung_df())
    assert match.matched_by == "行政區簡稱"
    assert match.query == "西屯"


@pytest.mark.parametrize("query", ["中", "西", "北", "東", "南", "大雅路", "太平路100號", "西屯路二段"])
def test_resolve_address_does_not_guess_ambiguous_names(query):
    assert resolve_address(query, _taichung_df()) is None


def test_resolve_address_alias_before_short_name():
    match = resolve_address("北屯好市多", _taichung_df())
    assert match.matched_by == "地標別名：北屯好市多"


def _national_df():
    names = [
        "台中市西屯區", "台中市大安區", "台中市東區", "台中市北區", "台中市中區",
        "台北市大安區", "台北市中正區", "基隆市中正區", "新竹市東區", "新竹市北區",
        "新竹縣竹北市", "台東縣臺東市", "台南市中西區", "雲林縣臺西鄉",
    ]
    return pd.DataFrame({"region_name": names})


@pytest.mark.parametrize(
    ("query", "county", "expected"),
    [
        ("台北市大安區", "台中市", "台北市大安區"),  # county in the query wins
        ("臺北市大安區復興南路", None, "台北市大安區"),
        ("大安區", "台中市", "台中市大安區"),  # selected county first
        ("大安區", "台北市", "台北市大安區"),
        ("竹北", "台中市", "新竹縣竹北市"),  # short name with 市 suffix, found nationwide
        ("竹北市光明六路", "台中市", "新竹縣竹北市"),
        ("台東市", "台中市", "台東縣臺東市"),  # official names keep 臺
        ("台東縣臺東市", "台中市", "台東縣臺東市"),
        ("台西", "台中市", "雲林縣臺西鄉"),
        ("新竹市東區", "台中市", "新竹市東區"),
        ("中西區", "台中市", "台南市中西區"),
        ("逢甲夜市", "台北市", "台中市西屯區"),
    ],
)
def test_resolve_address_across_counties(query, county, expected):
    match = resolve_address(query, _national_df(), county)
    assert match is not None
    assert match.region_name == expected


@pytest.mark.parametrize(
    ("query", "county"),
    [
        ("中正區", "台中市"),  # in 台北市 and 基隆市: ambiguous outside those counties
        ("東區", "台北市"),  # in 台中市 and 新竹市
        ("台北市西屯區", "台中市"),  # the query names a county that has no such district
        ("逢甲夜市", None),  # alias exists, but only when its region is in the data
    ],
)
def test_resolve_address_does_not_guess_across_counties(query, county):
    df = _national_df()
    if query == "逢甲夜市":
        df = df[df["region_name"] != "台中市西屯區"]
    assert resolve_address(query, df, county) is None


def test_suggested_queries_for_other_counties_use_their_districts():
    names = ["台北市大安區", "台北市中正區", "台北市信義區", "台北市士林區", "台北市北投區"]
    assert suggested_queries("台北市", names) == ["台北市大安區", "台北市中正區", "台北市信義區", "士林", "北投"]
    assert suggested_queries("台中市", names)[0] == "逢甲夜市"


TWO_DISTRICTS = pd.DataFrame([{"region_name": "台中市西屯區"}, {"region_name": "台中市北區"}])


def test_locate_address_prefers_local_match(monkeypatch):
    def fail(query):
        raise AssertionError("local matches must not be geocoded")

    monkeypatch.setattr(src.resolver, "geocode_region", fail)
    match = locate_address("台中市西屯區福星路", TWO_DISTRICTS)
    assert match.region_name == "台中市西屯區"
    assert match.latitude is None and match.longitude is None


def test_locate_address_falls_back_to_geocoding(monkeypatch):
    found = {"region_name": "台中市北區", "display_name": "中友百貨, 北區, 臺中市", "latitude": 24.15, "longitude": 120.68}
    monkeypatch.setattr(src.resolver, "geocode_region", lambda query: found)
    match = locate_address(" 中友百貨 ", TWO_DISTRICTS)
    assert match.query == "中友百貨"
    assert match.region_name == "台中市北區"
    assert match.confidence == "中"
    assert match.matched_by == "地址定位：中友百貨, 北區, 臺中市"
    assert (match.latitude, match.longitude) == (24.15, 120.68)


@pytest.mark.parametrize(
    "found", [None, {"region_name": "台北市信義區", "display_name": "台北101", "latitude": 25.03, "longitude": 121.56}]
)
def test_locate_address_without_usable_geocoding_result(monkeypatch, found):
    monkeypatch.setattr(src.resolver, "geocode_region", lambda query: found)
    assert locate_address("中友百貨", TWO_DISTRICTS) is None


def test_locate_address_is_resolve_address_with_local_provider():
    assert locate_address("中友百貨", TWO_DISTRICTS) is None


# A county name contains the short name of its same-name city (彰化縣 -> 彰化市), so a query that
# names the county used to resolve to that city whatever followed: 彰化縣新興國小 (in 鹿港鎮) -> 彰化市.
SAME_NAME_CITIES = pd.DataFrame(
    {
        "region_name": [
            "彰化縣彰化市", "彰化縣鹿港鎮", "彰化縣和美鎮", "苗栗縣苗栗市", "苗栗縣頭份市",
            "南投縣南投市", "南投縣魚池鄉", "台東縣臺東市", "台東縣池上鄉", "高雄市新興區",
        ]
    }
)


@pytest.mark.parametrize(
    "query",
    ["彰化縣新興國小", "彰化縣", "南投縣日月潭", "台東縣伯朗大道", "苗栗縣政府"],
)
def test_county_name_alone_does_not_pick_its_same_name_city(query):
    assert resolve_address(query, SAME_NAME_CITIES, "台中市") is None


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("彰化縣鹿港鎮新興國小", "彰化縣鹿港鎮"),
        ("彰化縣鹿港老街", "彰化縣鹿港鎮"),  # short name after the county
        ("苗栗縣頭份國中", "苗栗縣頭份市"),  # used to be 苗栗市: 苗栗 came before 頭份
        ("台東縣池上便當", "台東縣池上鄉"),
        ("彰化縣彰化市中山路", "彰化縣彰化市"),  # the city itself still resolves
        ("彰化市", "彰化縣彰化市"),
        ("南投縣南投市", "南投縣南投市"),
        ("台東縣臺東市", "台東縣臺東市"),
    ],
)
def test_county_in_query_then_district(query, expected):
    match = resolve_address(query, SAME_NAME_CITIES, "台中市")
    assert match is not None
    assert match.region_name == expected


def test_county_school_falls_through_to_geocoding(monkeypatch):
    found = {
        "region_name": "彰化縣鹿港鎮",
        "display_name": "新興國小, 85, 某旦巷, 施厝寮, 詔安里, 鹿港鎮, 彰化縣, 505023, 臺灣",
        "latitude": 24.0721,
        "longitude": 120.4570,
    }
    monkeypatch.setattr(src.resolver, "geocode_region", lambda query: found)
    match = locate_address("彰化縣新興國小", SAME_NAME_CITIES, "彰化縣")
    assert match.region_name == "彰化縣鹿港鎮"
    assert match.matched_by.startswith("地址定位：新興國小")
