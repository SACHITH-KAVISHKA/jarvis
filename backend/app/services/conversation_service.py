"""ConversationService — orchestrates the chat flow with correct transactions.

Flow:
    persist user message  ->  stream AI response  ->  persist assistant message

Streaming is special: the user message is committed first (so it is never lost
if the client disconnects mid-stream), then the assistant message is persisted
only once generation finishes. A cancelled/partial stream still saves whatever
text was produced, so history stays consistent.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.database.models.conversation import Conversation, Message, MessageRole
from app.database.repositories.conversation_repository import ConversationRepository

logger = get_logger("conversation")

_DEFAULT_TITLE = "New conversation"


class ConversationService:
    def __init__(self, session: AsyncSession, ai_service: AIService) -> None:
        self.session = session
        self.repo = ConversationRepository(session)
        self.ai = ai_service

    async def _get_owned(self, conversation_id: int, user_id: int) -> Conversation:
        convo = await self.repo.get_for_user(conversation_id, user_id)
        if convo is None:
            raise NotFoundError("Conversation not found")
        return convo

    async def get_or_create(
        self, *, user_id: int, conversation_id: int | None
    ) -> Conversation:
        if conversation_id is not None:
            return await self._get_owned(conversation_id, user_id)
        return await self.repo.create(user_id=user_id, title=_DEFAULT_TITLE)

    async def prepare_user_turn(
        self, *, user_id: int, conversation_id: int | None, content: str
    ) -> tuple[Conversation, Message, bool]:
        """Create the conversation if needed and persist the user message.

        Returns (conversation, user_message, is_first_turn). Committed immediately
        so the user's message survives a mid-stream disconnect.
        """
        convo = await self.get_or_create(user_id=user_id, conversation_id=conversation_id)
        is_first_turn = (await self.repo.count_messages(convo.id)) == 0
        user_message = await self.repo.add_message(
            conversation_id=convo.id, role=MessageRole.user, content=content
        )
        await self.session.commit()
        await self.session.refresh(user_message)
        return convo, user_message, is_first_turn

    async def _response_style(self, user_id: int) -> str:
        """The user's saved response style (Settings -> AI), default 'balanced'."""
        import json

        from app.database.repositories.preference_repository import PreferenceRepository

        pref = await PreferenceRepository(self.session).get_by_key(user_id, "ai")
        if pref is None:
            return "balanced"
        try:
            return json.loads(pref.value).get("response_style", "balanced")
        except (ValueError, AttributeError):
            return "balanced"

    async def stream_turn(
        self,
        *,
        conversation: Conversation,
        is_first_turn: bool,
        channel: str = "web",
    ) -> AsyncIterator[dict]:
        """Yield streaming events, then persist the assistant reply.

        Event shapes (consumed by the SSE endpoint):
            {"type": "title", "title": str}
            {"type": "chunk", "text": str}
            {"type": "done",  "message_id": int}
            {"type": "error", "message": str}
        """
        # Auto-title on the first turn only (never on every message).
        if is_first_turn:
            first_msgs = await self.repo.recent_messages(conversation.id, limit=1)
            if first_msgs:
                title = await self.ai.generate_title(first_msgs[0].content)
                # Explicit UPDATE (not ORM dirty-tracking) so the change reliably
                # persists during the streaming response's session lifecycle.
                from sqlalchemy import update

                await self.session.execute(
                    update(Conversation)
                    .where(Conversation.id == conversation.id)
                    .values(title=title)
                )
                await self.session.commit()
                conversation.title = title
                yield {"type": "title", "title": title}

        history = await self.repo.recent_messages(conversation.id, limit=40)
        collected: list[str] = []
        try:
            style = await self._response_style(conversation.user_id)
            if self.ai.tools_enabled:
                # Agent mode: JARVIS may act on the PC via tools before answering.
                async for event in self._agent_turn(conversation, history, style, channel):
                    if event["type"] == "chunk":
                        collected.append(event["text"])
                    yield event
            else:
                async for chunk in self.ai.stream_reply(
                    history, response_style=style, channel=channel
                ):
                    collected.append(chunk)
                    yield {"type": "chunk", "text": chunk}
        except Exception as exc:
            logger.error(
                "AI streaming failed", extra={"error_type": type(exc).__name__}
            )
            # Persist whatever partial text exists so nothing is silently lost.
            if collected:
                await self._persist_assistant(conversation.id, "".join(collected))
            not_configured = "not configured" in str(exc)
            yield {
                "type": "error",
                "message": (
                    "No AI API key is configured yet. Add AI_API_KEY to backend/.env "
                    "and restart JARVIS."
                    if not_configured
                    else "I couldn't reach the AI service right now. Please try again."
                ),
            }
            return

        assistant_text = "".join(collected).strip()
        if not assistant_text:
            yield {
                "type": "error",
                "message": "The AI service returned an empty response. Please try again.",
            }
            return

        message = await self._persist_assistant(conversation.id, assistant_text)
        yield {"type": "done", "message_id": message.id}

    async def _agent_turn(
        self, conversation: Conversation, history: list[Message], style: str, channel: str
    ) -> AsyncIterator[dict]:
        """Run one agent turn; yields `action` events then the answer as a chunk."""
        import json

        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.tools.base import ToolContext

        ctx = ToolContext(
            user_id=conversation.user_id,
            settings=self.ai.settings,
            # Tools use their own short sessions on the same engine.
            session_factory=async_sessionmaker(self.session.bind, expire_on_commit=False),
            gemini=self.ai.gemini,
            channel=channel,
        )
        last = history[-1] if history else None
        user_text = last.content if last is not None and last.role == MessageRole.user else ""
        result = await self.ai.run_agent(
            conversation_id=conversation.id,
            history=history,
            user_text=user_text,
            ctx=ctx,
            response_style=style,
        )
        for action in result.actions:
            # Saved as `tool` messages so the history shows what was really done.
            await self.repo.add_message(
                conversation_id=conversation.id,
                role=MessageRole.tool,
                content=json.dumps(
                    {"tool": action.tool, "status": action.status, "summary": action.summary}
                ),
            )
            yield action.to_event()
        if result.actions:
            await self.session.commit()
        yield {"type": "chunk", "text": result.text}

    async def _persist_assistant(self, conversation_id: int, content: str) -> Message:
        message = await self.repo.add_message(
            conversation_id=conversation_id,
            role=MessageRole.assistant,
            content=content,
        )
        # Touch the conversation so it sorts to the top of the sidebar. Adding a
        # child message does not update the parent row on its own.
        await self._touch(conversation_id)
        await self.session.commit()
        await self.session.refresh(message)
        return message

    async def _touch(self, conversation_id: int) -> None:
        from sqlalchemy import func, update

        await self.session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(updated_at=func.now())
        )
