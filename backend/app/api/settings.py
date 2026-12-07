"""Settings endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.api.dependencies import get_ai_service, get_current_user_id, get_db
from app.schemas.settings import SettingsRead, SettingsUpdate
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsRead)
async def get_settings(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> SettingsRead:
    service = SettingsService(session, ai_service)
    return await service.get_settings(user_id)


@router.put("", response_model=SettingsRead)
async def update_settings(
    body: SettingsUpdate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> SettingsRead:
    service = SettingsService(session, ai_service)
    return await service.update_settings(user_id, body)
