"""Open and close applications, open folders.

App discovery uses Windows' own Start-menu list (`Get-StartApps`), which covers
classic programs AND Microsoft Store apps (Spotify, WhatsApp, Settings, ...), so
"open Spotify" works without a hard-coded list. Matching is fuzzy, so speech
like "open v s code" still finds "Visual Studio Code".
"""
from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.database.models.tool_permission import PermissionLevel
from app.tools.base import Tool, ToolContext, ToolResult

logger = get_logger("tools.apps")

IS_WINDOWS = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW

# Spoken names that don't match a Start-menu entry well, mapped to a command.
ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "my computer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "bluetooth settings": "ms-settings:bluetooth",
    "wifi settings": "ms-settings:network-wifi",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "snipping tool": "ms-screenclip:",
    "camera": "microsoft.windows.camera:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
    "clock": "ms-clock:",
    "alarms": "ms-clock:",
    "mail": "outlookmail:",
    "calendar": "outlookcal:",
}

# How people say app names vs. how Windows lists them.
SPOKEN_NAMES: dict[str, str] = {
    "vs code": "visual studio code", "vscode": "visual studio code", "v s code": "visual studio code",
    "code": "visual studio code", "ms word": "word", "microsoft word": "word",
    "ms excel": "excel", "microsoft excel": "excel", "ms powerpoint": "powerpoint",
    "microsoft powerpoint": "powerpoint", "power point": "powerpoint", "edge": "microsoft edge",
    "chrome": "google chrome", "vlc": "vlc media player", "teams": "microsoft teams",
    "whats app": "whatsapp", "you tube music": "youtube music", "outlook": "outlook",
}

# Never closed by voice command, whatever the model asks for.
PROTECTED_PROCESSES = {
    "system", "idle", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "smss.exe", "svchost.exe", "dwm.exe", "explorer.exe",
    "fontdrvhost.exe", "sihost.exe", "ctfmon.exe", "python.exe", "pythonw.exe",
    "mysqld.exe", "node.exe", "powershell.exe", "conhost.exe", "runtimebroker.exe",
}

_START_APPS_CACHE: tuple[float, list[dict[str, str]]] | None = None


def _normalize(text: str) -> str:
    text = text.lower().replace("&", "and")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _list_start_apps() -> list[dict[str, str]]:
    """[{Name, AppID}] for everything in the Start menu (cached 5 minutes)."""
    global _START_APPS_CACHE
    if _START_APPS_CACHE and time.monotonic() - _START_APPS_CACHE[0] < 300:
        return _START_APPS_CACHE[1]
    apps: list[dict[str, str]] = []
    if IS_WINDOWS:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW,
            ).stdout
            parsed = json.loads(out) if out.strip() else []
            apps = parsed if isinstance(parsed, list) else [parsed]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Get-StartApps failed: %s", type(exc).__name__)
    _START_APPS_CACHE = (time.monotonic(), apps)
    return apps


def find_app(spoken: str, apps: list[dict[str, str]]) -> dict[str, str] | None:
    """Best Start-menu match for a spoken app name, or None."""
    want = _normalize(spoken)
    want = SPOKEN_NAMES.get(want, want)
    if not want:
        return None
    best: tuple[float, dict[str, str]] | None = None
    for app in apps:
        name = _normalize(app.get("Name", ""))
        if not name or "uninstall" in name:
            continue
        if name == want:
            return app
        squashed_want, squashed_name = want.replace(" ", ""), name.replace(" ", "")
        if squashed_want == squashed_name:
            score = 0.99
        elif name.startswith(want + " ") or want in name.split():
            score = 0.9 - 0.002 * len(name)  # prefer shorter names ("Word" > "Word Mobile")
        elif want in name:
            score = 0.8 - 0.002 * len(name)
        else:
            score = difflib.SequenceMatcher(None, want, name).ratio()
        if best is None or score > best[0]:
            best = (score, app)
    if best and best[0] >= 0.72:
        return best[1]
    return None


def _launch(target: str) -> None:
    if IS_WINDOWS:
        os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
    else:  # pragma: no cover - development on non-Windows
        subprocess.Popen(["xdg-open", target])


class OpenApplicationTool(Tool):
    name = "open_application"
    quick_reply = True
    description = (
        "Open (launch) an application installed on this Windows PC by its name, e.g. "
        "'Spotify', 'Google Chrome', 'Visual Studio Code', 'Notepad', 'Settings', "
        "'Calculator', 'File Explorer', 'WhatsApp'. Use open_website for web pages."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Application name"}},
            "required": ["name"],
        }

    async def execute(self, ctx: ToolContext, name: str = "", **_: Any) -> ToolResult:
        spoken = _normalize(name)
        if not spoken:
            return ToolResult(False, "No application name given")
        if spoken in ALIASES:
            await asyncio.to_thread(_launch, ALIASES[spoken])
            return ToolResult(True, f"Opened {name.strip().title()}")

        apps = await asyncio.to_thread(_list_start_apps)
        match = find_app(spoken, apps)
        if match is None:
            close = difflib.get_close_matches(
                spoken, [_normalize(a.get("Name", "")) for a in apps], n=3, cutoff=0.5
            )
            return ToolResult(
                False,
                f"Couldn't find an app called {name}",
                {"similar_apps": close, "hint": "Ask the user which app they meant."},
            )
        await asyncio.to_thread(_launch, f"shell:AppsFolder\\{match['AppID']}")
        return ToolResult(True, f"Opened {match['Name']}", {"app": match["Name"]})


class CloseApplicationTool(Tool):
    name = "close_application"
    quick_reply = True
    description = (
        "Close a running application by name (e.g. 'Chrome', 'Spotify', 'Notepad'). "
        "Closes politely, so the app can still ask to save unsaved work."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Application name"}},
            "required": ["name"],
        }

    async def execute(self, ctx: ToolContext, name: str = "", **_: Any) -> ToolResult:
        import psutil

        want = _normalize(name).replace(" ", "")
        if not want:
            return ToolResult(False, "No application name given")
        exe_aliases = {
            "chrome": "chrome.exe", "googlechrome": "chrome.exe", "edge": "msedge.exe",
            "microsoftedge": "msedge.exe", "word": "winword.exe", "excel": "excel.exe",
            "powerpoint": "powerpnt.exe", "vscode": "code.exe", "visualstudiocode": "code.exe",
            "calculator": "calculatorapp.exe", "notepad": "notepad.exe",
            "spotify": "spotify.exe", "teams": "ms-teams.exe", "discord": "discord.exe",
        }
        target = exe_aliases.get(want)
        found: set[str] = set()
        for proc in psutil.process_iter(["name"]):
            exe = (proc.info.get("name") or "").lower()
            stem = exe.removesuffix(".exe")
            if exe in PROTECTED_PROCESSES or not exe:
                continue
            if (target and exe == target) or (not target and (stem == want or want in stem)):
                found.add(exe)
        if not found:
            return ToolResult(False, f"{name} doesn't seem to be running")

        def _close(exe: str) -> int:
            # taskkill WITHOUT /F sends a normal close request (like clicking X),
            # so apps can prompt to save. Nothing is force-killed.
            return subprocess.run(
                ["taskkill", "/IM", exe], capture_output=True, creationflags=NO_WINDOW
            ).returncode

        codes = [await asyncio.to_thread(_close, exe) for exe in sorted(found)]
        if any(code == 0 for code in codes):
            return ToolResult(True, f"Asked {name.strip().title()} to close", {"processes": sorted(found)})
        return ToolResult(False, f"Couldn't close {name}", {"processes": sorted(found)})


KNOWN_FOLDERS = {
    "documents": "Documents", "downloads": "Downloads", "desktop": "Desktop",
    "pictures": "Pictures", "music": "Music", "videos": "Videos",
}


class OpenFolderTool(Tool):
    name = "open_folder"
    quick_reply = True
    description = "Open one of the user's standard folders in File Explorer."
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "folder": {"type": "string", "enum": sorted(KNOWN_FOLDERS)},
            },
            "required": ["folder"],
        }

    async def execute(self, ctx: ToolContext, folder: str = "", **_: Any) -> ToolResult:
        key = folder.strip().lower()
        if key not in KNOWN_FOLDERS:
            return ToolResult(False, f"Unknown folder {folder}")
        path = Path.home() / KNOWN_FOLDERS[key]
        if not path.exists():
            return ToolResult(False, f"{KNOWN_FOLDERS[key]} folder not found")
        await asyncio.to_thread(_launch, str(path))
        return ToolResult(True, f"Opened {KNOWN_FOLDERS[key]}")
