"""Conversation and message schemas.

API responses use these Pydantic models — never raw ORM objects.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.database.models.conversation import MessageRole
from app.schemas.common import ORMModel


class MessageRead(ORMModel):
    id: int
    conversation_id: int
    role: MessageRole
    content: str
    created_at: datetime


class ConversationRead(ORMModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationRead):
    messages: list[MessageRead] = Field(default_factory=list)


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
