"""Telegram bot: chat with JARVIS from your phone.

Runs inside the backend process as a background task (started in the FastAPI
lifespan) and reuses exactly the same pipeline as the web app:
ConversationService -> ContextManager -> AIService -> provider. Telegram
conversations are stored in MySQL and appear in the web sidebar.

Only chat IDs listed in TELEGRAM_ALLOWED_CHAT_IDS may use the bot. Everyone else
is refused before any AI call is made, so strangers can't spend your API quota.
"""
from __future__ import annotations

import asyncio
import contextlib
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.service import AIService
from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.database.models.telegram_chat import TelegramChat
from app.integrations.telegram.client import TelegramClient, TelegramError
from app.services.conversation_service import ConversationService
from app.services.health_service import check_ai
from app.services.user_service import get_or_create_dev_user

logger = get_logger("telegram")

BotStatus = Literal["disabled", "connecting", "connected", "error"]

COMMANDS = [
    ("new", "Start a new conversation"),
    ("status", "Show JARVIS system status"),
    ("id", "Show this chat's ID"),
    ("help", "How to use JARVIS here"),
]

HELP_TEXT = (
    "JARVIS is online.\n\n"
    "Just send a message and I'll reply. Your chats are saved and also appear "
    "in the JARVIS web app.\n\n"
    "/new: start a fresh conversation\n"
    "/status: system status\n"
    "/id: show this chat's ID\n\n"
    "Type or send a voice note. I can act on your PC, e.g. "
    "\"open Spotify\", \"set the volume to 30\", \"what's on my screen?\"."
)


class TelegramBot:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        ai_service: AIService,
        client: TelegramClient | None = None,
    ) -> None:
        self._settings = settings
        self._sessions = session_factory
        self._ai = ai_service
        self._client = client or TelegramClient(settings.telegram_bot_token)
        self._offset: int | None = None
        self.status: BotStatus = "connecting"
        self.username: str | None = None

    # ------------------------------------------------------------------ loop

    async def run(self) -> None:
        """Poll Telegram forever, reconnecting with backoff on failures."""
        backoff = 2
        while True:
            try:
                if self.username is None:
                    me = await self._client.get_me()
                    self.username = me.get("username")
                    with contextlib.suppress(TelegramError):
                        await self._client.set_commands(COMMANDS)
                    logger.info("Telegram bot connected as @%s", self.username)
                self.status = "connected"
                backoff = 2
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except TelegramError as exc:
                self.status = "error"
                logger.warning("Telegram error: %s (retrying in %ss)", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
            except Exception as exc:  # never let the bot task die silently
                self.status = "error"
                logger.exception("Telegram loop crashed", extra={"error_type": type(exc).__name__})
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def notify(self, event: dict) -> None:
        """Forward a reminder/timer to every allowed chat (hub listener)."""
        if event.get("kind") != "reminder":  # e.g. desktop "sleep" signals are not for the phone
            return
        for chat_id in self._settings.telegram_allowed_ids:
            with contextlib.suppress(TelegramError):
                await self._client.send_message(chat_id, event["text"])

    async def poll_once(self) -> None:
        updates = await self._client.get_updates(offset=self._offset)
        for update in updates:
            # Advance the offset first so a failing message is never retried forever.
            self._offset = update["update_id"] + 1
            try:
                await self.handle_update(update)
            except Exception as exc:
                logger.exception(
                    "Failed to handle Telegram update", extra={"error_type": type(exc).__name__}
                )

    async def close(self) -> None:
        await self._client.aclose()

    # -------------------------------------------------------------- handling

    async def handle_update(self, update: dict) -> None:
        message = update.get("message")
        if not message:
            return
        chat_id: int = message["chat"]["id"]
        username = message.get("from", {}).get("username")
        text: str | None = message.get("text")

        if chat_id not in self._settings.telegram_allowed_ids:
            logger.warning("Refused Telegram chat %s (not in allowlist)", chat_id)
            await self._client.send_message(
                chat_id,
                "Access denied. This JARVIS is private.\n\n"
                f"Your chat ID is {chat_id}. If this is your bot, add it to "
                "TELEGRAM_ALLOWED_CHAT_IDS in backend/.env and restart JARVIS.",
            )
            return

        voice = message.get("voice") or message.get("audio")
        if not text and voice:
            text = await self._transcribe_voice(chat_id, voice)
            if not text:
                return
        if not text:
            await self._client.send_message(
                chat_id, "I can read text and voice messages. Photos and files aren't supported yet."
            )
            return

        command = text.split()[0].split("@")[0].lower() if text.startswith("/") else None
        if command in ("/start", "/help"):
            await self._client.send_message(chat_id, HELP_TEXT)
        elif command == "/id":
            await self._client.send_message(chat_id, f"This chat's ID is {chat_id}.")
        elif command == "/new":
            await self._reset_conversation(chat_id, username)
            await self._client.send_message(chat_id, "Started a new conversation.")
        elif command == "/status":
            await self._client.send_message(chat_id, await self._status_text())
        elif command:
            await self._client.send_message(chat_id, "Unknown command. Try /help.")
        else:
            await self._chat(chat_id, username, text)

    async def _transcribe_voice(self, chat_id: int, voice: dict) -> str | None:
        from app.ai.transcribe import MAX_AUDIO_BYTES, transcribe

        if self._ai.gemini is None:
            await self._client.send_message(chat_id, "Voice notes need the Gemini AI provider.")
            return None
        if voice.get("duration", 0) > 120:
            await self._client.send_message(chat_id, "Please keep voice notes under two minutes.")
            return None
        try:
            audio = await self._client.download_file(voice["file_id"], MAX_AUDIO_BYTES)
            text = await transcribe(self._ai.gemini, audio, voice.get("mime_type") or "audio/ogg")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Voice note failed: %s", type(exc).__name__)
            await self._client.send_message(chat_id, "Sorry, I couldn't process that voice note.")
            return None
        if not text:
            await self._client.send_message(chat_id, "I couldn't make out any words in that voice note.")
            return None
        await self._client.send_message(chat_id, f"🎙 “{text}”")
        return text

    async def _status_text(self) -> str:
        ai = await check_ai(self._ai)
        return (
            "JARVIS status\n"
            "Backend: online\n"
            "Telegram: connected\n"
            f"AI: {self._ai.provider_name} ({ai})\n"
            f"Model: {self._ai.model_name}"
        )

    async def _link(self, session: AsyncSession, chat_id: int, username: str | None) -> TelegramChat:
        result = await session.execute(
            select(TelegramChat).where(TelegramChat.chat_id == chat_id)
        )
        link = result.scalar_one_or_none()
        if link is None:
            user_id = await get_or_create_dev_user(session)
            link = TelegramChat(user_id=user_id, chat_id=chat_id, username=username)
            session.add(link)
            await session.flush()
        return link

    async def _reset_conversation(self, chat_id: int, username: str | None) -> None:
        async with self._sessions() as session:
            link = await self._link(session, chat_id, username)
            link.conversation_id = None
            await session.commit()

    async def _chat(self, chat_id: int, username: str | None, text: str) -> None:
        typing = asyncio.create_task(self._keep_typing(chat_id))
        try:
            reply = await self._generate(chat_id, username, text)
        finally:
            typing.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await typing
        await self._client.send_message(chat_id, reply)

    async def _generate(self, chat_id: int, username: str | None, text: str) -> str:
        async with self._sessions() as session:
            link = await self._link(session, chat_id, username)
            user_id, conversation_id = link.user_id, link.conversation_id
            await session.commit()

            service = ConversationService(session, self._ai)
            try:
                convo, _, is_first = await service.prepare_user_turn(
                    user_id=user_id, conversation_id=conversation_id, content=text
                )
            except NotFoundError:  # conversation was deleted in the web UI
                convo, _, is_first = await service.prepare_user_turn(
                    user_id=user_id, conversation_id=None, content=text
                )

            if link.conversation_id != convo.id:
                link.conversation_id = convo.id
                await session.commit()

            parts: list[str] = []
            async for event in service.stream_turn(
                conversation=convo, is_first_turn=is_first, channel="telegram"
            ):
                if event["type"] == "chunk":
                    parts.append(event["text"])
                elif event["type"] == "error":
                    return event["message"]
            return "".join(parts)

    async def _keep_typing(self, chat_id: int) -> None:
        """Telegram's "typing…" indicator lasts ~5s, so refresh it while working."""
        while True:
            with contextlib.suppress(TelegramError):
                await self._client.send_typing(chat_id)
            await asyncio.sleep(4)
