from __future__ import annotations

from pydantic import BaseModel, Field


class WeightsPayload(BaseModel):
    air_quality_score: float = Field(default=0.25, ge=0.0)
    facility_score: float = Field(default=0.25, ge=0.0)
    transport_score: float = Field(default=0.20, ge=0.0)
    public_service_score: float = Field(default=0.15, ge=0.0)
    risk_score: float = Field(default=0.15, ge=0.0)


class AskPayload(BaseModel):
    question: str
    weights: WeightsPayload | None = None
    county: str | None = Field(default=None, description="縣市名稱，例如「台北市」；未填時為台中市。")
    model: str | None = Field(
        default=None,
        description="回答用的模型，須為 /models 列出的名稱；未填時用預設模型（未設定 LLM 時為規則式回答），"
        "填 \"none\" 則不使用 AI。",
    )


class ResolvePayload(BaseModel):
    query: str
    weights: WeightsPayload | None = None
    county: str | None = Field(default=None, description="優先搜尋的縣市；查詢內容含縣市名稱時以查詢為準。未填時為台中市。")


class RegionResponse(BaseModel):
    region_id: str
    region_name: str
    county: str
    air_quality_score: float
    facility_score: float
    transport_score: float
    public_service_score: float
    risk_score: float
    latitude: float
    longitude: float
    population: int
    livability_score: float
    summary_text: str
    badges: list[str]
    recommendations: list[str]


class ResolveResponse(BaseModel):
    query: str
    region_name: str
    confidence: str
    matched_by: str
    region: RegionResponse


class RankingResponse(BaseModel):
    county: str
    items: list[RegionResponse]
    weights: dict[str, float] = Field(description="實際用來計分的權重：正規化為總和 1；全部為 0 時改用預設權重。")


class CountyResponse(BaseModel):
    county: str
    regions: int


class AskResponse(BaseModel):
    question: str
    answer: str
    recommended_region: str | None = None
    model: str | None = Field(default=None, description="回答的模型名稱；規則式回答時為 null。")
    fallback: bool = Field(default=False, description="指定的模型呼叫失敗，改用規則式回答。")


class ModelResponse(BaseModel):
    name: str
    model: str
    default: bool


class DemoStep(BaseModel):
    title: str
    instruction: str


class DemoFlowResponse(BaseModel):
    steps: list[DemoStep]
