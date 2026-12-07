"""Internet tools: live web search, websites, YouTube, weather."""
from __future__ import annotations

import asyncio
import html
import re
import time
import webbrowser
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx

from app.core.logging import get_logger
from app.database.models.tool_permission import PermissionLevel
from app.tools.base import Tool, ToolContext, ToolResult

logger = get_logger("tools.web")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JARVIS-desktop"}


class SearchWebTool(Tool):
    name = "search_web"
    description = (
        "Search the internet for current information: news, facts, prices, sports "
        "results, opening hours, anything that may have changed recently or that you "
        "are not sure about. Returns an answer with sources. Prefer this over guessing."
    )
    permission_level = PermissionLevel.safe
    _grounding_off_until = 0.0  # shared: skip grounding while its quota is exhausted

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look up"}},
            "required": ["query"],
        }

    async def execute(self, ctx: ToolContext, query: str = "", **_: Any) -> ToolResult:
        query = query.strip()
        if not query:
            return ToolResult(False, "Empty search")
        # 1) Gemini with Google Search grounding: best answers, but has its own
        #    quota on the free tier. 2) Fallback: DuckDuckGo results (free, no key)
        #    for the model to answer from.
        if ctx.gemini is not None and time.monotonic() >= SearchWebTool._grounding_off_until:
            try:
                answer = await self._grounded(ctx, query)
                if answer:
                    return answer
            except Exception as exc:  # noqa: BLE001 - quota/overload: use the fallback
                SearchWebTool._grounding_off_until = time.monotonic() + 1800
                logger.info("Grounded search unavailable (%s); using DuckDuckGo for 30 min", exc)
        results = await duckduckgo(query)
        if not results:
            return ToolResult(False, f"Couldn't search the web for “{query}” right now")
        return ToolResult(True, f"Searched the web for “{query}”", {
            "results": results,
            "note": "Answer from these results; mention the source site briefly.",
        })

    async def _grounded(self, ctx: ToolContext, query: str) -> ToolResult | None:
        payload = {
            "contents": [{"role": "user", "parts": [{"text": query}]}],
            "tools": [{"google_search": {}}],
            "systemInstruction": {"parts": [{"text": (
                "Answer the question using Google Search. Be factual and concise "
                "(under 120 words). Include dates for time-sensitive facts."
            )}]},
        }
        # Quota for grounding is per project, so other models would fail too: one try.
        data = await ctx.gemini.generate_content(payload, timeout=15.0, kind="search", max_attempts=1)
        cand = (data.get("candidates") or [{}])[0]
        text = "".join(
            p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought")
        ).strip()
        sources = [
            {"title": c.get("web", {}).get("title"), "url": c.get("web", {}).get("uri")}
            for c in cand.get("groundingMetadata", {}).get("groundingChunks", [])[:5]
            if c.get("web")
        ]
        if not text:
            return None
        return ToolResult(True, f"Searched the web for “{query}”", {"answer": text, "sources": sources})


def _strip_html(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


async def duckduckgo(query: str, limit: int = 6) -> list[dict[str, str]]:
    """Top web results from DuckDuckGo's no-JavaScript page (no key needed)."""
    try:
        async with httpx.AsyncClient(timeout=12, headers=UA, follow_redirects=True) as client:
            resp = await client.post("https://html.duckduckgo.com/html/", data={"q": query})
    except httpx.HTTPError as exc:
        logger.warning("DuckDuckGo search failed: %s", type(exc).__name__)
        return []
    if resp.status_code != 200:
        return []
    return parse_duckduckgo(resp.text, limit)


def parse_duckduckgo(page: str, limit: int = 6) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    blocks = re.split(r'class="result__a"', page)[1:]
    for block in blocks:
        link = re.match(r'\s*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        url = html.unescape(link.group(1))
        if "duckduckgo.com/y.js" in url:  # sponsored result
            continue
        if "uddg=" in url:  # redirect wrapper -> real target
            url = parse_qs(urlparse(url).query).get("uddg", [url])[0]
        if url.startswith("//"):
            url = "https:" + url
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        results.append({
            "title": _strip_html(link.group(2)),
            "url": url,
            "snippet": _strip_html(snippet.group(1)) if snippet else "",
        })
        if len(results) >= limit:
            break
    return results


def _safe_url(url: str) -> str | None:
    url = url.strip()
    if not re.match(r"^[a-z]+://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    # "javascript:alert(1)" would become host "javascript" + port "alert(1)".
    try:
        parsed.port  # raises ValueError for a non-numeric port
    except ValueError:
        return None
    if not re.fullmatch(r"[a-z0-9.-]+", parsed.hostname, re.I):
        return None
    return url


class OpenWebsiteTool(Tool):
    name = "open_website"
    quick_reply = True
    description = (
        "Open a website or web page in the default browser, e.g. 'youtube.com', "
        "'https://github.com', or a Google search URL "
        "(https://www.google.com/search?q=...). Only http/https."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Web address"}},
            "required": ["url"],
        }

    async def execute(self, ctx: ToolContext, url: str = "", **_: Any) -> ToolResult:
        safe = _safe_url(url)
        if safe is None:
            return ToolResult(False, "That isn't a valid web address")
        await asyncio.to_thread(webbrowser.open, safe)
        return ToolResult(True, f"Opened {urlparse(safe).netloc}", {"url": safe})


class PlayYouTubeTool(Tool):
    name = "play_on_youtube"
    quick_reply = True
    description = "Find and play a video or song on YouTube in the browser."
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to play"}},
            "required": ["query"],
        }

    async def execute(self, ctx: ToolContext, query: str = "", **_: Any) -> ToolResult:
        if not query.strip():
            return ToolResult(False, "Nothing to play")
        search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        video_id = None
        try:
            async with httpx.AsyncClient(timeout=10, headers=UA, follow_redirects=True) as client:
                html = (await client.get(search_url)).text
            match = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
            video_id = match.group(1) if match else None
        except httpx.HTTPError as exc:
            logger.warning("YouTube lookup failed: %s", type(exc).__name__)
        url = f"https://www.youtube.com/watch?v={video_id}" if video_id else search_url
        await asyncio.to_thread(webbrowser.open, url)
        if video_id:
            return ToolResult(True, f"Playing “{query}” on YouTube", {"url": url})
        return ToolResult(True, f"Opened YouTube results for “{query}”", {"url": url})


WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog",
    48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain",
    63: "rain", 65: "heavy rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    80: "rain showers", 81: "rain showers", 82: "violent rain showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


class WeatherTool(Tool):
    name = "get_weather"
    description = (
        "Current weather and today's forecast for a place. If the user doesn't name "
        "a place, omit 'location' to use their home location."
    )
    permission_level = PermissionLevel.safe

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"location": {"type": "string", "description": "City / place"}},
        }

    async def execute(self, ctx: ToolContext, location: str = "", **_: Any) -> ToolResult:
        place = location.strip() or ctx.settings.home_location.strip()
        if not place:
            return ToolResult(False, "No location given", {
                "hint": "Ask the user for their city, or set HOME_LOCATION in backend/.env."})
        async with httpx.AsyncClient(timeout=10) as client:
            geo = (await client.get("https://geocoding-api.open-meteo.com/v1/search",
                                    params={"name": place, "count": 1})).json()
            if not geo.get("results"):
                return ToolResult(False, f"Couldn't find a place called {place}")
            g = geo["results"][0]
            wx = (await client.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto",
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                           "weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "forecast_days": 1,
            })).json()
        cur, daily = wx.get("current", {}), wx.get("daily", {})
        name = ", ".join(x for x in (g.get("name"), g.get("country")) if x)
        desc = WEATHER_CODES.get(cur.get("weather_code"), "unknown conditions")
        data = {
            "place": name,
            "conditions": desc,
            "temperature_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity_percent": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "today_max_c": (daily.get("temperature_2m_max") or [None])[0],
            "today_min_c": (daily.get("temperature_2m_min") or [None])[0],
            "rain_chance_percent": (daily.get("precipitation_probability_max") or [None])[0],
        }
        return ToolResult(True, f"Weather in {name}: {desc}, {data['temperature_c']}°C", data)
