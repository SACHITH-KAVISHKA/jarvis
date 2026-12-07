"""Chat request/response schemas."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.conversation import MessageRead


class ChatRequest(BaseModel):
    # If conversation_id is omitted, a new conversation is created.
    conversation_id: int | None = None
    message: str = Field(min_length=1, max_length=32_000)
    # "voice" = the question was spoken and the reply will be read aloud, so the
    # model is asked for speech-friendly answers (no Markdown, lists or code).
    channel: Literal["web", "voice"] = "web"


class ChatResponse(BaseModel):
    """Non-streaming chat result."""

    conversation_id: int
    user_message: MessageRead
    assistant_message: MessageRead
    title: str
