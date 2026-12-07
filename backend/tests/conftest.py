"""Test fixtures.

Tests run against an in-memory async SQLite database (via aiosqlite) so they are
fast and isolated. This is a TEST harness only — the application database is
MySQL. The models use portable column types, so schema behaviour is equivalent
for the operations under test.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.ai.provider import AIProvider, ChatMessage
from app.ai.service import AIService
from app.api.dependencies import get_ai_service, get_current_user_id, get_db
from app.database.models import Base
from app.main import app


class StubProvider(AIProvider):
    """Deterministic provider for tests — no network, predictable output."""

    name = "stub"

    def __init__(self, *, ready: bool = True, fail: bool = False) -> None:
        self._ready = ready
        self._fail = fail

    async def is_ready(self) -> bool:
        return self._ready

    async def stream_response(self, *, system, messages) -> AsyncIterator[str]:
        if self._fail:
            raise RuntimeError("provider boom")
        yield "Test "
        yield "reply."


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture
async def db_session(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(session_factory) -> AsyncIterator[AsyncClient]:
    """HTTP client wired to the app with test DB + stub AI provider."""

    async def _get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    stub_ai = AIService(provider=StubProvider())

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_ai_service] = lambda: stub_ai

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()
