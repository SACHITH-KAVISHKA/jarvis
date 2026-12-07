"""Telegram bot tests with a fake client — no network, real DB pipeline."""
from sqlalchemy import select

from app.ai.service import AIService
from app.core.config import Settings
from app.database.models.conversation import Conversation, Message
from app.database.models.telegram_chat import TelegramChat
from app.integrations.telegram.bot import TelegramBot
from app.integrations.telegram.client import split_message
from tests.conftest import StubProvider

OWNER = 111


class FakeClient:
    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))

    async def send_typing(self, chat_id):
        pass

    async def aclose(self):
        pass


def _update(chat_id: int, text: str | None = None, update_id: int = 1) -> dict:
    msg = {"chat": {"id": chat_id}, "from": {"username": "tony"}}
    if text is not None:
        msg["text"] = text
    return {"update_id": update_id, "message": msg}


def _bot(session_factory, client) -> TelegramBot:
    settings = Settings(telegram_bot_token="x", telegram_allowed_chat_ids=str(OWNER))
    return TelegramBot(
        settings=settings,
        session_factory=session_factory,
        ai_service=AIService(provider=StubProvider()),
        client=client,
    )


async def test_stranger_is_refused_without_ai_call(session_factory):
    client = FakeClient()
    await _bot(session_factory, client).handle_update(_update(999, "hello"))
    assert len(client.sent) == 1
    assert "Access denied" in client.sent[0][1] and "999" in client.sent[0][1]
    async with session_factory() as s:
        assert (await s.execute(select(Message))).scalars().all() == []


async def test_owner_message_gets_ai_reply_and_is_persisted(session_factory):
    client = FakeClient()
    bot = _bot(session_factory, client)
    await bot.handle_update(_update(OWNER, "hi jarvis"))
    await bot.handle_update(_update(OWNER, "and again", update_id=2))

    assert [t for _, t in client.sent] == ["Test reply.", "Test reply."]
    async with session_factory() as s:
        link = (await s.execute(select(TelegramChat))).scalar_one()
        msgs = (await s.execute(select(Message))).scalars().all()
        convos = (await s.execute(select(Conversation))).scalars().all()
    assert link.chat_id == OWNER and link.conversation_id is not None
    assert len(convos) == 1  # both messages continue the same conversation
    assert [m.role.value for m in msgs] == ["user", "assistant", "user", "assistant"]


async def test_new_command_starts_fresh_conversation(session_factory):
    client = FakeClient()
    bot = _bot(session_factory, client)
    await bot.handle_update(_update(OWNER, "first"))
    await bot.handle_update(_update(OWNER, "/new", update_id=2))
    await bot.handle_update(_update(OWNER, "second", update_id=3))
    async with session_factory() as s:
        convos = (await s.execute(select(Conversation))).scalars().all()
    assert len(convos) == 2


async def test_commands_and_non_text(session_factory):
    client = FakeClient()
    bot = _bot(session_factory, client)
    await bot.handle_update(_update(OWNER, "/id"))
    await bot.handle_update(_update(OWNER, None, update_id=2))  # e.g. a photo
    await bot.handle_update(_update(OWNER, "/status", update_id=3))
    texts = [t for _, t in client.sent]
    assert str(OWNER) in texts[0]
    assert "voice" in texts[1]
    assert "AI: stub" in texts[2]


def test_split_message_respects_limit():
    long = ("word " * 2000).strip()
    parts = split_message(long, limit=4096)
    assert all(len(p) <= 4096 for p in parts)
    assert " ".join(parts).split() == long.split()


async def test_voice_note_is_transcribed_and_answered(session_factory, monkeypatch):
    import json

    import httpx

    from app.ai.provider import GeminiProvider

    class VoiceClient(FakeClient):
        async def download_file(self, file_id, max_bytes):
            assert file_id == "VOICE1"
            return b"OggS-fake-audio"

    def gemini(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        part = body["contents"][0]["parts"][0]
        assert part["inlineData"]["mimeType"] == "audio/ogg"
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hello jarvis"}]}}]})

    settings = Settings(telegram_bot_token="x", telegram_allowed_chat_ids=str(OWNER),
                        ai_provider="gemini", ai_model="gemini-test", ai_api_key="k")
    ai = AIService(provider=StubProvider(), settings=settings)
    fake_gemini = GeminiProvider(settings, transport=httpx.MockTransport(gemini))
    # Transcription uses Gemini; the reply itself comes from the stub chat provider.
    monkeypatch.setattr(AIService, "gemini", property(lambda self: fake_gemini))
    client = VoiceClient()
    bot = TelegramBot(settings=settings, session_factory=session_factory, ai_service=ai, client=client)
    update = {"update_id": 1, "message": {"chat": {"id": OWNER}, "from": {},
              "voice": {"file_id": "VOICE1", "duration": 3, "mime_type": "audio/ogg"}}}
    await bot.handle_update(update)
    texts = [t for _, t in client.sent]
    assert texts[0] == "🎙 “hello jarvis”"
    assert texts[1] == "Test reply."
