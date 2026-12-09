from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from src import llm

logger = logging.getLogger(__name__)


# Labels are relative to the other regions (percentile columns from src.scoring), because the
# scores themselves are relative positions among Taichung's districts (F-01).
HIGH, LOW = 2 / 3, 1 / 3


def classify_level(percentile: float) -> str:
    """Top 20% / next 30% / next 30% / bottom 20% of the regions by livability score."""
    if percentile > 0.8:
        return "非常適合"
    if percentile > 0.5:
        return "適合"
    if percentile > 0.2:
        return "可考慮"
    return "需審慎評估"


def _high(row: pd.Series, indicator: str) -> bool:
    return row[f"{indicator}_percentile"] > HIGH


def _low(row: pd.Series, indicator: str) -> bool:
    return row[f"{indicator}_percentile"] <= LOW


def generate_region_summary(row: pd.Series) -> str:
    level = classify_level(float(row["livability_percentile"]))
    strengths = []
    warnings = []

    if _high(row, "facility"):
        strengths.append("生活機能完整")
    if _high(row, "transport"):
        strengths.append("交通可近性高")
    if _high(row, "public_service"):
        strengths.append("公共服務資源充足")
    if _high(row, "air_quality"):
        strengths.append("空氣品質相對較好")

    if _high(row, "risk"):
        warnings.append("風險暴露偏高")
    if _low(row, "air_quality"):
        warnings.append("空氣品質相對較差")
    if _low(row, "facility"):
        warnings.append("生活機能相對有限")

    strength_text = "、".join(strengths[:3]) if strengths else "整體表現均衡"
    warning_text = "、".join(warnings[:2]) if warnings else "目前沒有明顯短板"

    return (
        f"{row['region_name']} 的綜合宜居分數為 {row['livability_score']}，排名第 {int(row['rank'])}，"
        f"屬於「{level}」等級。"
        f"主要優勢為 {strength_text}；需注意 {warning_text}。"
        f"適用情境：{'、'.join(persona_recommendations(row))}。"
    )


# Rule-based answers (used without an LLM, or when the LLM call fails). Personas are checked before
# single indicators, and both before the generic "recommend" keywords, e.g. 推薦適合家庭居住的區域.
PERSONA_RULES = [
    (("學生", "租屋", "通勤"), "學生租屋與通勤", {"facility_score": 1, "transport_score": 1}),
    (("家庭", "親子", "小孩", "育兒"), "家庭居住", {"public_service_score": 1, "risk_score": -1}),
    (("開店", "商業", "設點", "店面"), "小型商業設點", {"facility_score": 1, "risk_score": -1}),
    (("長期", "養老", "退休"), "長期居住", {"air_quality_score": 1, "risk_score": -1}),
]
INDICATOR_RULES = [
    (("空氣", "空污", "PM2.5"), "air_quality_score"),
    (("交通", "公車", "捷運", "車站"), "transport_score"),
    (("機能", "生活", "購物", "餐廳", "商店"), "facility_score"),
    (("公共服務", "醫療", "醫院", "診所", "學校"), "public_service_score"),
]


def _persona_score(df: pd.DataFrame, parts: dict[str, int]) -> pd.Series:
    total = pd.Series(0.0, index=df.index)
    for column, sign in parts.items():
        total += df[column] if sign > 0 else 100 - df[column]
    return total / len(parts)


def _indicator_text(row: pd.Series, columns) -> str:
    return "、".join(f"{INDICATOR_LABELS[column]} {row[column]}" for column in columns)


def answer_question(question: str, ranked_df: pd.DataFrame) -> str:
    top = ranked_df.iloc[0]
    bottom = ranked_df.iloc[-1]
    question = question.strip()

    if not question:
        return "請輸入問題，例如：哪裡適合學生租屋？"

    for keywords, persona, parts in PERSONA_RULES:
        if any(keyword in question for keyword in keywords):
            scored = ranked_df.assign(_persona=_persona_score(ranked_df, parts))
            best = scored.sort_values("_persona", ascending=False).head(2)
            first = best.iloc[0]
            text = f"以{persona}來看，最適合的是 {first['region_name']}（{_indicator_text(first, parts)}）"
            if len(best) > 1:
                second = best.iloc[1]
                text += f"，其次是 {second['region_name']}（{_indicator_text(second, parts)}）"
            return text + "。分數為縣市內各區的相對比較，風險分數越低越好。"

    for keywords, column in INDICATOR_RULES:
        if any(keyword in question for keyword in keywords):
            best = ranked_df.sort_values(column, ascending=False).iloc[0]
            worst = ranked_df.sort_values(column).iloc[0]
            label = INDICATOR_LABELS[column]
            return (
                f"{label}最好的是 {best['region_name']}（{best[column]}），"
                f"最弱的是 {worst['region_name']}（{worst[column]}）。分數為縣市內各區的相對比較。"
            )

    if "風險" in question or "安全" in question:
        safest = ranked_df.sort_values("risk_score").iloc[0]
        return (
            f"若優先考慮低風險，{safest['region_name']} 目前最有優勢，風險分數為 {safest['risk_score']}。"
            "建議搭配空氣品質與交通條件一起判讀，不要只看單一指標。"
        )

    if "最佳" in question or "最適合" in question or "推薦" in question or "最好" in question:
        return (
            f"目前最推薦的區域是 {top['region_name']}，綜合分數 {top['livability_score']}。"
            "它在生活機能、交通與公共服務表現較完整，可列為優先考慮的區域；"
            "實際選擇仍建議依自己的需求調整各指標權重。"
        )

    return (
        f"依目前資料，整體表現最好的是 {top['region_name']}，最低的是 {bottom['region_name']}。"
        "可以直接比較排名前後的區域，查看生活機能、交通與風險等指標的差異。"
    )


# Value of AskPayload.model (and the UI option) that skips the LLM.
RULE_BASED = "none"


class UnknownModelError(ValueError):
    pass


@dataclass(frozen=True)
class Answer:
    text: str
    model: str | None  # display name of the model that answered; None for the rule-based answer
    fallback: bool = False  # an LLM was requested but failed, so the rule-based answer is used


def answer(
    question: str,
    ranked_df: pd.DataFrame,
    model: str | None = None,
    weights: dict[str, float] | None = None,
) -> Answer:
    """Answer with the LLM ``model`` (None = default model, RULE_BASED = no LLM), falling back to rules (F-02).

    Raises UnknownModelError when ``model`` is not one of LLM_MODELS.
    """
    if model == RULE_BASED:
        option = None
    elif model is None:
        option = llm.default_model()
    else:
        option = llm.find_model(model)
        if option is None:
            raise UnknownModelError(model)

    if option is None or not question.strip():
        return Answer(answer_question(question, ranked_df), None)
    try:
        return Answer(llm.ask(question, ranked_df, option.model, weights), option.label)
    except llm.LLMError:
        logger.warning("LLM %s failed; using the rule-based answer", option.model, exc_info=True)
        return Answer(answer_question(question, ranked_df), None, fallback=True)


def persona_recommendations(row: pd.Series) -> list[str]:
    recommendations = []

    if _high(row, "facility") and _high(row, "transport"):
        recommendations.append("適合學生租屋與通勤族")
    if _high(row, "public_service") and not _high(row, "risk"):
        recommendations.append("適合家庭居住與親子生活")
    if _high(row, "facility") and not _high(row, "risk"):
        recommendations.append("適合小型商業設點")
    if _high(row, "air_quality") and _low(row, "risk"):
        recommendations.append("適合長期居住規劃")

    if not recommendations:
        recommendations.append("較適合作為過渡型或條件型選址")

    return recommendations


def score_badges(row: pd.Series) -> list[str]:
    badges = []

    if _high(row, "facility"):
        badges.append("高機能")
    if _high(row, "transport"):
        badges.append("高交通便利")
    if _high(row, "public_service"):
        badges.append("公共資源完整")
    if _high(row, "risk"):
        badges.append("需注意風險")
    elif _low(row, "risk"):
        badges.append("低風險")

    return badges


def compare_regions(compare_df: pd.DataFrame) -> str:
    if compare_df.empty:
        return "請先選擇要比較的區域。"

    top = compare_df.sort_values("livability_score", ascending=False).iloc[0]
    if len(compare_df) < 2:
        return f"{top['region_name']} 的綜合分數為 {top['livability_score']}，請再選擇至少一個區域進行比較。"
    weakest = compare_df.sort_values("livability_score").iloc[0]
    return (
        f"在目前比較組合中，{top['region_name']} 整體表現最佳，綜合分數 {top['livability_score']}；"
        f"{weakest['region_name']} 相對需要更多條件補強。{_largest_gap_text(compare_df)}"
    )


INDICATOR_LABELS = {
    "air_quality_score": "空氣品質",
    "facility_score": "生活機能",
    "transport_score": "交通便利",
    "public_service_score": "公共服務",
    "risk_score": "風險",
}


def _largest_gap_text(compare_df: pd.DataFrame, limit: int = 3) -> str:
    if len(compare_df) < 2:
        return ""
    gaps = {
        column: float(compare_df[column].max() - compare_df[column].min())
        for column in INDICATOR_LABELS
        if column in compare_df.columns
    }
    ranked = [column for column, gap in sorted(gaps.items(), key=lambda item: item[1], reverse=True) if gap > 0]
    if not ranked:
        return "各項指標表現接近。"
    names = "、".join(INDICATOR_LABELS[column] for column in ranked[:limit])
    return f"各區差異最大的指標是{names}，選擇時可優先比較這幾項。"
