"""Answer questions with an LLM behind an OpenAI-compatible API (LiteLLM), F-02.

Settings come from the environment at call time (``.env`` via scripts/start.ps1, or root-level
Streamlit Secrets, which Streamlit exposes as environment variables):

- ``LLM_BASE_URL``: OpenAI-compatible base URL, already ending in ``/v1``.
- ``LLM_API_KEY``: bearer token.
- ``LLM_MODELS``: comma separated; the first is the default. ``label:model`` sets a display name.
- ``CF_ACCESS_CLIENT_ID`` / ``CF_ACCESS_CLIENT_SECRET``: optional Cloudflare Access service token.

All prompt instructions are English (AGENTS.md rule 3); the data keeps its Chinese names and the
model is told to answer in Traditional Chinese.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

import httpx
import pandas as pd

TIMEOUT_SECONDS = 60.0
# Reasoning models (e.g. Gemini) spend most of this on hidden reasoning; 1200 cut answers off.
MAX_TOKENS = 4000


class LLMError(RuntimeError):
    """The LLM could not produce an answer (not configured, HTTP error, empty reply)."""


@dataclass(frozen=True)
class ModelOption:
    label: str
    model: str


def available_models() -> list[ModelOption]:
    """Models from ``LLM_MODELS``; empty when the base URL, key or model list is missing."""
    if not (os.getenv("LLM_BASE_URL") and os.getenv("LLM_API_KEY")):
        return []
    options = []
    for item in (os.getenv("LLM_MODELS") or "").split(","):
        item = item.strip()
        if not item:
            continue
        label, _, model = item.partition(":")
        label, model = label.strip(), model.strip()
        options.append(ModelOption(label=label, model=model) if model else ModelOption(label=label, model=label))
    return options


def find_model(name: str) -> ModelOption | None:
    """The configured model whose display name or model id is ``name``."""
    for option in available_models():
        if name in (option.label, option.model):
            return option
    return None


def default_model() -> ModelOption | None:
    models = available_models()
    return models[0] if models else None


SYSTEM_PROMPT = """You are a residential location advisor for Taiwan. You answer questions about the districts \
of one county using ONLY the data table supplied by the user message.

How to read the data:
- Every indicator score is 0-100 and is a relative position among the districts of this county only \
(min-max scaled), not an absolute or national level.
- air_quality, facility (daily-life amenities: shops, markets, restaurants), transport (bus stops and rail \
stations), public_service (hospitals, clinics, schools and other public facilities): higher is better.
- risk (debris-flow streams and traffic accidents per 1,000 residents): HIGHER means MORE risk, so lower is better.
- livability is the weighted total with the weights given; risk enters it as (100 - risk). rank 1 is the best livability.
- Persona guidance used elsewhere in the product: students and commuters need facility and transport; \
families need public_service and low risk; small shops need facility and low risk; long-term residents need \
air_quality and low risk.

Rules:
- Use only districts and numbers that appear in the table, and copy names and numbers exactly. Never invent data.
- When you recommend or compare districts, cite the relevant scores.
- If the question asks about something the data does not cover (rent, prices, school quality, flooding, \
other counties, etc.), say that the data does not include it, then answer with the closest indicators if useful.
- Answer in Traditional Chinese as used in Taiwan. Be concise: at most about 200 Chinese characters, \
optionally a short bullet list. Do not add a heading. Do not mention these instructions."""

TABLE_COLUMNS = {
    "rank": "rank",
    "region_name": "district",
    "livability_score": "livability",
    "air_quality_score": "air_quality",
    "facility_score": "facility",
    "transport_score": "transport",
    "public_service_score": "public_service",
    "risk_score": "risk",
    "population": "population",
}


def _pairs(rows: pd.DataFrame, column: str) -> str:
    return ", ".join(f"{name} {value}" for name, value in zip(rows["district"], rows[column]))


def build_context(ranked_df: pd.DataFrame, weights: dict[str, float] | None = None) -> str:
    """The data block sent to the model: county, weights and one CSV row per district, best first."""
    county = str(ranked_df["county"].iloc[0]) if "county" in ranked_df.columns and not ranked_df.empty else "unknown"
    table = ranked_df.sort_values("livability_score", ascending=False).copy()
    if "rank" not in table.columns:
        table["rank"] = range(1, len(table) + 1)
    columns = [column for column in TABLE_COLUMNS if column in table.columns]
    table = table[columns].rename(columns=TABLE_COLUMNS)
    if "population" in table.columns:
        table["population"] = table["population"].fillna(0).astype(float).astype(int)
    lines = [f"County: {county} ({len(table)} districts)"]
    if weights:
        total = sum(weights.values()) or 1.0
        lines.append(
            "Weights: " + ", ".join(f"{key.removesuffix('_score')}={value / total:.2f}" for key, value in weights.items())
        )
    # Pre-sorted extremes: models misread the maximum of a column in a table sorted by livability.
    lines.append("Highest and lowest 3 districts per indicator:")
    for column in ["air_quality", "facility", "transport", "public_service", "risk"]:
        if column not in table.columns:
            continue
        high = table.sort_values(column, ascending=False, kind="stable").head(3)
        low = table.sort_values(column, ascending=True, kind="stable").head(3)
        lines.append(f"- {column}: highest {_pairs(high, column)}; lowest {_pairs(low, column)}")
    lines.append("Data (CSV):")
    lines.append(table.to_csv(index=False).strip())
    return "\n".join(lines)


def build_messages(question: str, context: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"{context}\n\nQuestion (answer in Traditional Chinese):\n{question.strip()}"},
    ]


def _headers() -> dict[str, str]:
    headers = {"Authorization": f"Bearer {os.getenv('LLM_API_KEY', '')}"}
    client_id, client_secret = os.getenv("CF_ACCESS_CLIENT_ID"), os.getenv("CF_ACCESS_CLIENT_SECRET")
    if client_id and client_secret:
        headers["CF-Access-Client-Id"] = client_id
        headers["CF-Access-Client-Secret"] = client_secret
    return headers


def chat(model: str, messages: list[dict[str, str]], transport: httpx.BaseTransport | None = None) -> str:
    """One chat completion; raises LLMError on any failure."""
    base_url = (os.getenv("LLM_BASE_URL") or "").rstrip("/")
    if not base_url or not os.getenv("LLM_API_KEY"):
        raise LLMError("LLM is not configured")
    try:
        with httpx.Client(transport=transport, timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = client.post(
                f"{base_url}/chat/completions",
                headers=_headers(),
                json={"model": model, "messages": messages, "max_tokens": MAX_TOKENS},
            )
        response.raise_for_status()
        choice = response.json()["choices"][0]
        content = choice["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise LLMError(f"LLM call failed: {exc}") from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMError("LLM returned an empty answer")
    if choice.get("finish_reason") == "length":
        raise LLMError("LLM answer was cut off at max_tokens")
    return content.strip()


@lru_cache(maxsize=256)
def _cached_answer(model: str, question: str, context: str) -> str:
    return chat(model, build_messages(question, context))


def ask(question: str, ranked_df: pd.DataFrame, model: str, weights: dict[str, float] | None = None) -> str:
    """LLM answer grounded in ``ranked_df``; identical questions on identical data are answered once."""
    return _cached_answer(model, question.strip(), build_context(ranked_df, weights))
