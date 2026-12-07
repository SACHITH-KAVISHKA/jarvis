import pytest

pytestmark = pytest.mark.asyncio


async def test_health_ok(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["backend"] == "online"
    assert body["database"] == "connected"
    # Stub provider is ready.
    assert body["ai_provider"] in ("ready", "mock")
    # Never leak secrets.
    assert "password" not in resp.text.lower()
    assert "api_key" not in resp.text.lower()


async def test_health_reports_version(client):
    body = (await client.get("/api/health")).json()
    assert "version" in body and body["version"]
