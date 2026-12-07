"""Model fallback: overloaded / retired / slow Gemini models must not break JARVIS."""
import json

import httpx
import pytest

from app.ai.provider import ChatMessage, GeminiProvider
from app.core.config import Settings
from app.core.exceptions import AIProviderError

MODELS = {"models": [
    {"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]}
    for n in ("gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview")
]}
OK = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}


def provider(routes: dict, seen: list, model: str = "auto") -> GeminiProvider:
    """routes: model name -> HTTP status, or 'timeout'. Unlisted models succeed."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/models"):
            return httpx.Response(200, json=MODELS)
        name = path.split("/models/")[1].split(":")[0]
        seen.append(name)
        result = routes.get(name, 200)
        if result == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if result != 200:
            return httpx.Response(result, json={"error": {"message": "busy"}})
        if path.endswith(":streamGenerateContent"):
            return httpx.Response(200, content=b"data: " + json.dumps(OK).encode() + b"\r\n\r\n")
        return httpx.Response(200, json=OK)

    settings = Settings(ai_provider="gemini", ai_model=model, ai_api_key="k")
    return GeminiProvider(settings, transport=httpx.MockTransport(handler))


def test_ranking_skips_previews_and_puts_lite_last():
    assert GeminiProvider._rank_models(MODELS["models"]) == [
        "gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"]


async def test_overloaded_model_falls_back_and_is_avoided():
    seen: list = []
    p = provider({"gemini-3.8-flash": 503}, seen)
    assert await p.generate_content({"contents": []}) == OK
    assert seen == ["gemini-3.8-flash", "gemini-3.5-flash"]
    assert p.model_name == "gemini-3.5-flash"
    await p.generate_content({"contents": []})
    assert seen.count("gemini-3.8-flash") == 1  # busy model skipped for a while


async def test_timeout_falls_back():
    seen: list = []
    p = provider({"gemini-3.8-flash": "timeout"}, seen)
    assert await p.generate_content({"contents": []}) == OK
    assert seen == ["gemini-3.8-flash", "gemini-3.5-flash"]


async def test_retired_pinned_model_discovers_fallbacks():
    seen: list = []
    p = provider({"gemini-2.5-flash": 404}, seen, model="gemini-2.5-flash")
    assert await p.generate_content({"contents": []}) == OK
    assert seen == ["gemini-2.5-flash", "gemini-3.8-flash"]


async def test_prefer_lite_for_fast_tasks():
    seen: list = []
    p = provider({}, seen)
    await p.generate_content({"contents": []}, prefer_lite=True)
    assert seen == ["gemini-3.5-flash-lite"]
    await p.generate_content({"contents": []})
    assert seen[-1] == "gemini-3.8-flash" and p.model_name == "gemini-3.8-flash"


async def test_bad_request_is_not_retried():
    seen: list = []
    p = provider({"gemini-3.8-flash": 400}, seen)
    with pytest.raises(AIProviderError):
        await p.generate_content({"contents": []})
    assert seen == ["gemini-3.8-flash"]


async def test_all_models_busy_gives_clear_error():
    seen: list = []
    p = provider({"gemini-3.8-flash": 503, "gemini-3.5-flash": 503, "gemini-3.5-flash-lite": 429}, seen)
    with pytest.raises(AIProviderError, match="busy"):
        await p.generate_content({"contents": []})


async def test_stream_falls_back_before_first_chunk():
    seen: list = []
    p = provider({"gemini-3.8-flash": 503}, seen)
    out = [c async for c in p.stream_response(system="s", messages=[ChatMessage("user", "x")])]
    assert out == ["ok"] and seen == ["gemini-3.8-flash", "gemini-3.5-flash"]


async def test_search_quota_does_not_block_chat():
    seen: list = []
    p = provider({"gemini-3.8-flash": 429}, seen)
    # A search request hits the quota error and blacklists the model for search...
    await p.generate_content({"contents": []}, kind="search")
    assert ("gemini-3.8-flash", "search") in p._bad_until
    # ...but normal chat still tries it first (here it's fine for chat).
    seen.clear()
    p2_routes_ok = provider({}, seen)
    p2_routes_ok._bad_until = dict(p._bad_until)
    await p2_routes_ok.generate_content({"contents": []})
    assert seen == ["gemini-3.8-flash"]


async def test_health_probe_never_blacklists():
    seen: list = []
    p = provider({"gemini-3.8-flash": "timeout", "gemini-3.5-flash-lite": "timeout"}, seen)
    await p.is_ready()
    assert p._bad_until == {}
