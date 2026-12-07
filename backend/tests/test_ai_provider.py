import pytest

from app.ai.provider import MockProvider, build_provider
from app.ai.service import AIService
from app.core.config import Settings
from tests.conftest import StubProvider

pytestmark = pytest.mark.asyncio


async def test_mock_provider_streams_and_is_ready():
    provider = MockProvider()
    assert await provider.is_ready() is True
    chunks = [c async for c in provider.stream_response(system="s", messages=[])]
    assert "".join(chunks).strip() != ""


async def test_build_provider_defaults_to_mock():
    settings = Settings(ai_provider="mock")
    assert build_provider(settings).name == "mock"


async def test_build_provider_selects_named_provider():
    assert build_provider(Settings(ai_provider="anthropic")).name == "anthropic"
    assert build_provider(Settings(ai_provider="openai")).name == "openai"


async def test_provider_not_ready_reported():
    service = AIService(provider=StubProvider(ready=False))
    assert await service.is_ready() is False


async def test_chat_handles_provider_failure_gracefully(client, session_factory):
    """When the provider errors mid-stream, the SSE stream emits a clean error
    event and does not crash — the user never sees a stack trace."""
    import json

    from app.ai.service import AIService
    from app.api.dependencies import get_ai_service
    from app.main import app

    app.dependency_overrides[get_ai_service] = lambda: AIService(
        provider=StubProvider(fail=True)
    )
    try:
        async with client.stream(
            "POST", "/api/chat/stream", json={"message": "hi"}
        ) as resp:
            assert resp.status_code == 200
            events = [
                json.loads(line[6:])
                async for line in resp.aiter_lines()
                if line.startswith("data: ")
            ]
        assert any(e["type"] == "error" for e in events)
        assert not any(e["type"] == "done" for e in events)
    finally:
        app.dependency_overrides.pop(get_ai_service, None)
