"""Conversation management endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user_id, get_db
from app.core.exceptions import NotFoundError
from app.database.repositories.conversation_repository import ConversationRepository
from app.schemas.common import Page
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationRead,
    ConversationUpdate,
    MessageRead,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=Page[ConversationRead])
async def list_conversations(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None, max_length=255),
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> Page[ConversationRead]:
    repo = ConversationRepository(session)
    items = await repo.list_for_user(user_id, limit=limit, offset=offset, search=search)
    total = await repo.count_for_user(user_id, search=search)
    return Page(
        items=[ConversationRead.model_validate(c) for c in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ConversationRead, status_code=201)
async def create_conversation(
    body: ConversationCreate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> ConversationRead:
    repo = ConversationRepository(session)
    convo = await repo.create(user_id=user_id, title=body.title or "New conversation")
    await session.commit()
    await session.refresh(convo)
    return ConversationRead.model_validate(convo)


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> ConversationDetail:
    repo = ConversationRepository(session)
    convo = await repo.get_for_user(conversation_id, user_id)
    if convo is None:
        raise NotFoundError("Conversation not found")
    messages = await repo.list_messages(conversation_id, limit=200)
    # Build explicitly from scalar columns so the lazy `messages` relationship is
    # never touched in async context (which would raise a greenlet error).
    return ConversationDetail(
        id=convo.id,
        title=convo.title,
        created_at=convo.created_at,
        updated_at=convo.updated_at,
        messages=[MessageRead.model_validate(m) for m in messages],
    )


@router.put("/{conversation_id}", response_model=ConversationRead)
async def rename_conversation(
    conversation_id: int,
    body: ConversationUpdate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> ConversationRead:
    repo = ConversationRepository(session)
    convo = await repo.get_for_user(conversation_id, user_id)
    if convo is None:
        raise NotFoundError("Conversation not found")
    convo.title = body.title
    await session.commit()
    await session.refresh(convo)
    return ConversationRead.model_validate(convo)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_conversation(
    conversation_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> Response:
    repo = ConversationRepository(session)
    convo = await repo.get_for_user(conversation_id, user_id)
    if convo is None:
        raise NotFoundError("Conversation not found")
    await repo.delete_conversation(convo)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{conversation_id}/messages", response_model=Page[MessageRead])
async def list_messages(
    conversation_id: int,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> Page[MessageRead]:
    repo = ConversationRepository(session)
    convo = await repo.get_for_user(conversation_id, user_id)
    if convo is None:
        raise NotFoundError("Conversation not found")
    messages = await repo.list_messages(conversation_id, limit=limit, offset=offset)
    total = await repo.count_messages(conversation_id)
    return Page(
        items=[MessageRead.model_validate(m) for m in messages],
        total=total,
        limit=limit,
        offset=offset,
    )
