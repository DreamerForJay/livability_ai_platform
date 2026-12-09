import re

import pandas as pd
import pytest

from src import llm
from src.scoring import calculate_livability_score
from src.summary import (
    RULE_BASED,
    Answer,
    UnknownModelError,
    answer,
    answer_question,
    classify_level,
    compare_regions,
    generate_region_summary,
    persona_recommendations,
    score_badges,
)

PRESENTER_TERMS = re.compile(r"展示|簡報|Demo|demo|示範案例|話術")


@pytest.fixture
def ranked(sample_regions):
    return calculate_livability_score(sample_regions)


def test_region_summary_has_no_presenter_terms(ranked):
    for _, row in ranked.iterrows():
        text = generate_region_summary(row)
        assert row["region_name"] in text
        assert "適用情境" in text
        assert not PRESENTER_TERMS.search(text)


@pytest.mark.parametrize("question", ["哪裡最適合學生租屋？", "哪區最安全？", "哪區空氣最好？", ""])
def test_answer_question_has_no_presenter_terms(ranked, question):
    text = answer_question(question, ranked)
    assert text
    assert not PRESENTER_TERMS.search(text)


def test_compare_regions_names_largest_gaps(ranked):
    text = compare_regions(ranked)
    assert not PRESENTER_TERMS.search(text)
    # sample data: risk gap 40, the other four gaps are 20
    assert "差異最大的指標是風險" in text


def test_compare_regions_single_region(ranked):
    text = compare_regions(ranked.head(1))
    assert "至少一個區域" in text
    assert "補強" not in text


def test_compare_regions_identical_scores():
    df = pd.DataFrame(
        [
            {"region_name": name, "livability_score": 80.0, "air_quality_score": 80,
             "facility_score": 80, "transport_score": 80, "public_service_score": 80, "risk_score": 30}
            for name in ("A區", "B區")
        ]
    )
    assert "各項指標表現接近" in compare_regions(df)


def test_compare_regions_empty():
    assert compare_regions(pd.DataFrame()) == "請先選擇要比較的區域。"


@pytest.mark.parametrize(
    ("percentile", "level"),
    [(1.0, "非常適合"), (0.81, "非常適合"), (0.8, "適合"), (0.51, "適合"), (0.5, "可考慮"), (0.21, "可考慮"), (0.2, "需審慎評估")],
)
def test_classify_level_boundaries(percentile, level):
    assert classify_level(percentile) == level


def test_levels_split_29_regions_by_rank():
    df = pd.DataFrame(
        [
            {"region_name": f"R{i}", "air_quality_score": i, "facility_score": i, "transport_score": i,
             "public_service_score": i, "risk_score": 50}
            for i in range(29)
        ]
    )
    ranked = calculate_livability_score(df)
    counts = ranked["livability_percentile"].map(classify_level).value_counts().to_dict()
    assert counts == {"非常適合": 6, "適合": 9, "可考慮": 9, "需審慎評估": 5}


@pytest.fixture
def three():
    """A is best at everything with the lowest risk, C is worst with the highest risk."""
    df = pd.DataFrame(
        [
            {"region_name": name, "air_quality_score": v, "facility_score": v, "transport_score": v,
             "public_service_score": v, "risk_score": risk}
            for name, v, risk in (("A區", 90, 10), ("B區", 70, 30), ("C區", 50, 50))
        ]
    )
    return calculate_livability_score(df).set_index("region_name", drop=False)


def test_persona_recommendations_relative(three):
    assert persona_recommendations(three.loc["A區"]) == [
        "適合學生租屋與通勤族",
        "適合家庭居住與親子生活",
        "適合小型商業設點",
        "適合長期居住規劃",
    ]
    assert persona_recommendations(three.loc["B區"]) == ["較適合作為過渡型或條件型選址"]
    assert persona_recommendations(three.loc["C區"]) == ["較適合作為過渡型或條件型選址"]


def test_score_badges_relative(three):
    assert score_badges(three.loc["A區"]) == ["高機能", "高交通便利", "公共資源完整", "低風險"]
    assert score_badges(three.loc["B區"]) == []
    assert score_badges(three.loc["C區"]) == ["需注意風險"]


def test_region_summary_mentions_rank_and_level(three):
    text = generate_region_summary(three.loc["A區"])
    assert "排名第 1" in text and "「非常適合」" in text and "生活機能完整" in text
    text = generate_region_summary(three.loc["C區"])
    # with 3 regions the last one sits at percentile 1/3, which is above the bottom-20% cut
    assert "排名第 3" in text and "「可考慮」" in text and "風險暴露偏高" in text


# --- F-02: rule-based answers name the indicator asked about ---------------------------------

# A: best livability; B: best air; C: best facility + transport; D: best public service, low risk
KEYWORD_REGIONS = pd.DataFrame(
    [
        ("A區", 70, 80, 80, 80, 10),
        ("B區", 99, 40, 40, 40, 50),
        ("C區", 30, 99, 99, 40, 60),
        ("D區", 50, 40, 40, 99, 5),
    ],
    columns=["region_name", "air_quality_score", "facility_score", "transport_score", "public_service_score", "risk_score"],
)


@pytest.fixture
def keyword_ranked():
    return calculate_livability_score(KEYWORD_REGIONS.assign(region_id=KEYWORD_REGIONS["region_name"]))


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("哪區空氣最好？", "空氣品質最好的是 B區（99）"),
        ("哪裡交通最方便？", "交通便利最好的是 C區（99）"),
        ("哪裡醫療資源多？", "公共服務最好的是 D區（99）"),
        ("哪裡最適合學生租屋？", "最適合的是 C區（生活機能 99、交通便利 99）"),
        ("推薦適合家庭居住的區域", "最適合的是 D區（公共服務 99、風險 5）"),
        ("哪區最安全？", "D區 目前最有優勢，風險分數為 5"),
        ("最推薦哪一區？", "最推薦的區域是 A區"),
    ],
)
def test_answer_question_uses_the_asked_indicator(keyword_ranked, question, expected):
    assert expected in answer_question(question, keyword_ranked)


# --- F-02: answer() picks the LLM or the rules ---------------------------------------------


def test_answer_without_llm_uses_rules(ranked):
    result = answer("哪區最安全？", ranked)
    assert result == Answer(answer_question("哪區最安全？", ranked), None)


def test_answer_uses_default_model(llm_env, monkeypatch, ranked):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda model, messages: calls.append(model) or "AI 回答")
    assert answer("哪區最好？", ranked) == Answer("AI 回答", "Luna")
    assert answer("哪區最好？", ranked, "haiku") == Answer("AI 回答", "haiku")
    assert calls == ["gpt-luna", "haiku"]


def test_answer_rule_based_option_skips_llm(llm_env, monkeypatch, ranked):
    monkeypatch.setattr(llm, "chat", lambda *args: pytest.fail("LLM must not be called"))
    assert answer("哪區最好？", ranked, RULE_BASED).model is None


def test_answer_unknown_model(llm_env, ranked):
    with pytest.raises(UnknownModelError):
        answer("哪區最好？", ranked, "gpt-unknown")


def test_answer_falls_back_when_llm_fails(llm_env, monkeypatch, ranked):
    def fail(model, messages):
        raise llm.LLMError("down")

    monkeypatch.setattr(llm, "chat", fail)
    result = answer("哪區最安全？", ranked)
    assert result == Answer(answer_question("哪區最安全？", ranked), None, fallback=True)
