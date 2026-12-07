"""Chat endpoints — non-streaming JSON and streaming SSE."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.api.dependencies import get_ai_service, get_current_user_id, get_db
from app.core.exceptions import AIProviderError
from app.core.logging import get_logger
from app.database.models.conversation import Message
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.conversation import MessageRead
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/chat", tags=["chat"])
logger = get_logger("api.chat")


def _sse(event: dict) -> str:
    """Serialize one Server-Sent Event `data:` line."""
    return f"data: {json.dumps(event)}\n\n"


@router.post("", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> ChatResponse:
    """Non-streaming chat: persists the turn and returns the full reply."""
    service = ConversationService(session, ai_service)
    convo, user_message, is_first = await service.prepare_user_turn(
        user_id=user_id, conversation_id=body.conversation_id, content=body.message
    )

    assistant_id: int | None = None
    async for event in service.stream_turn(
        conversation=convo, is_first_turn=is_first, channel=body.channel
    ):
        if event["type"] == "done":
            assistant_id = event["message_id"]
        elif event["type"] == "error":
            raise AIProviderError(event["message"])

    assistant_message = await session.get(Message, assistant_id)
    return ChatResponse(
        conversation_id=convo.id,
        user_message=MessageRead.model_validate(user_message),
        assistant_message=MessageRead.model_validate(assistant_message),
        title=convo.title,
    )


@router.post("/stream")
async def chat_stream(
    body: ChatRequest,
    request: Request,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> StreamingResponse:
    """Streaming chat over Server-Sent Events.

    Emits: `meta` (ids), `title` (first turn), `chunk` (text deltas), `done`,
    and `error`. The user message is committed before streaming begins, so a
    client disconnect never loses it; the client can send an Abort by closing
    the connection (handled via request.is_disconnected()).
    """
    service = ConversationService(session, ai_service)
    convo, user_message, is_first = await service.prepare_user_turn(
        user_id=user_id, conversation_id=body.conversation_id, content=body.message
    )

    async def event_stream() -> AsyncIterator[str]:
        # Tell the client which conversation/message this is up front.
        yield _sse(
            {
                "type": "meta",
                "conversation_id": convo.id,
                "user_message_id": user_message.id,
            }
        )
        try:
            async for event in service.stream_turn(
                conversation=convo, is_first_turn=is_first, channel=body.channel
            ):
                if await request.is_disconnected():
                    logger.info("Client disconnected; stopping stream")
                    break
                yield _sse(event)
        except Exception as exc:  # pragma: no cover - defensive catch-all
            logger.error(
                "Unhandled error during chat stream",
                extra={"error_type": type(exc).__name__},
            )
            yield _sse(
                {
                    "type": "error",
                    "message": "I couldn't reach the AI service right now. Please try again.",
                }
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
