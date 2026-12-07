"""User preference repository (key/value per user)."""
from __future__ import annotations

from sqlalchemy import select

from app.database.models.preference import UserPreference
from app.database.repositories.base import BaseRepository


class PreferenceRepository(BaseRepository[UserPreference]):
    model = UserPreference

    async def get_all(self, user_id: int) -> list[UserPreference]:
        result = await self.session.execute(
            select(UserPreference).where(UserPreference.user_id == user_id)
        )
        return list(result.scalars().all())

    async def get_by_key(self, user_id: int, key: str) -> UserPreference | None:
        result = await self.session.execute(
            select(UserPreference).where(
                UserPreference.user_id == user_id, UserPreference.key == key
            )
        )
        return result.scalar_one_or_none()

    async def upsert(self, user_id: int, key: str, value: str) -> UserPreference:
        existing = await self.get_by_key(user_id, key)
        if existing:
            existing.value = value
            await self.session.flush()
            return existing
        pref = UserPreference(user_id=user_id, key=key, value=value)
        self.session.add(pref)
        await self.session.flush()
        return pref
