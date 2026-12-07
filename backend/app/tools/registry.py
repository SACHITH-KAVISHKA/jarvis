"""Tool registry: the single catalogue of what JARVIS can actually do.

Only tools registered here can ever run. There is deliberately no "run any
command" tool: every capability is a narrow, validated, permission-checked action.
"""
from __future__ import annotations

import sys
from functools import lru_cache

from app.tools.base import Tool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def definitions(self) -> list[dict]:
        return [tool.definition() for tool in self._tools.values()]

    def gemini_tools(self) -> list[dict]:
        """`tools` block for a Gemini generateContent request."""
        return [{"functionDeclarations": [t.gemini_declaration() for t in self._tools.values()]}]

    def is_empty(self) -> bool:
        return not self._tools


@lru_cache
def default_registry() -> ToolRegistry:
    """All built-in tools available on this platform."""
    from app.tools.builtin import apps, assistant, camera, system, web

    reg = ToolRegistry()
    # Cross-platform tools.
    for tool in (
        web.SearchWebTool(), web.OpenWebsiteTool(), web.PlayYouTubeTool(), web.WeatherTool(),
        assistant.ReminderTool(), assistant.RememberTool(), assistant.ForgetTool(),
        assistant.SleepTool(),
        system.SystemStatusTool(),
    ):
        reg.register(tool)
    # Windows desktop control.
    if sys.platform == "win32":
        for tool in (
            apps.OpenApplicationTool(), apps.CloseApplicationTool(), apps.OpenFolderTool(),
            system.VolumeTool(), system.MediaControlTool(), system.LockScreenTool(),
            system.PowerTool(), system.CancelShutdownTool(), system.ScreenshotTool(),
            assistant.LookAtScreenTool(), camera.LookThroughCameraTool(), camera.ShowInBrowserTool(),
        ):
            reg.register(tool)
    return reg
