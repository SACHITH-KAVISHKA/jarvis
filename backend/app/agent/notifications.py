"""In-process notification hub (timers, reminders).

Producers call `hub.publish(...)`. Consumers:
- the desktop app long-polls GET /api/agent/events and speaks them,
- the Telegram bot subscribes and messages the allowed chats.

Notifications live in memory only: pending timers do not survive a restart.
"""
from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

Listener = Callable[[dict[str, Any]], Awaitable[None]]


class NotificationHub:
    def __init__(self, maxlen: int = 200) -> None:
        self._events: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._next_id = 1
        self._changed = asyncio.Event()
        self._listeners: list[Listener] = []
        self._tasks: set[asyncio.Task] = set()

    @property
    def last_id(self) -> int:
        return self._next_id - 1

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def unsubscribe(self, listener: Listener) -> None:
        with contextlib.suppress(ValueError):
            self._listeners.remove(listener)

    async def publish(self, kind: str, text: str) -> dict[str, Any]:
        event = {
            "id": self._next_id,
            "kind": kind,
            "text": text,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._next_id += 1
        self._events.append(event)
        self._changed.set()
        self._changed = asyncio.Event()
        for listener in list(self._listeners):
            self.spawn(listener(event))
        return event

    def since(self, after: int) -> list[dict[str, Any]]:
        return [e for e in self._events if e["id"] > after]

    async def wait(self, after: int, timeout: float) -> list[dict[str, Any]]:
        """Long-poll: return events newer than `after`, waiting up to `timeout`."""
        events = self.since(after)
        if events:
            return events
        changed = self._changed
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(changed.wait(), timeout)
        return self.since(after)

    def spawn(self, coro: Awaitable[Any]) -> asyncio.Task:
        """Keep a strong reference so background tasks aren't garbage-collected."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task


hub = NotificationHub()
