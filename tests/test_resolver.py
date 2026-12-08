import pytest
import pandas as pd

from src.resolver import resolve_address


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
