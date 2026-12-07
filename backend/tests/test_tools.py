"""Unit tests for built-in tools that can run safely without side effects."""
import asyncio

from app.agent.notifications import NotificationHub
from app.core.config import Settings
from app.tools.base import ToolContext
from app.tools.builtin import assistant
from app.tools.builtin.apps import find_app
from app.tools.builtin.web import _safe_url
from app.tools.registry import default_registry

APPS = [
    {"Name": "Spotify", "AppID": "SpotifyAB.Spotify"},
    {"Name": "Visual Studio Code", "AppID": "Microsoft.VisualStudioCode"},
    {"Name": "Google Chrome", "AppID": "Chrome"},
    {"Name": "Word", "AppID": "Word"},
    {"Name": "Word Mobile", "AppID": "WordMobile"},
    {"Name": "Uninstall Spotify", "AppID": "x"},
]


def test_find_app_matches_spoken_names():
    assert find_app("spotify", APPS)["AppID"] == "SpotifyAB.Spotify"
    assert find_app("chrome", APPS)["Name"] == "Google Chrome"
    assert find_app("visual studio code", APPS)["Name"] == "Visual Studio Code"
    assert find_app("word", APPS)["Name"] == "Word"
    assert find_app("spotfy", APPS)["Name"] == "Spotify"  # speech-to-text typo
    assert find_app("photoshop", APPS) is None
    assert find_app("vs code", APPS)["Name"] == "Visual Studio Code"  # spoken abbreviation


def test_safe_url_only_allows_web_addresses():
    assert _safe_url("youtube.com") == "https://youtube.com"
    assert _safe_url("http://example.com/x") == "http://example.com/x"
    assert _safe_url("file:///C:/Windows/system32") is None
    assert _safe_url("javascript:alert(1)") is None


def test_no_arbitrary_command_tool_exists():
    names = {t.name for t in default_registry().all()}
    assert not names & {"run_command", "shell", "execute", "powershell", "cmd"}
    for tool in default_registry().all():
        decl = tool.gemini_declaration()
        assert decl["name"] and decl["description"]


async def test_reminder_fires_through_hub(monkeypatch):
    hub = NotificationHub()
    monkeypatch.setattr(assistant, "hub", hub)
    ctx = ToolContext(user_id=1, settings=Settings())
    result = await assistant.ReminderTool().execute(ctx, message="tea is ready", in_minutes=0.001)
    assert result.success
    events = await hub.wait(after=0, timeout=2)
    assert events and events[0]["text"] == "Reminder: tea is ready"


async def test_reminder_rejects_bad_input():
    ctx = ToolContext(user_id=1, settings=Settings())
    assert not (await assistant.ReminderTool().execute(ctx, message="x")).success
    assert not (await assistant.ReminderTool().execute(ctx, message="x", at_time="soon")).success


async def test_memory_remember_and_forget(session_factory):
    from app.database.repositories.user_repository import UserRepository

    async with session_factory() as s:
        user = await UserRepository(s).create(name="T", email="t@x.y")
        await s.commit()
    ctx = ToolContext(user_id=user.id, settings=Settings(), session_factory=session_factory)
    await assistant.RememberTool().execute(ctx, fact="User's sister Amaya was born on 3 May")
    assert await assistant.load_memories(ctx) == ["User's sister Amaya was born on 3 May"]
    result = await assistant.ForgetTool().execute(ctx, about="Amaya")
    assert result.success and await assistant.load_memories(ctx) == []


async def test_hub_long_poll_times_out_quietly():
    hub = NotificationHub()
    assert await asyncio.wait_for(hub.wait(after=0, timeout=0.05), 1) == []


def test_parse_duckduckgo_results():
    from app.tools.builtin.web import parse_duckduckgo

    page = """
    <a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad=1">Ad</a>
    <a class="result__snippet" href="x">sponsored</a>
    <a rel="nofollow" class="result__a" href="https://en.wikipedia.org/wiki/Cricket">Cricket &amp; <b>Sri Lanka</b></a>
    <a class="result__snippet" href="x">The <b>national</b> team.</a>
    <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.espncricinfo.com%2F&amp;rut=1">ESPN</a>
    """
    results = parse_duckduckgo(page)
    assert results == [
        {"title": "Cricket & Sri Lanka", "url": "https://en.wikipedia.org/wiki/Cricket", "snippet": "The national team."},
        {"title": "ESPN", "url": "https://www.espncricinfo.com/", "snippet": ""},
    ]


async def test_search_falls_back_to_duckduckgo_when_grounding_fails(monkeypatch):
    from app.core.exceptions import AIProviderError
    from app.tools.builtin import web

    class QuotaGemini:
        async def generate_content(self, *a, **k):
            raise AIProviderError("Gemini returned HTTP 429")

    async def fake_ddg(query, limit=6):
        return [{"title": "T", "url": "https://x.y", "snippet": "S"}]

    monkeypatch.setattr(web, "duckduckgo", fake_ddg)
    ctx = ToolContext(user_id=1, settings=Settings(), gemini=QuotaGemini())
    result = await web.SearchWebTool().execute(ctx, query="news")
    assert result.success and result.data["results"][0]["url"] == "https://x.y"
