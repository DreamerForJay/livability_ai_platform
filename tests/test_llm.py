"""LLM client tests (F-02): no real network, httpx.MockTransport stands in for LiteLLM."""

import json
import re

import httpx
import pytest

from src import llm
from src.scoring import calculate_livability_score

CJK = re.compile(r"[㐀-鿿]")


@pytest.fixture
def ranked(sample_regions):
    return calculate_livability_score(sample_regions.assign(county="台中市", population=[1000, 2000]))


def reply(content="西屯區最好", status=200):
    def handler(request):
        handler.requests.append(request)
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})

    handler.requests = []
    return handler


def test_no_models_without_settings():
    assert llm.available_models() == []
    assert llm.default_model() is None


def test_models_parse_labels_and_default(llm_env):
    assert llm.available_models() == [llm.ModelOption("Luna", "gpt-luna"), llm.ModelOption("haiku", "haiku")]
    assert llm.default_model().model == "gpt-luna"
    assert llm.find_model("Luna").model == "gpt-luna"
    assert llm.find_model("gpt-luna").label == "Luna"
    assert llm.find_model("unknown") is None


def test_models_need_base_url_and_key(llm_env, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY")
    assert llm.available_models() == []


def test_system_prompt_is_english():
    assert not CJK.search(llm.SYSTEM_PROMPT)


def test_user_prompt_instructions_are_english(ranked):
    question = "哪區空氣最好？"
    content = llm.build_messages(question, "DATA")[1]["content"]
    instructions = content.replace("DATA", "").replace(question, "")
    assert not CJK.search(instructions)


def test_context_has_every_district_and_score(ranked):
    context = llm.build_context(ranked, {"air_quality_score": 1.0, "risk_score": 1.0})
    assert "County: 台中市 (2 districts)" in context
    assert "Weights: air_quality=0.50, risk=0.50" in context
    header, first, second = context.split("Data (CSV):\n")[1].splitlines()
    assert header == "rank,district,livability,air_quality,facility,transport,public_service,risk,population"
    assert first.startswith("1,A區,")
    assert second.startswith("2,B區,")


def test_chat_sends_model_key_and_cloudflare_headers(llm_env, monkeypatch, ranked):
    monkeypatch.setenv("CF_ACCESS_CLIENT_ID", "cf-id")
    monkeypatch.setenv("CF_ACCESS_CLIENT_SECRET", "cf-secret")
    handler = reply("答案")
    text = llm.chat("gpt-luna", llm.build_messages("q", "ctx"), transport=httpx.MockTransport(handler))
    assert text == "答案"
    request = handler.requests[0]
    assert str(request.url) == "https://llm.test/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert request.headers["CF-Access-Client-Id"] == "cf-id"
    assert request.headers["CF-Access-Client-Secret"] == "cf-secret"
    assert json.loads(request.content)["model"] == "gpt-luna"


def test_chat_omits_cloudflare_headers_when_unset(llm_env):
    handler = reply()
    llm.chat("haiku", [], transport=httpx.MockTransport(handler))
    assert "CF-Access-Client-Id" not in handler.requests[0].headers


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"error": "boom"}),
        # Cloudflare Access login redirect when the service token is missing
        httpx.Response(302, headers={"Location": "https://example.cloudflareaccess.com/login"}),
        httpx.Response(200, text="<html>login</html>"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": "  "}}]}),
    ],
)
def test_chat_failures_raise_llm_error(llm_env, response):
    with pytest.raises(llm.LLMError):
        llm.chat("haiku", [], transport=httpx.MockTransport(lambda request: response))


def test_chat_without_settings_raises():
    with pytest.raises(llm.LLMError):
        llm.chat("haiku", [])


def test_ask_caches_identical_requests(llm_env, monkeypatch, ranked):
    calls = []
    monkeypatch.setattr(llm, "chat", lambda model, messages: calls.append(model) or "答")
    assert llm.ask("哪區最好？", ranked, "haiku") == "答"
    assert llm.ask(" 哪區最好？ ", ranked, "haiku") == "答"
    llm.ask("哪區最好？", ranked, "gpt-luna")
    assert calls == ["haiku", "gpt-luna"]


def test_context_lists_extremes_per_indicator(ranked):
    context = llm.build_context(ranked)
    # sample data: A區 air 90 / risk 10, B區 air 70 / risk 50
    assert "- air_quality: highest A區 90, B區 70; lowest B區 70, A區 90" in context
    assert "- risk: highest B區 50, A區 10; lowest A區 10, B區 50" in context


def test_chat_rejects_answers_cut_off_at_max_tokens(llm_env):
    truncated = httpx.Response(200, json={"choices": [{"message": {"content": "台中市中區：生活"}, "finish_reason": "length"}]})
    with pytest.raises(llm.LLMError, match="cut off"):
        llm.chat("haiku", [], transport=httpx.MockTransport(lambda request: truncated))
