"""Health endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.ai.service import AIService
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_ai_service, get_db
from app.schemas.common import HealthResponse
from app.services.health_service import build_health

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(
    request: Request,
    ai_service: AIService = Depends(get_ai_service),
    session: AsyncSession = Depends(get_db),
) -> HealthResponse:
    """Report real backend, database, and AI provider status.

    Never exposes credentials, connection strings, or secrets.
    """
    bot = getattr(request.app.state, "telegram_bot", None)
    telegram = bot.status if bot is not None else "disabled"
    return await build_health(ai_service, session, telegram)
