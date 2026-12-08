import re

import pandas as pd
import pytest

from src.scoring import calculate_livability_score
from src.summary import (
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
    ("score", "level"),
    [(85, "非常適合"), (84.99, "適合"), (78, "適合"), (70, "可考慮"), (69.99, "需審慎評估")],
)
def test_classify_level_boundaries(score, level):
    assert classify_level(score) == level


def _row(**overrides):
    base = {"air_quality_score": 70, "facility_score": 70, "transport_score": 70,
            "public_service_score": 70, "risk_score": 35}
    return pd.Series(base | overrides)


def test_persona_recommendations_all_match():
    row = _row(air_quality_score=85, facility_score=90, transport_score=90, public_service_score=90, risk_score=20)
    assert persona_recommendations(row) == [
        "適合學生租屋與通勤族",
        "適合家庭居住與親子生活",
        "適合小型商業設點",
        "適合長期居住規劃",
    ]


def test_persona_recommendations_fallback():
    assert persona_recommendations(_row()) == ["較適合作為過渡型或條件型選址"]


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"facility_score": 85, "transport_score": 85, "public_service_score": 85, "risk_score": 30},
         ["高機能", "高交通便利", "公共資源完整", "低風險"]),
        ({"risk_score": 40}, ["需注意風險"]),
        ({}, []),
    ],
)
def test_score_badges(overrides, expected):
    assert score_badges(_row(**overrides)) == expected
