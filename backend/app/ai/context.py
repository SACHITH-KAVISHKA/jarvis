"""Context manager.

Assembles the message list sent to the AI provider. Phase 1 uses a bounded
window of recent messages so history never grows without limit. The interface
is designed to later fold in a conversation summary, relevant memories, user
preferences, and available tools — without changing callers.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.ai.provider import ChatMessage
from app.database.models.conversation import Message


@dataclass
class ContextWindow:
    system: str
    messages: list[ChatMessage]


class ContextManager:
    def __init__(self, *, max_messages: int = 20) -> None:
        self.max_messages = max_messages

    def build(
        self,
        *,
        system_prompt: str,
        history: list[Message],
        # Future extension points (unused in Phase 1, kept to stabilise the API):
        summary: str | None = None,
        memories: list[str] | None = None,
        preferences: dict[str, str] | None = None,
    ) -> ContextWindow:
        system = system_prompt
        # These are wired but empty in Phase 1; retrieval logic arrives later.
        if summary:
            system += f"\n\nConversation summary so far:\n{summary}"
        if memories:
            joined = "\n".join(f"- {m}" for m in memories)
            system += f"\n\nRelevant long-term memories:\n{joined}"
        if preferences:
            joined = "\n".join(f"- {k}: {v}" for k, v in preferences.items())
            system += f"\n\nUser preferences:\n{joined}"

        # Only 'user' and 'assistant' turns go to the model; tool/system rows are
        # excluded here (system content is passed separately).
        window = [m for m in history if m.role.value in ("user", "assistant")]
        window = window[-self.max_messages :]
        messages = [ChatMessage(role=m.role.value, content=m.content) for m in window]
        return ContextWindow(system=system, messages=messages)
