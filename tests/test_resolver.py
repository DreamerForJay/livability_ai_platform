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
