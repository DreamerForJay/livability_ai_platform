import json
import re

import pytest
from streamlit.testing.v1 import AppTest

import src.llm
from tests.conftest import LLM_ENV

# A markdown element that only opens or closes a <div> renders as an empty box (B-06).
UNBALANCED_DIV = re.compile(r"^\s*(<div[^>]*>|</div>)\s*$")


@pytest.fixture(scope="module")
def app():
    # module scope runs before the autouse no_llm fixture, so clear the LLM settings here too (F-02)
    with pytest.MonkeyPatch.context() as mp:
        for name in LLM_ENV:
            mp.delenv(name, raising=False)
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


@pytest.mark.parametrize("key", ["search-shell", "card-location", "card-decision", "card-region-analysis", "card-ai-answer"])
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


def _maps(app):
    charts = [json.loads(chart.proto.spec) for chart in app.get("plotly_chart")]
    return [spec for spec in charts if any(t.get("type") == "choroplethmap" for t in spec["data"])]


def _map_spec(app):
    """The overview map: the only map coloured by score."""
    maps = [spec for spec in _maps(app) if "coloraxis" in spec["layout"]]
    assert len(maps) == 1
    return maps[0]


def _locator_spec(app):
    """The small map beside the search box."""
    maps = [spec for spec in _maps(app) if "coloraxis" not in spec["layout"]]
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


def _table_regions(at):
    return at.dataframe[0].value["區域"].tolist()


def test_switching_county_shows_only_that_county():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.selectbox(key="county").set_value("台北市").run()
    assert not at.exception
    regions = _table_regions(at)
    assert len(regions) == 12 and all(name.startswith("台北市") for name in regions)
    assert any("台北市共 12 個行政區" in caption.value for caption in at.sidebar.caption)


def test_search_in_another_county_switches_county():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.text_input(key="query-台中市").set_value("台北市大安區").run()
    assert not at.exception
    assert at.session_state["county"] == "台北市"
    assert any("台北市大安區" in message.value for message in at.success)
    assert all(name.startswith("台北市") for name in _table_regions(at))
    # going back to 台中市 must not jump to 台北市 again: the 台中市 search box starts fresh
    at.selectbox(key="county").set_value("台中市").run()
    assert not at.exception
    assert at.session_state["county"] == "台中市"
    assert at.text_input(key="query-台中市").value == "逢甲夜市"


def test_small_county_shows_a_note():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.selectbox(key="county").set_value("嘉義市").run()
    assert not at.exception
    assert any("只有 2 個行政區" in info.value for info in at.sidebar.info)


@pytest.mark.parametrize(
    ("county", "lat_range", "lon_range"),
    [
        ("台中市", (24.1, 24.35), (120.8, 121.0)),
        ("高雄市", (22.5, 23.3), (120.3, 120.9)),  # not pulled towards 東沙 by 旗津區
        ("台北市", (25.0, 25.15), (121.5, 121.6)),
    ],
)
def test_map_view_fits_the_county(county, lat_range, lon_range):
    from src.data_loader import load_district_geojson
    from src.ui import map_view

    center, zoom = map_view(load_district_geojson(county))
    assert lat_range[0] < center["lat"] < lat_range[1]
    assert lon_range[0] < center["lon"] < lon_range[1]
    assert 7 < zoom <= 12


def test_map_view_keeps_the_taichung_zoom():
    from src.data_loader import load_district_geojson
    from src.ui import map_view

    _, zoom = map_view(load_district_geojson("台中市"))
    assert abs(zoom - 8.8) < 0.3


def test_locator_map_shows_the_matched_district(app):
    # default search 逢甲夜市 resolves to 台中市西屯區 by alias: the dot is the district's point
    spec = _locator_spec(app)
    outline, marker = spec["data"]
    assert list(outline["locations"]) == ["台中市西屯區"]
    assert [f["properties"]["region_name"] for f in outline["geojson"]["features"]] == ["台中市西屯區"]
    assert marker["type"] == "scattermap"
    assert any("紅框是 台中市西屯區" in caption.value for caption in app.caption)


def test_suggestion_button_searches():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    buttons = [button for button in at.button if button.key and button.key.startswith("suggest-台中市-")]
    assert len(buttons) == 5
    target = next(button for button in buttons if "台中火車站" in button.label)
    target.click().run()
    assert not at.exception
    assert at.text_input(key="query-台中市").value == "台中火車站"
    assert any("定位到 台中市東區" in message.value for message in at.success)


def test_geocoded_match_puts_the_dot_at_the_address(monkeypatch):
    import src.resolver

    found = {"region_name": "台中市北區", "display_name": "中友百貨, 北區, 臺中市", "latitude": 24.1527, "longitude": 120.6855}
    monkeypatch.setattr(src.resolver, "geocode_region", lambda query: found)
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.text_input(key="query-台中市").set_value("中友百貨").run()
    assert not at.exception
    for spec in (_locator_spec(at), _map_spec(at)):
        dot = next(t for t in spec["data"] if t["type"] == "scattermap" and t.get("hovertext"))
        assert (dot["lat"], dot["lon"]) == ([24.1527], [120.6855])
    assert any("紅點是「中友百貨」的位置" in caption.value for caption in at.caption)


# --- F-02: AI panel -------------------------------------------------------------------------


def _ai_card_text(at):
    blocks = _keyed_blocks(at._tree, {})
    card = next((node for block_id, node in blocks.items() if block_id.endswith("-card-ai-answer")), None)
    return None if card is None else " ".join(str(getattr(el, "value", "")) for el in card.children.values())


def test_ai_panel_without_llm_answers_with_rules(app):
    assert app.selectbox(key="ai-model").options == ["不使用 AI（規則式回答）"]
    text = _ai_card_text(app)
    assert "以學生租屋與通勤來看，最適合的是" in text
    assert "規則式回答" in text


def test_ai_panel_asks_the_selected_model(llm_env, monkeypatch):
    calls = []
    monkeypatch.setattr(src.llm, "chat", lambda model, messages: calls.append((model, messages)) or "**西屯區**空氣最好")
    at = AppTest.from_file("app.py", default_timeout=60).run()
    assert at.selectbox(key="ai-model").options == ["Luna", "haiku", "不使用 AI（規則式回答）"]
    assert calls == []  # nothing is sent until the user asks
    assert _ai_card_text(at) is None
    assert any("按「送出」" in message.value for message in at.info)

    next(b for b in at.button if b.label == "哪區空氣最好？").click().run()
    assert not at.exception
    assert at.text_input(key="ai-question").value == "哪區空氣最好？"
    assert [model for model, _ in calls] == ["gpt-luna"]
    assert "哪區空氣最好？" in calls[0][1][1]["content"]
    text = _ai_card_text(at)
    assert "**西屯區**空氣最好" in text and "由 Luna" in text

    # a rerun with the same question, model and weights keeps the answer without another call
    at.run()
    assert len(calls) == 1 and _ai_card_text(at)

    # a new question hides the old answer until the user asks again
    at.text_input(key="ai-question").set_value("哪裡交通最方便？").run()
    assert _ai_card_text(at) is None
    at.button(key="ai-ask").click().run()
    assert len(calls) == 2 and "由 Luna" in _ai_card_text(at)


def test_ai_panel_falls_back_when_the_llm_fails(llm_env, monkeypatch):
    def fail(model, messages):
        raise src.llm.LLMError("down")

    monkeypatch.setattr(src.llm, "chat", fail)
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.button(key="ai-ask").click().run()
    assert not at.exception
    assert any("AI 暫時無法回應" in message.value for message in at.warning)
    assert "規則式回答" in _ai_card_text(at)


@pytest.mark.parametrize(("input_key", "button_key"), [("query-台中市", "search-submit-台中市"), ("ai-question", "ai-ask")])
def test_text_inputs_have_a_submit_button(app, input_key, button_key):
    # phone users need a button: the box only commits on Enter or blur
    assert app.text_input(key=input_key)
    assert app.button(key=button_key).label == "送出"


def test_search_submit_button_uses_the_typed_text():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.text_input(key="query-台中市").input("台中火車站")
    at.button(key="search-submit-台中市").click().run()
    assert not at.exception
    assert any("定位到 台中市東區" in message.value for message in at.success)


def test_ai_submit_button_in_rule_based_mode_answers_the_typed_question(app):
    at = AppTest.from_file("app.py", default_timeout=60).run()
    at.text_input(key="ai-question").input("哪區空氣最好？")
    at.button(key="ai-ask").click().run()
    assert not at.exception
    assert "空氣品質最好的是" in _ai_card_text(at)
