"""Agent tests: Gemini function calling with a fake server and fake tools.

Nothing here touches the real PC: tools are in-memory fakes.
"""
import json

import httpx
import pytest
from sqlalchemy import select

from app.agent.agent import AgentService, is_no, is_yes
from app.ai.provider import GeminiProvider
from app.ai.service import AIService
from app.core.config import Settings
from app.database.models.audit_log import AuditLog
from app.database.models.conversation import Message
from app.database.models.tool_permission import PermissionLevel
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry


class FakeOpenApp(Tool):
    name = "open_application"
    description = "open an app"
    permission_level = PermissionLevel.low_risk
    opened: list[str] = []

    @property
    def input_schema(self):
        return {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}

    async def execute(self, ctx: ToolContext, name: str = "", **_):
        FakeOpenApp.opened.append(name)
        return ToolResult(True, f"Opened {name}")


class FakePower(Tool):
    name = "power_control"
    description = "shut down"
    permission_level = PermissionLevel.confirmation_required
    ran: list[str] = []

    async def execute(self, ctx: ToolContext, action: str = "", **_):
        FakePower.ran.append(action)
        return ToolResult(True, f"Shutting down ({action})")

    def confirmation_prompt(self, action: str = "", **_):
        return "Are you sure you want me to shut down the computer?"


def fake_registry() -> ToolRegistry:
    FakeOpenApp.opened, FakePower.ran = [], []
    reg = ToolRegistry()
    reg.register(FakeOpenApp())
    reg.register(FakePower())
    return reg


class FakeGemini:
    """Scripted generateContent server; records every request body."""

    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.requests: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(":generateContent"):
            body = json.loads(request.content)
            self.requests.append(body)
            parts = self.replies.pop(0)
            return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}}]})
        return httpx.Response(200, json={"name": "models/gemini-test-flash"})  # readiness


def call(name: str, args: dict, signature: str | None = None) -> dict:
    part: dict = {"functionCall": {"name": name, "args": args}}
    if signature:
        part["thoughtSignature"] = signature
    return part


def service(fake: FakeGemini) -> AIService:
    settings = Settings(ai_provider="gemini", ai_model="gemini-test-flash", ai_api_key="k")
    provider = GeminiProvider(settings, transport=httpx.MockTransport(fake))
    return AIService(provider=provider, settings=settings, agent_registry=fake_registry())


@pytest.fixture
def agent_client(client):
    """Yields (client, install) where install(fake) wires a scripted Gemini."""
    from app.api.dependencies import get_ai_service
    from app.main import app

    def install(fake: FakeGemini) -> AIService:
        svc = service(fake)
        app.dependency_overrides[get_ai_service] = lambda: svc
        return svc

    yield client, install
    app.dependency_overrides.pop(get_ai_service, None)


async def test_tool_call_executes_and_signature_is_returned_verbatim(agent_client, session_factory):
    client, install = agent_client
    fake = FakeGemini([
        [call("open_application", {"name": "Spotify"}, signature="SIG-123")],
        [{"text": "Spotify is open, sir."}],
    ])
    install(fake)

    resp = await client.post("/api/chat", json={"message": "open spotify", "channel": "voice"})
    assert resp.status_code == 200
    assert resp.json()["assistant_message"]["content"] == "Spotify is open, sir."
    assert FakeOpenApp.opened == ["Spotify"]

    # Second request must contain the model turn exactly as sent (signature kept)
    # followed by our functionResponse in a user turn.
    second = fake.requests[1]["contents"]
    assert second[-2]["role"] == "model"
    assert second[-2]["parts"][0]["thoughtSignature"] == "SIG-123"
    assert second[-1]["role"] == "user"
    fr = second[-1]["parts"][0]["functionResponse"]
    assert fr["name"] == "open_application" and fr["response"]["success"] is True
    # Tools were declared to the model.
    names = [d["name"] for d in fake.requests[0]["tools"][0]["functionDeclarations"]]
    assert names == ["open_application", "power_control"]

    async with session_factory() as s:
        tool_msgs = (await s.execute(select(Message).where(Message.role == "tool"))).scalars().all()
        audits = (await s.execute(select(AuditLog))).scalars().all()
    assert json.loads(tool_msgs[0].content)["summary"] == "Opened Spotify"
    assert audits[0].tool_name == "open_application" and audits[0].status == "done"


async def test_stream_emits_action_events(agent_client):
    client, install = agent_client
    install(FakeGemini([[call("open_application", {"name": "Notepad"})], [{"text": "Done."}]]))
    async with client.stream("POST", "/api/chat/stream", json={"message": "open notepad"}) as resp:
        events = [json.loads(l[6:]) async for l in resp.aiter_lines() if l.startswith("data: ")]
    actions = [e for e in events if e["type"] == "action"]
    assert actions == [{"type": "action", "tool": "open_application", "status": "done",
                        "summary": "Opened Notepad"}]
    assert events[-1]["type"] == "done"


async def test_dangerous_action_waits_for_spoken_yes(agent_client):
    client, install = agent_client
    fake = FakeGemini([
        [call("power_control", {"action": "shutdown"})],
        [{"text": "Are you sure you want me to shut down the computer?"}],
    ])
    install(fake)

    first = (await client.post("/api/chat", json={"message": "shut down the pc"})).json()
    assert FakePower.ran == []  # NOT executed by the model's call
    assert "sure" in first["assistant_message"]["content"].lower()
    sent = fake.requests[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]
    assert sent["status"] == "awaiting_user_confirmation"

    cid = first["conversation_id"]
    second = (await client.post("/api/chat", json={"message": "yes", "conversation_id": cid})).json()
    assert FakePower.ran == ["shutdown"]  # executed by code on the user's "yes"
    assert second["assistant_message"]["content"].startswith("Shutting down")
    assert len(fake.requests) == 2  # the "yes" did not go through the model


async def test_unrelated_reply_does_not_confirm(agent_client):
    client, install = agent_client
    fake = FakeGemini([
        [call("power_control", {"action": "shutdown"})],
        [{"text": "Are you sure?"}],
        [{"text": "Playing music is not something I did here."}],
    ])
    install(fake)
    first = (await client.post("/api/chat", json={"message": "shut down"})).json()
    await client.post("/api/chat", json={"message": "ok, play some music",
                                         "conversation_id": first["conversation_id"]})
    assert FakePower.ran == []


async def test_saying_no_cancels(agent_client):
    client, install = agent_client
    install(FakeGemini([[call("power_control", {"action": "restart"})], [{"text": "Sure?"}]]))
    first = (await client.post("/api/chat", json={"message": "restart"})).json()
    second = (await client.post("/api/chat", json={"message": "no",
                                                   "conversation_id": first["conversation_id"]})).json()
    assert FakePower.ran == []
    assert "won't" in second["assistant_message"]["content"]


async def test_unknown_function_is_reported_not_crashing(agent_client):
    client, install = agent_client
    fake = FakeGemini([[call("format_hard_drive", {})], [{"text": "I can't do that."}]])
    install(fake)
    resp = await client.post("/api/chat", json={"message": "format my drive"})
    assert resp.status_code == 200
    fr = fake.requests[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]
    assert fr["success"] is False


async def test_non_gemini_provider_has_no_agent():
    from tests.conftest import StubProvider

    assert AIService(provider=StubProvider()).tools_enabled is False


@pytest.mark.parametrize("text", ["yes", "Yes please", "yeah, do it", "go ahead jarvis", "OK."])
def test_is_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["ok, play some music", "yes but first open chrome", "no", "what?"])
def test_is_not_yes(text):
    assert not is_yes(text)


def test_is_no():
    assert is_no("No thanks") and is_no("cancel") and not is_no("yes")


async def test_agent_command_endpoint(agent_client):
    client, install = agent_client
    install(FakeGemini([[call("open_application", {"name": "Spotify"})], [{"text": "Opened."}]]))
    body = (await client.post("/api/agent/command", json={"text": "open spotify"})).json()
    assert body["reply"] == "Opened."
    assert body["actions"] == [{"tool": "open_application", "status": "done", "summary": "Opened Spotify"}]
    assert body["error"] is False and body["conversation_id"] > 0


async def test_events_endpoint_cursor(client):
    from app.agent.notifications import hub

    start = (await client.get("/api/agent/events", params={"after": -1})).json()
    await hub.publish("reminder", "Reminder: stretch")
    got = (await client.get("/api/agent/events", params={"after": start["cursor"], "timeout": 1})).json()
    assert [e["text"] for e in got["events"]] == ["Reminder: stretch"]


async def test_voice_endpoint_transcribes_then_acts(agent_client):
    client, install = agent_client
    fake = FakeGemini([
        [{"text": "Open Spotify."}],                                   # transcription
        [call("open_application", {"name": "Spotify"})],               # agent step 1
        [{"text": "Spotify is open."}],                                # agent final
    ])
    install(fake)
    wav = b"RIFF....WAVEfmt fake-audio"
    resp = await client.post("/api/agent/voice", files={"audio": ("cmd.wav", wav, "audio/wav")})
    body = resp.json()
    assert resp.status_code == 200, body
    assert body["transcript"] == "Open Spotify."
    assert body["reply"] == "Spotify is open."
    assert FakeOpenApp.opened == ["Spotify"]
    audio_part = fake.requests[0]["contents"][0]["parts"][0]["inlineData"]
    assert audio_part["mimeType"] == "audio/wav"


async def test_voice_endpoint_ignores_silence(agent_client):
    client, install = agent_client
    install(FakeGemini([[{"text": "<none>"}]]))
    body = (await client.post("/api/agent/voice", files={"audio": ("c.wav", b"RIFFxx", "audio/wav")})).json()
    assert body["transcript"] == "" and body["reply"] == "" and FakeOpenApp.opened == []


async def test_failed_action_is_not_retried_in_same_turn(agent_client):
    client, install = agent_client

    class Broken(Tool):
        name = "open_application"
        description = "x"
        permission_level = PermissionLevel.low_risk
        runs = 0

        async def execute(self, ctx, **_):
            Broken.runs += 1
            return ToolResult(False, "Couldn't find that app")

    fake = FakeGemini([
        [call("open_application", {"name": "Foo"})],
        [call("open_application", {"name": "Foo"})],  # model tries the same thing again
        [{"text": "I couldn't find Foo."}],
    ])
    svc = install(fake)
    reg = ToolRegistry()
    reg.register(Broken())
    svc.agent_service.agent.registry = reg
    body = (await client.post("/api/chat", json={"message": "open foo"})).json()
    assert Broken.runs == 1
    retry_resp = fake.requests[2]["contents"][-1]["parts"][0]["functionResponse"]["response"]
    assert "Not retried" in retry_resp["error"]
    assert body["assistant_message"]["content"] == "I couldn't find Foo."


async def test_simple_action_replies_without_second_model_call(agent_client):
    client, install = agent_client

    class QuickOpen(FakeOpenApp):
        quick_reply = True

    fake = FakeGemini([[call("open_application", {"name": "Notepad"})]])  # only ONE model reply
    svc = install(fake)
    reg = ToolRegistry()
    reg.register(QuickOpen())
    svc.agent_service.agent.registry = reg
    body = (await client.post("/api/chat", json={"message": "open notepad"})).json()
    assert body["assistant_message"]["content"] == "Opened Notepad, sir."
    assert len(fake.requests) == 1


async def test_information_tools_still_get_a_model_answer(agent_client):
    client, install = agent_client
    fake = FakeGemini([[call("open_application", {"name": "X"})], [{"text": "Model phrased answer."}]])
    install(fake)  # FakeOpenApp has quick_reply = False
    body = (await client.post("/api/chat", json={"message": "x"})).json()
    assert body["assistant_message"]["content"] == "Model phrased answer."
    assert len(fake.requests) == 2
