"""User bootstrap for Phase-1 single-user dev mode.

Ensures a persistent dev user exists and returns its id. Every request resolves
`user_id` through here, so switching to real per-request auth later means
changing only this dependency — not the API, services, or schema.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.repositories.user_repository import UserRepository


async def get_or_create_dev_user(session: AsyncSession) -> int:
    repo = UserRepository(session)
    user = await repo.get_by_email(settings.dev_user_email)
    if user is None:
        user = await repo.create(
            name=settings.dev_user_name,
            email=settings.dev_user_email,
            password_hash=None,
        )
        await session.commit()
    return user.id
