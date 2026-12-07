"""Health checks — all values come from real runtime state, never hard-coded."""
from __future__ import annotations

from datetime import datetime, timezone

from app.ai.service import AIService
from app.core.config import settings
from app.core.logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.common import HealthResponse

logger = get_logger("health")


async def check_database(session: AsyncSession) -> str:
    try:
        await session.execute(text("SELECT 1"))
        return "connected"
    except Exception as exc:
        logger.warning("Database health check failed", extra={"error_type": type(exc).__name__})
        return "disconnected"


async def check_ai(ai_service: AIService) -> str:
    try:
        ready = await ai_service.is_ready()
    except Exception:
        return "error"
    if not ready:
        # No key at all vs. a key the provider rejected / provider unreachable.
        if ai_service.provider_name != "mock" and not settings.ai_api_key:
            return "not_configured"
        return "error"
    return "ready" if ai_service.provider_name != "mock" else "mock"


async def build_health(
    ai_service: AIService, session: AsyncSession, telegram: str = "disabled"
) -> HealthResponse:
    db_status = await check_database(session)
    ai_status = await check_ai(ai_service)
    overall = "ok" if db_status == "connected" else "degraded"
    return HealthResponse(
        status=overall,
        backend="online",
        database=db_status,
        ai_provider=ai_status,
        telegram=telegram,
        version=settings.app_version,
        timestamp=datetime.now(timezone.utc),
    )
