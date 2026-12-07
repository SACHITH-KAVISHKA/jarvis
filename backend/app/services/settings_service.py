"""SettingsService — persists user settings as key/value preferences in MySQL.

Each settings section (appearance, ai, conversation, privacy) is stored as one
JSON-encoded preference row. The `system` section is read-only runtime state.
"""
from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.core.config import settings as app_settings
from app.database.repositories.preference_repository import PreferenceRepository
from app.schemas.settings import (
    AISettings,
    AppearanceSettings,
    ConversationSettings,
    PrivacySettings,
    SettingsRead,
    SettingsUpdate,
    SystemInfo,
)
from app.services.health_service import check_ai, check_database

_SECTIONS = {
    "appearance": AppearanceSettings,
    "ai": AISettings,
    "conversation": ConversationSettings,
    "privacy": PrivacySettings,
}


class SettingsService:
    def __init__(self, session: AsyncSession, ai_service: AIService) -> None:
        self.session = session
        self.repo = PreferenceRepository(session)
        self.ai = ai_service

    async def _load_section(self, user_id: int, key: str, model_cls):
        pref = await self.repo.get_by_key(user_id, key)
        if pref is None:
            return model_cls()
        try:
            return model_cls(**json.loads(pref.value))
        except (json.JSONDecodeError, TypeError, ValueError):
            # Corrupt/legacy value -> fall back to defaults rather than erroring.
            return model_cls()

    async def get_settings(self, user_id: int) -> SettingsRead:
        appearance = await self._load_section(user_id, "appearance", AppearanceSettings)
        ai = await self._load_section(user_id, "ai", AISettings)
        conversation = await self._load_section(user_id, "conversation", ConversationSettings)
        privacy = await self._load_section(user_id, "privacy", PrivacySettings)

        # System section reflects real runtime state.
        db_status = await check_database(self.session)
        ai_status = await check_ai(self.ai)
        # Show the actually-configured provider/model in the AI section.
        ai.provider = self.ai.provider_name
        ai.model = self.ai.model_name
        system = SystemInfo(
            backend="online",
            database=db_status,
            ai=ai_status,
            app_version=app_settings.app_version,
        )
        return SettingsRead(
            appearance=appearance,
            ai=ai,
            conversation=conversation,
            privacy=privacy,
            system=system,
        )

    async def update_settings(self, user_id: int, update: SettingsUpdate) -> SettingsRead:
        for key, model_cls in _SECTIONS.items():
            section = getattr(update, key)
            if section is not None:
                await self.repo.upsert(user_id, key, section.model_dump_json())
        await self.session.commit()
        return await self.get_settings(user_id)
