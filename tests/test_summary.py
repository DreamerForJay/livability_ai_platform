import re

import pandas as pd
import pytest

from src.scoring import calculate_livability_score
from src.summary import answer_question, compare_regions, generate_region_summary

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
