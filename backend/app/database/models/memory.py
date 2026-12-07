"""Memory model — foundation only.

Phase 1 stores structured long-term memories but does NOT implement vector
embeddings or semantic search. `memory_type` and `importance` are captured now
so retrieval strategies can be added later without a migration.
"""
from __future__ import annotations

import enum

from sqlalchemy import Enum, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base, TimestampMixin


class MemoryType(str, enum.Enum):
    preference = "preference"
    fact = "fact"
    goal = "goal"
    project = "project"
    routine = "routine"
    important_event = "important_event"


class Memory(Base, TimestampMixin):
    __tablename__ = "memories"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    memory_type: Mapped[MemoryType] = mapped_column(Enum(MemoryType), nullable=False)
    # 1 (low) .. 5 (critical). Used later to rank memories for context injection.
    importance: Mapped[int] = mapped_column(Integer, default=3, nullable=False)

    __table_args__ = (
        Index("ix_memories_user_type", "user_id", "memory_type"),
    )
