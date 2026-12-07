import json

import pytest

pytestmark = pytest.mark.asyncio


async def test_chat_persists_turn(client):
    resp = await client.post("/api/chat", json={"message": "Hello there"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_message"]["content"] == "Hello there"
    assert body["assistant_message"]["content"] == "Test reply."
    assert body["assistant_message"]["role"] == "assistant"

    # Messages are persisted and retrievable.
    cid = body["conversation_id"]
    msgs = (await client.get(f"/api/conversations/{cid}/messages")).json()["items"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]


async def test_chat_continues_existing_conversation(client):
    first = (await client.post("/api/chat", json={"message": "one"})).json()
    cid = first["conversation_id"]
    await client.post("/api/chat", json={"conversation_id": cid, "message": "two"})
    msgs = (await client.get(f"/api/conversations/{cid}/messages")).json()["items"]
    assert len(msgs) == 4  # two user + two assistant


async def test_chat_validation_rejects_empty_message(client):
    resp = await client.post("/api/chat", json={"message": ""})
    assert resp.status_code == 422


async def test_chat_stream_emits_events(client):
    async with client.stream(
        "POST", "/api/chat/stream", json={"message": "stream please"}
    ) as resp:
        assert resp.status_code == 200
        events = []
        async for line in resp.aiter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    types = [e["type"] for e in events]
    assert "meta" in types
    assert "chunk" in types
    assert types[-1] == "done"
    text = "".join(e["text"] for e in events if e["type"] == "chunk")
    assert text == "Test reply."


async def test_voice_channel_reaches_the_model(client):
    from app.ai.provider import AIProvider
    from app.ai.service import AIService
    from app.api.dependencies import get_ai_service
    from app.main import app

    seen: dict = {}

    class Capture(AIProvider):
        name = "capture"

        async def is_ready(self):
            return True

        async def stream_response(self, *, system, messages):
            seen["system"] = system
            yield "ok"

    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=Capture())
    try:
        resp = await client.post("/api/chat", json={"message": "hi", "channel": "voice"})
        assert resp.status_code == 200
        assert "read aloud" in seen["system"]
        assert "Current local date and time" in seen["system"]

        await client.post("/api/chat", json={"message": "hi"})
        assert "renders Markdown" in seen["system"]  # default web channel
    finally:
        app.dependency_overrides.pop(get_ai_service, None)


async def test_unknown_channel_rejected(client):
    resp = await client.post("/api/chat", json={"message": "hi", "channel": "fax"})
    assert resp.status_code == 422
