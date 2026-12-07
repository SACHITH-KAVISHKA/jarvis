import pytest

pytestmark = pytest.mark.asyncio


async def test_get_settings_defaults(client):
    body = (await client.get("/api/settings")).json()
    assert body["appearance"]["theme"] == "dark"
    assert body["conversation"]["enter_to_send"] is True
    # System section reflects real runtime state.
    assert body["system"]["database"] == "connected"


async def test_update_settings_persists(client):
    await client.put(
        "/api/settings",
        json={"appearance": {"theme": "light"}, "privacy": {"save_history": False, "memory_enabled": True}},
    )
    body = (await client.get("/api/settings")).json()
    assert body["appearance"]["theme"] == "light"
    assert body["privacy"]["memory_enabled"] is True
    assert body["privacy"]["save_history"] is False


async def test_update_settings_partial_leaves_others(client):
    await client.put("/api/settings", json={"appearance": {"theme": "system"}})
    body = (await client.get("/api/settings")).json()
    assert body["appearance"]["theme"] == "system"
    # Untouched section keeps defaults.
    assert body["conversation"]["show_timestamps"] is True


async def test_update_settings_rejects_invalid_theme(client):
    resp = await client.put("/api/settings", json={"appearance": {"theme": "neon"}})
    assert resp.status_code == 422
