"""Conversation and message repository.

Queries are always scoped by `user_id` so one user can never read another's
data, and are paginated so large histories never load in full.
"""
from __future__ import annotations

from sqlalchemy import delete, func, select

from app.database.models.conversation import Conversation, Message, MessageRole
from app.database.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    model = Conversation

    async def get_for_user(self, conversation_id: int, user_id: int) -> Conversation | None:
        result = await self.session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def list_for_user(
        self, user_id: int, *, limit: int = 50, offset: int = 0, search: str | None = None
    ) -> list[Conversation]:
        stmt = select(Conversation).where(Conversation.user_id == user_id)
        if search:
            stmt = stmt.where(Conversation.title.ilike(f"%{search}%"))
        stmt = (
            stmt.order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_user(self, user_id: int, *, search: str | None = None) -> int:
        stmt = select(func.count(Conversation.id)).where(Conversation.user_id == user_id)
        if search:
            stmt = stmt.where(Conversation.title.ilike(f"%{search}%"))
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def create(self, *, user_id: int, title: str) -> Conversation:
        conversation = Conversation(user_id=user_id, title=title)
        self.session.add(conversation)
        await self.session.flush()
        return conversation

    # ---- Messages ----

    async def add_message(
        self, *, conversation_id: int, role: MessageRole, content: str
    ) -> Message:
        message = Message(conversation_id=conversation_id, role=role, content=content)
        self.session.add(message)
        await self.session.flush()
        return message

    async def list_messages(
        self, conversation_id: int, *, limit: int = 100, offset: int = 0
    ) -> list[Message]:
        result = await self.session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def recent_messages(
        self, conversation_id: int, *, limit: int = 20
    ) -> list[Message]:
        """Most recent messages, returned in chronological order."""
        result = await self.session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(limit)
        )
        rows = list(result.scalars().all())
        rows.reverse()
        return rows

    async def count_messages(self, conversation_id: int) -> int:
        result = await self.session.execute(
            select(func.count(Message.id)).where(
                Message.conversation_id == conversation_id
            )
        )
        return int(result.scalar_one())

    async def delete_conversation(self, conversation: Conversation) -> None:
        # Explicit message delete keeps behaviour identical regardless of whether
        # the MySQL FK cascade is present.
        await self.session.execute(
            delete(Message).where(Message.conversation_id == conversation.id)
        )
        await self.session.delete(conversation)
