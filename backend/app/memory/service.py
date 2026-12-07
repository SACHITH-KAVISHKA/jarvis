"""MemoryService — domain API over the memory repository.

Deliberately conservative for Phase 1:
- Does NOT automatically persist every conversation as memory.
- Does NOT claim semantic search it cannot perform.
Only explicit calls create memories, keeping the store meaningful.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.memory import Memory, MemoryType
from app.memory.repository import MemoryRepository


class MemoryService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = MemoryRepository(session)

    async def save_memory(
        self, *, user_id: int, content: str, memory_type: MemoryType, importance: int = 3
    ) -> Memory:
        importance = max(1, min(5, importance))
        return await self._repo.create(
            user_id=user_id,
            content=content,
            memory_type=memory_type,
            importance=importance,
        )

    async def list_memories(
        self, user_id: int, *, memory_type: MemoryType | None = None
    ) -> list[Memory]:
        return await self._repo.list_for_user(user_id, memory_type=memory_type)

    async def search_memory(self, user_id: int, query: str) -> list[Memory]:
        return await self._repo.keyword_search(user_id, query)

    async def update_memory(
        self, memory: Memory, *, content: str | None = None, importance: int | None = None
    ) -> Memory:
        if content is not None:
            memory.content = content
        if importance is not None:
            memory.importance = max(1, min(5, importance))
        return memory

    async def delete_memory(self, memory: Memory) -> None:
        await self._repo.delete(memory)
