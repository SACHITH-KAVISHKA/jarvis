import pytest

pytestmark = pytest.mark.asyncio


async def test_create_and_get_conversation(client):
    created = (await client.post("/api/conversations", json={"title": "My chat"})).json()
    assert created["title"] == "My chat"
    cid = created["id"]

    detail = (await client.get(f"/api/conversations/{cid}")).json()
    assert detail["id"] == cid
    assert detail["messages"] == []


async def test_list_sorted_by_updated_desc(client, db_session):
    from datetime import datetime

    from sqlalchemy import update

    from app.database.models.conversation import Conversation

    a = (await client.post("/api/conversations", json={"title": "A"})).json()
    b = (await client.post("/api/conversations", json={"title": "B"})).json()

    # Set distinct updated_at values so the assertion does not depend on
    # wall-clock resolution (DATETIME is second-granular). A is made newest.
    await db_session.execute(
        update(Conversation).where(Conversation.id == b["id"]).values(
            updated_at=datetime(2026, 1, 1, 0, 0, 0)
        )
    )
    await db_session.execute(
        update(Conversation).where(Conversation.id == a["id"]).values(
            updated_at=datetime(2026, 1, 1, 0, 5, 0)
        )
    )
    await db_session.commit()

    items = (await client.get("/api/conversations")).json()["items"]
    assert items[0]["id"] == a["id"]
    assert items[1]["id"] == b["id"]


async def test_rename_conversation(client):
    c = (await client.post("/api/conversations", json={"title": "old"})).json()
    resp = await client.put(f"/api/conversations/{c['id']}", json={"title": "new"})
    assert resp.status_code == 200
    assert resp.json()["title"] == "new"


async def test_delete_conversation(client):
    c = (await client.post("/api/conversations", json={"title": "temp"})).json()
    resp = await client.delete(f"/api/conversations/{c['id']}")
    assert resp.status_code == 204
    assert (await client.get(f"/api/conversations/{c['id']}")).status_code == 404


async def test_search_conversations(client):
    await client.post("/api/conversations", json={"title": "Android app"})
    await client.post("/api/conversations", json={"title": "Grocery list"})
    items = (await client.get("/api/conversations", params={"search": "android"})).json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Android app"


async def test_get_missing_returns_404(client):
    assert (await client.get("/api/conversations/9999")).status_code == 404


async def test_pagination(client):
    for i in range(5):
        await client.post("/api/conversations", json={"title": f"c{i}"})
    page = (await client.get("/api/conversations", params={"limit": 2, "offset": 0})).json()
    assert page["total"] == 5
    assert len(page["items"]) == 2
