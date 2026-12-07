"""Shared FastAPI dependencies."""
from __future__ import annotations

from collections.abc import AsyncGenerator
from functools import lru_cache

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.database.database import get_session
from app.services.user_service import get_or_create_dev_user


@lru_cache
def get_ai_service() -> AIService:
    """Process-wide AIService so provider clients/connections are reused."""
    return AIService()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async for session in get_session():
        yield session


async def get_current_user_id(
    session: AsyncSession = Depends(get_db),
) -> int:
    """Resolve the acting user.

    Phase 1: single dev user. Replacing this with token-based auth later does not
    touch any downstream code, which only sees a `user_id: int`.
    """
    return await get_or_create_dev_user(session)
