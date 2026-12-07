"""Minimal async Telegram Bot API client (long polling, no webhook needed).

Long polling means the bot works from a home PC behind a router — Telegram never
has to reach your machine; JARVIS asks Telegram for new messages instead.

SECURITY: the bot token is part of every request URL. httpx request logging is
silenced in `app.core.logging`, and errors here never include the URL.
"""
from __future__ import annotations

from typing import Any

import httpx

TELEGRAM_MESSAGE_LIMIT = 4096


class TelegramError(Exception):
    """Telegram API call failed. Message never contains the token."""


class TelegramClient:
    def __init__(self, token: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._files = httpx.AsyncClient(
            base_url=f"https://api.telegram.org/file/bot{token}/",
            timeout=httpx.Timeout(60.0, connect=10.0),
            transport=transport,
        )
        self._http = httpx.AsyncClient(
            base_url=f"https://api.telegram.org/bot{token}/",
            timeout=httpx.Timeout(60.0, connect=10.0),
            transport=transport,
        )

    async def _call(self, method: str, **params: Any) -> Any:
        try:
            resp = await self._http.post(method, json=params)
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method}: network error ({type(exc).__name__})") from None
        try:
            body = resp.json()
        except ValueError:
            raise TelegramError(f"{method}: HTTP {resp.status_code}") from None
        if not body.get("ok"):
            raise TelegramError(
                f"{method}: {body.get('error_code', resp.status_code)} "
                f"{body.get('description', '')}".strip()
            )
        return body["result"]

    async def get_me(self) -> dict:
        return await self._call("getMe")

    async def get_updates(self, *, offset: int | None, timeout: int = 25) -> list[dict]:
        params: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        return await self._call("getUpdates", **params)

    async def send_message(self, chat_id: int, text: str) -> None:
        # Plain text (no parse_mode): model output can't break Telegram's parser.
        for chunk in split_message(text):
            await self._call("sendMessage", chat_id=chat_id, text=chunk)

    async def send_typing(self, chat_id: int) -> None:
        await self._call("sendChatAction", chat_id=chat_id, action="typing")

    async def set_commands(self, commands: list[tuple[str, str]]) -> None:
        await self._call(
            "setMyCommands",
            commands=[{"command": c, "description": d} for c, d in commands],
        )

    async def download_file(self, file_id: str, max_bytes: int) -> bytes:
        """Download a user-sent file (e.g. a voice note) by its file_id."""
        info = await self._call("getFile", file_id=file_id)
        if info.get("file_size", 0) > max_bytes:
            raise TelegramError("getFile: file too large")
        try:
            resp = await self._files.get(info["file_path"])
        except httpx.HTTPError as exc:
            raise TelegramError(f"download: network error ({type(exc).__name__})") from None
        if resp.status_code != 200:
            raise TelegramError(f"download: HTTP {resp.status_code}")
        return resp.content

    async def aclose(self) -> None:
        await self._http.aclose()
        await self._files.aclose()


def split_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """Split long replies on paragraph/line boundaries to fit Telegram's limit."""
    text = text.strip() or "(empty reply)"
    chunks: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    chunks.append(text)
    return chunks
