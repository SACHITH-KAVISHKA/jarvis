import pytest

from app.database.models.memory import MemoryType
from app.database.repositories.user_repository import UserRepository
from app.memory.service import MemoryService

pytestmark = pytest.mark.asyncio


async def _make_user(session):
    user = await UserRepository(session).create(name="T", email="t@example.com")
    await session.commit()
    return user.id


async def test_save_and_list_memory(db_session):
    uid = await _make_user(db_session)
    svc = MemoryService(db_session)
    await svc.save_memory(
        user_id=uid, content="Prefers dark mode", memory_type=MemoryType.preference
    )
    await db_session.commit()
    memories = await svc.list_memories(uid)
    assert len(memories) == 1
    assert memories[0].content == "Prefers dark mode"


async def test_importance_is_clamped(db_session):
    uid = await _make_user(db_session)
    svc = MemoryService(db_session)
    m = await svc.save_memory(
        user_id=uid, content="x", memory_type=MemoryType.fact, importance=99
    )
    assert m.importance == 5


async def test_keyword_search(db_session):
    uid = await _make_user(db_session)
    svc = MemoryService(db_session)
    await svc.save_memory(user_id=uid, content="Likes espresso", memory_type=MemoryType.fact)
    await svc.save_memory(user_id=uid, content="Runs on Tuesdays", memory_type=MemoryType.routine)
    await db_session.commit()
    results = await svc.search_memory(uid, "espresso")
    assert len(results) == 1
    assert "espresso" in results[0].content
