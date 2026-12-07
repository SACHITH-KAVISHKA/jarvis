"""Memory repository.

Phase 1: plain relational storage and keyword filtering. No vector embeddings,
no fake semantic search — retrieval strategies are added in a later phase.
"""
from __future__ import annotations

from sqlalchemy import select

from app.database.models.memory import Memory, MemoryType
from app.database.repositories.base import BaseRepository


class MemoryRepository(BaseRepository[Memory]):
    model = Memory

    async def create(
        self, *, user_id: int, content: str, memory_type: MemoryType, importance: int = 3
    ) -> Memory:
        memory = Memory(
            user_id=user_id,
            content=content,
            memory_type=memory_type,
            importance=importance,
        )
        self.session.add(memory)
        await self.session.flush()
        return memory

    async def list_for_user(
        self, user_id: int, *, memory_type: MemoryType | None = None, limit: int = 100
    ) -> list[Memory]:
        stmt = select(Memory).where(Memory.user_id == user_id)
        if memory_type is not None:
            stmt = stmt.where(Memory.memory_type == memory_type)
        stmt = stmt.order_by(Memory.importance.desc(), Memory.updated_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def keyword_search(self, user_id: int, query: str, *, limit: int = 20) -> list[Memory]:
        """Honest keyword (LIKE) search — explicitly NOT semantic search."""
        result = await self.session.execute(
            select(Memory)
            .where(Memory.user_id == user_id, Memory.content.ilike(f"%{query}%"))
            .order_by(Memory.importance.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
