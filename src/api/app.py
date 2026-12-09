from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query

from src.config import API_DOCS_ENABLED
from src.config import DEFAULT_WEIGHTS
from src.scoring import effective_weights
from src.services import (
    UnknownCountyError,
    check_county,
    counties,
    get_region,
    list_regions,
    load_ranked_regions,
    metadata,
    resolve_query,
)
from src import llm
from src.summary import RULE_BASED, UnknownModelError, answer
from src.api.schemas import (
    AskPayload,
    AskResponse,
    CountyResponse,
    DemoFlowResponse,
    ModelResponse,
    RankingResponse,
    RegionResponse,
    ResolvePayload,
    ResolveResponse,
    WeightsPayload,
)


app = FastAPI(
    title="Taiwan Livability AI Platform API",
    description="提供區域排名、地址解析、AI 問答與展示流程的後端 API。",
    version="1.0.0",
    docs_url="/docs" if API_DOCS_ENABLED else None,
    redoc_url="/redoc" if API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if API_DOCS_ENABLED else None,
)


COUNTY_QUERY = Query(default=None, description="縣市名稱，例如「台北市」；未填時為台中市。分數只在同一縣市內比較。")


def weights_to_dict(payload: WeightsPayload | None) -> dict[str, float]:
    return payload.model_dump() if payload else DEFAULT_WEIGHTS.copy()


def valid_county(county: str | None) -> str:
    try:
        return check_county(county)
    except UnknownCountyError:
        raise HTTPException(status_code=404, detail=f"找不到縣市「{county}」，可用的縣市見 /counties。") from None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metadata")
def get_metadata() -> dict[str, object]:
    return metadata()


@app.get("/counties", response_model=list[CountyResponse])
def county_list() -> list[CountyResponse]:
    return [CountyResponse(**item) for item in counties()]


def ranking(weights: dict[str, float], county: str | None) -> RankingResponse:
    county = valid_county(county)
    return RankingResponse(
        county=county,
        items=[RegionResponse(**item) for item in list_regions(weights, county)],
        # Report the weights used for scoring (normalized; defaults when all are 0), not the raw input (B-02).
        weights=effective_weights(weights),
    )


@app.get("/regions", response_model=RankingResponse)
def regions(county: str | None = COUNTY_QUERY) -> RankingResponse:
    return ranking(DEFAULT_WEIGHTS.copy(), county)


@app.post("/score", response_model=RankingResponse)
def score(payload: WeightsPayload, county: str | None = COUNTY_QUERY) -> RankingResponse:
    return ranking(weights_to_dict(payload), county)


@app.get("/regions/{identifier}", response_model=RegionResponse)
def region_detail(identifier: str) -> RegionResponse:
    region = get_region(identifier)
    if not region:
        raise HTTPException(status_code=404, detail="找不到指定區域。")
    return RegionResponse(**region)


@app.post("/resolve", response_model=ResolveResponse)
def resolve(payload: ResolvePayload) -> ResolveResponse:
    matched = resolve_query(payload.query, weights_to_dict(payload.weights), valid_county(payload.county))
    if not matched:
        raise HTTPException(status_code=404, detail="目前無法解析該地址或地標。")
    return ResolveResponse(**matched)


@app.get("/models", response_model=list[ModelResponse])
def models() -> list[ModelResponse]:
    """LLM models usable in /ask; empty when no LLM is configured (then /ask answers with rules)."""
    options = llm.available_models()
    return [ModelResponse(name=o.label, model=o.model, default=index == 0) for index, o in enumerate(options)]


@app.post("/ask", response_model=AskResponse)
def ask(payload: AskPayload) -> AskResponse:
    weights = weights_to_dict(payload.weights)
    county = valid_county(payload.county)
    ranked_df = load_ranked_regions(weights, county)
    try:
        result = answer(payload.question, ranked_df, payload.model, weights)
    except UnknownModelError:
        names = [o.label for o in llm.available_models()] + [RULE_BASED]
        raise HTTPException(status_code=422, detail=f"不支援的模型「{payload.model}」，可用：{'、'.join(names)}。") from None
    recommended_region = ranked_df.iloc[0]["region_name"] if not ranked_df.empty else None
    return AskResponse(
        question=payload.question,
        answer=result.text,
        recommended_region=recommended_region,
        model=result.model,
        fallback=result.fallback,
    )


@app.get("/demo-flow", response_model=DemoFlowResponse)
def demo_flow() -> DemoFlowResponse:
    return DemoFlowResponse(
        steps=[
            {
                "title": "問題切入",
                "instruction": "先說明城市資料分散、選址與居住評估困難，帶出平台需求。",
            },
            {
                "title": "地址查詢",
                "instruction": "輸入逢甲夜市或草悟道，展示系統如何定位到對應區域。",
            },
            {
                "title": "區域判讀",
                "instruction": "展示宜居分數、風險標籤、適合族群與 AI 摘要。",
            },
            {
                "title": "多區比較",
                "instruction": "比較西屯區、西區與北屯區，說明不同使用情境下的排序差異。",
            },
            {
                "title": "延伸價值",
                "instruction": "說明未來可串接真實 geocoding、開放資料與正式 AI 模型。",
            },
        ]
    )
