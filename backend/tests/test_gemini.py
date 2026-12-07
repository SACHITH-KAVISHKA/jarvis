"""GeminiProvider tests using httpx.MockTransport — no network, no real key."""
import json

import httpx
import pytest

from app.ai.provider import ChatMessage, GeminiProvider, build_provider
from app.core.config import Settings
from app.core.exceptions import AIProviderError


def _settings(**kw) -> Settings:
    base = dict(ai_provider="gemini", ai_model="gemini-2.5-flash", ai_api_key="test-key")
    base.update(kw)
    return Settings(**base)


def _sse(*chunks: dict) -> bytes:
    return "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in chunks).encode()


def test_factory_builds_gemini():
    assert build_provider(_settings()).name == "gemini"


async def test_streams_text_and_skips_thoughts():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {"candidates": [{"content": {"parts": [{"text": "plan", "thought": True}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "Hello "}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "there."}]}}]},
            ),
        )

    provider = GeminiProvider(_settings(), transport=httpx.MockTransport(handler))
    out = [
        c
        async for c in provider.stream_response(
            system="sys",
            messages=[
                ChatMessage("user", "hi"),
                ChatMessage("assistant", "hey"),
                ChatMessage("user", "again"),
            ],
        )
    ]

    assert "".join(out) == "Hello there."  # internal "thought" part never surfaces
    assert ":streamGenerateContent" in seen["url"] and "alt=sse" in seen["url"]
    assert "test-key" not in seen["url"]  # key goes in a header, not the URL
    assert seen["key"] == "test-key"
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model", "user"]
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"


async def test_http_error_raises_provider_error():
    transport = httpx.MockTransport(lambda r: httpx.Response(403, json={"error": {}}))
    provider = GeminiProvider(_settings(), transport=transport)
    with pytest.raises(AIProviderError):
        async for _ in provider.stream_response(system="s", messages=[ChatMessage("user", "x")]):
            pass


async def test_missing_key_not_ready():
    assert await GeminiProvider(_settings(ai_api_key="")).is_ready() is False


async def test_ready_check_sends_a_real_request_and_caches():
    # A model can be listed yet overloaded, so readiness = a tiny real request.
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "pong"}]}}]})

    provider = GeminiProvider(_settings(), transport=httpx.MockTransport(handler))
    assert await provider.is_ready() is True
    assert await provider.is_ready() is True  # cached
    assert calls == ["/v1beta/models/gemini-2.5-flash:generateContent"]


async def test_invalid_key_not_ready():
    transport = httpx.MockTransport(lambda r: httpx.Response(400, json={}))
    assert await GeminiProvider(_settings(), transport=transport).is_ready() is False


def test_auto_picks_newest_stable_flash():
    models = [
        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.10-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-9-flash-preview", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-9-flash-lite", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-9-pro", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-9-flash", "supportedGenerationMethods": ["embedContent"]},
    ]
    # 3.10 > 3.8 numerically, previews/lite/pro/non-generate models are ignored.
    assert GeminiProvider._pick_flash(models) == "gemini-3.10-flash"


async def test_auto_model_resolved_before_streaming():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}
            ]})
        return httpx.Response(200, content=_sse(
            {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}))

    provider = GeminiProvider(_settings(ai_model="auto"), transport=httpx.MockTransport(handler))
    assert provider.model_name == "auto"
    out = [c async for c in provider.stream_response(system="s", messages=[ChatMessage("user", "x")])]
    assert out == ["ok"]
    assert provider.model_name == "gemini-3.8-flash"
    assert paths[-1] == "/v1beta/models/gemini-3.8-flash:streamGenerateContent"
