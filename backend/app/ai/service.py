"""AIService — the single seam the application uses to talk to any model.

Callers depend on this class, not on a provider SDK. It owns prompt selection,
context assembly, streaming, and a short title-generation helper.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

from app.ai.context import ContextManager
from app.ai.prompts import build_runtime_context, build_system_prompt, build_title_prompt
from app.ai.provider import AIProvider, ChatMessage, GeminiProvider, build_provider
from app.core.config import Settings, settings as default_settings
from app.core.logging import get_logger
from app.database.models.conversation import Message

logger = get_logger("ai.service")

if TYPE_CHECKING:  # pragma: no cover
    from app.agent.agent import AgentResult, AgentService
    from app.tools.base import ToolContext


class AIService:
    def __init__(
        self,
        *,
        provider: AIProvider | None = None,
        settings: Settings | None = None,
        context_manager: ContextManager | None = None,
        agent_registry=None,
    ) -> None:
        self._settings = settings or default_settings
        self._provider = provider or build_provider(self._settings)
        self._context = context_manager or ContextManager()
        self.agent_service: AgentService | None = self._build_agent(agent_registry)

    def _build_agent(self, registry) -> "AgentService | None":
        """Real actions need function calling, implemented for Gemini."""
        if not isinstance(self._provider, GeminiProvider):
            return None
        from app.agent.agent import Agent, AgentService
        from app.tools.registry import default_registry

        registry = registry if registry is not None else default_registry()
        if registry.is_empty():
            return None
        return AgentService(Agent(gemini=self._provider, registry=registry, settings=self._settings))

    @property
    def gemini(self) -> GeminiProvider | None:
        return self._provider if isinstance(self._provider, GeminiProvider) else None

    @property
    def tools_enabled(self) -> bool:
        return self.agent_service is not None

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def provider_name(self) -> str:
        return self._provider.name

    @property
    def model_name(self) -> str:
        """The model actually in use (e.g. the auto-selected Gemini model)."""
        return getattr(self._provider, "model_name", self._settings.ai_model)

    async def is_ready(self) -> bool:
        try:
            return await self._provider.is_ready()
        except Exception:  # pragma: no cover - defensive
            return False

    async def stream_reply(
        self,
        history: list[Message],
        *,
        response_style: str = "balanced",
        channel: str = "web",
    ) -> AsyncIterator[str]:
        system = build_system_prompt(
            tools_enabled=False, address_as=self._settings.address_as
        ) + "\n\n" + build_runtime_context(
            response_style=response_style, channel=channel
        )
        window = self._context.build(system_prompt=system, history=history)
        async for chunk in self._provider.stream_response(
            system=window.system, messages=window.messages
        ):
            yield chunk

    async def run_agent(
        self,
        *,
        conversation_id: int,
        history: list[Message],
        user_text: str,
        ctx: "ToolContext",
        response_style: str = "balanced",
    ) -> "AgentResult":
        """One agent turn: may call tools on this PC; returns final text + actions."""
        from app.tools.builtin.assistant import load_memories

        assert self.agent_service is not None
        system = build_system_prompt(
            tools_enabled=True, address_as=self._settings.address_as
        ) + "\n\n" + build_runtime_context(response_style=response_style, channel=ctx.channel)
        memories = await load_memories(ctx)
        window = self._context.build(system_prompt=system, history=history, memories=memories)
        return await self.agent_service.handle(
            conversation_id=conversation_id,
            user_text=user_text,
            system=window.system,
            messages=window.messages,
            ctx=ctx,
        )

    async def generate_title(self, first_user_message: str) -> str:
        """Short title from the first message. Falls back to a trimmed snippet."""
        prompt = build_title_prompt(first_user_message)
        try:
            raw = await self._provider.generate_response(
                system="You write concise conversation titles.",
                messages=[ChatMessage(role="user", content=prompt)],
            )
            title = raw.strip().strip('"').splitlines()[0][:80] if raw.strip() else ""
        except Exception:  # pragma: no cover - provider issues shouldn't block chat
            logger.warning("Title generation failed; using fallback")
            title = ""
        if not title or self._provider.name == "mock":
            # Mock provider can't produce a meaningful title — derive one honestly.
            snippet = " ".join(first_user_message.strip().split())[:40]
            title = snippet or "New conversation"
        return title
