import json
import re

import pytest
from streamlit.testing.v1 import AppTest

# A markdown element that only opens or closes a <div> renders as an empty box (B-06).
UNBALANCED_DIV = re.compile(r"^\s*(<div[^>]*>|</div>)\s*$")


@pytest.fixture(scope="module")
def app():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    assert not at.exception
    return at


def test_no_markdown_with_only_div_tag(app):
    offenders = [m.value for m in app.markdown if UNBALANCED_DIV.match(m.value)]
    assert offenders == []


def _keyed_blocks(node, found):
    block_id = getattr(getattr(node, "proto", None), "id", "")
    if block_id:
        found[block_id] = node
    for child in getattr(node, "children", {}).values():
        _keyed_blocks(child, found)
    return found


@pytest.mark.parametrize("key", ["search-shell", "card-location", "card-decision", "card-region-analysis"])
def test_cards_are_containers_with_content(app, key):
    blocks = _keyed_blocks(app._tree, {})
    matches = [node for block_id, node in blocks.items() if block_id.endswith(f"-{key}")]
    assert len(matches) == 1
    assert matches[0].children, f"{key} container is empty"


RAW_COLUMN = re.compile(r"\b(region_name|population|metric|score|[a-z]+(?:_[a-z]+)*_score)\b")


def test_ranking_table_uses_chinese_headers(app):
    columns = list(app.dataframe[0].value.columns)
    assert columns[0] == "區域"
    assert not [c for c in columns if RAW_COLUMN.search(c)]


def _chart_texts(spec):
    layout = spec["layout"]
    yield layout.get("coloraxis", {}).get("colorbar", {}).get("title", {}).get("text") or ""
    yield layout.get("legend", {}).get("title", {}).get("text") or ""
    for trace in spec["data"]:
        yield trace.get("hovertemplate") or ""


def test_charts_use_chinese_labels(app):
    charts = [json.loads(chart.proto.spec) for chart in app.get("plotly_chart")]
    assert charts
    texts = [text for spec in charts for text in _chart_texts(spec)]
    assert "綜合宜居分數" in texts  # map colour bar
    assert "區域" in texts  # radar chart legend
    assert not [text for text in texts if RAW_COLUMN.search(text.replace("%{", "{"))]


def test_sidebar_warns_when_all_weights_are_zero():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    for slider in at.sidebar.slider:
        slider.set_value(0.0)
    at.run()
    assert not at.exception
    warnings = [warning.value for warning in at.sidebar.warning]
    assert any("所有權重都是 0" in warning for warning in warnings)
    assert not [warning for warning in warnings if "不等於 1" in warning]


def test_sidebar_weight_total_is_chinese(app):
    captions = [caption.value for caption in app.sidebar.caption]
    assert any(caption.startswith("權重總和") for caption in captions)
    assert not [caption for caption in captions if "Total weight" in caption]


def _injected_css(app):
    styles = [m.value for m in app.markdown if "<style>" in m.value]
    assert len(styles) == 1
    return styles[0]


def test_dark_surfaces_force_white_text(app):
    # B-05: `.stApp div/span/h1` gives every element the theme text colour, which made
    # text on the fixed dark hero / result card / buttons unreadable in light mode.
    css = _injected_css(app)
    rule = css.split(".stApp .hero, .stApp .hero *", 1)[1].split("}", 1)[0]
    for selector in (".stApp .result-hero *", ".stApp .stDownloadButton button *"):
        assert selector in rule
    assert "color: #ffffff !important" in rule


def test_section_nav_background_follows_color_scheme(app):
    css = _injected_css(app)
    dark_block = css.split("@media (prefers-color-scheme: dark)", 1)[1].split("}\n        }", 1)[0]
    assert "--nav-bg:" in dark_block
    assert "background: var(--nav-bg);" in css


def test_app_runs_without_exception(app):
    # Smoke test: the fixture already asserts no exception; also check the page rendered content.
    assert not app.exception
    assert app.markdown and app.dataframe


def test_app_handles_search_alias_missing_from_data(tmp_path, monkeypatch):
    # Default search 逢甲夜市 maps to 台中市西屯區; the page must not crash if that region is absent.
    import pandas as pd

    import src.data_loader

    path = tmp_path / "regions.csv"
    df = pd.read_csv(src.data_loader.DATA_PATH)
    df[df["region_name"] != "台中市西屯區"].to_csv(path, index=False)
    monkeypatch.setattr(src.data_loader, "DATA_PATH", path)
    at = AppTest.from_file("app.py", default_timeout=60).run()
    assert not at.exception
    assert any("無法精準比對" in w.value for w in at.warning)


def _map_spec(app):
    charts = [json.loads(chart.proto.spec) for chart in app.get("plotly_chart")]
    maps = [spec for spec in charts if any(t.get("type") == "choroplethmap" for t in spec["data"])]
    assert len(maps) == 1
    return maps[0]


def test_map_colours_every_district(app):
    spec = _map_spec(app)
    main = spec["data"][0]
    assert main["type"] == "choroplethmap"
    assert main["featureidkey"] == "properties.region_name"
    assert len(main["locations"]) == 29
    # every location must have a polygon, otherwise that district is silently missing from the map
    names = {f["properties"]["region_name"] for f in main["geojson"]["features"]}
    assert set(main["locations"]) <= names


def test_map_outlines_queried_region(app):
    # default search 逢甲夜市 resolves to 台中市西屯區
    spec = _map_spec(app)
    outlines = [t for t in spec["data"][1:] if t.get("type") == "choroplethmap"]
    assert [list(t["locations"]) for t in outlines] == [["台中市西屯區"]]
    assert outlines[0]["marker"]["line"]["width"] == 3
