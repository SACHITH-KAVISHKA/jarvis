"""System controls: volume, media keys, lock, power, status, screenshots."""
from __future__ import annotations

import asyncio
import ctypes
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.database.models.tool_permission import PermissionLevel
from app.tools.base import Tool, ToolContext, ToolResult

logger = get_logger("tools.system")
IS_WINDOWS = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

# Virtual-key codes for media / volume keys.
VK = {
    "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
    "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
}


def _press_key(vk: int) -> None:
    if not IS_WINDOWS:  # pragma: no cover
        raise OSError("Media keys are only supported on Windows")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP


def _endpoint_volume():
    """pycaw master-volume interface for the default speakers."""
    from comtypes import CLSCTX_ALL  # type: ignore
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume  # type: ignore

    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):  # newer pycaw
        return speakers.EndpointVolume
    interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return interface.QueryInterface(IAudioEndpointVolume)


def _with_com(fn):
    """Run fn() with COM initialised on this (worker) thread."""
    import comtypes  # type: ignore

    comtypes.CoInitialize()
    try:
        return fn()
    finally:
        comtypes.CoUninitialize()


class VolumeTool(Tool):
    name = "set_volume"
    quick_reply = True
    description = (
        "Change the PC's speaker volume. Use 'level' for an exact percentage, "
        "'change' to go up/down by some percent (e.g. +10 / -20), or 'mute'."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "level": {"type": "integer", "description": "Exact volume 0-100"},
                "change": {"type": "integer", "description": "Relative change, e.g. 10 or -10"},
                "mute": {"type": "boolean", "description": "true to mute, false to unmute"},
            },
        }

    async def execute(self, ctx: ToolContext, level: int | None = None,
                      change: int | None = None, mute: bool | None = None, **_: Any) -> ToolResult:
        def work() -> ToolResult:
            vol = _endpoint_volume()
            if mute is not None:
                vol.SetMute(1 if mute else 0, None)
                if level is None and change is None:
                    return ToolResult(True, "Muted" if mute else "Unmuted")
            current = round(vol.GetMasterVolumeLevelScalar() * 100)
            if level is not None:
                target = level
            elif change is not None:
                target = current + change
            else:
                return ToolResult(True, f"Volume is at {current}%", {"volume": current})
            target = max(0, min(100, int(target)))
            vol.SetMasterVolumeLevelScalar(target / 100, None)
            if target > 0:
                vol.SetMute(0, None)
            return ToolResult(True, f"Volume set to {target}%", {"volume": target})

        try:
            return await asyncio.to_thread(_with_com, work)
        except Exception as exc:  # noqa: BLE001
            logger.warning("pycaw volume failed (%s); using volume keys", type(exc).__name__)
            # Fallback: each volume key press moves ~2%.
            if change:
                key = VK["volume_up"] if change > 0 else VK["volume_down"]
                for _ in range(min(50, abs(change) // 2)):
                    await asyncio.to_thread(_press_key, key)
                return ToolResult(True, f"Volume {'up' if change > 0 else 'down'} {abs(change)}%")
            if mute is not None:
                await asyncio.to_thread(_press_key, VK["volume_mute"])
                return ToolResult(True, "Toggled mute")
            return ToolResult(False, "Couldn't access the volume control")


class MediaControlTool(Tool):
    name = "media_control"
    quick_reply = True
    description = (
        "Control whatever media is playing (Spotify, YouTube in the browser, "
        "etc.): play/pause, next track, previous track, stop."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["play_pause", "next", "previous", "stop"]}
            },
            "required": ["action"],
        }

    async def execute(self, ctx: ToolContext, action: str = "", **_: Any) -> ToolResult:
        if action not in ("play_pause", "next", "previous", "stop"):
            return ToolResult(False, f"Unknown media action {action}")
        await asyncio.to_thread(_press_key, VK[action])
        labels = {"play_pause": "Toggled play/pause", "next": "Skipped to next track",
                  "previous": "Went to previous track", "stop": "Stopped playback"}
        return ToolResult(True, labels[action])


class LockScreenTool(Tool):
    name = "lock_screen"
    quick_reply = True
    description = "Lock the Windows session (the user will need their password/PIN)."
    permission_level = PermissionLevel.low_risk

    async def execute(self, ctx: ToolContext, **_: Any) -> ToolResult:
        ok = await asyncio.to_thread(lambda: bool(ctypes.windll.user32.LockWorkStation()))  # type: ignore[attr-defined]
        return ToolResult(ok, "Locked the PC" if ok else "Couldn't lock the PC")


POWER_ACTIONS = {
    "shutdown": (["shutdown", "/s", "/t", "60"], "Shutting down in 60 seconds"),
    "restart": (["shutdown", "/r", "/t", "60"], "Restarting in 60 seconds"),
    "sleep": (["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], "Going to sleep"),
}


class PowerTool(Tool):
    name = "power_control"
    description = (
        "Shut down, restart, or put the PC to sleep. Always requires the user's "
        "explicit spoken confirmation. Shutdown/restart wait 60 seconds and can be "
        "aborted with cancel_shutdown."
    )
    permission_level = PermissionLevel.confirmation_required

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": sorted(POWER_ACTIONS)}},
            "required": ["action"],
        }

    def confirmation_prompt(self, action: str = "", **_: Any) -> str:
        verb = {"shutdown": "shut down", "restart": "restart", "sleep": "put to sleep"}
        return f"Are you sure you want me to {verb.get(action, action)} the computer?"

    async def execute(self, ctx: ToolContext, action: str = "", **_: Any) -> ToolResult:
        if action not in POWER_ACTIONS:
            return ToolResult(False, f"Unknown power action {action}")
        cmd, summary = POWER_ACTIONS[action]
        code = await asyncio.to_thread(
            lambda: subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW).returncode
        )
        if code != 0:
            return ToolResult(False, f"Windows refused to {action}")
        extra = {"how_to_abort": "say 'cancel shutdown'"} if action != "sleep" else {}
        return ToolResult(True, summary, extra)


class CancelShutdownTool(Tool):
    name = "cancel_shutdown"
    quick_reply = True
    description = "Abort a pending shutdown or restart."
    permission_level = PermissionLevel.safe

    async def execute(self, ctx: ToolContext, **_: Any) -> ToolResult:
        code = await asyncio.to_thread(
            lambda: subprocess.run(["shutdown", "/a"], capture_output=True,
                                   creationflags=NO_WINDOW).returncode
        )
        return ToolResult(code == 0, "Shutdown cancelled" if code == 0 else "No shutdown was pending")


class SystemStatusTool(Tool):
    name = "system_status"
    description = "Report CPU, memory, disk and battery status, and uptime of this PC."
    permission_level = PermissionLevel.safe

    async def execute(self, ctx: ToolContext, **_: Any) -> ToolResult:
        import psutil

        def work() -> dict[str, Any]:
            data: dict[str, Any] = {
                "cpu_percent": psutil.cpu_percent(interval=0.5),
                "memory_percent": psutil.virtual_memory().percent,
                "memory_total_gb": round(psutil.virtual_memory().total / 1e9, 1),
                "disk_c_percent": psutil.disk_usage("C:\\" if IS_WINDOWS else "/").percent,
                "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
            }
            battery = psutil.sensors_battery()
            if battery is not None:
                data["battery_percent"] = round(battery.percent)
                data["charging"] = bool(battery.power_plugged)
            return data

        data = await asyncio.to_thread(work)
        summary = f"CPU {data['cpu_percent']:.0f}%, memory {data['memory_percent']:.0f}%"
        if "battery_percent" in data:
            summary += f", battery {data['battery_percent']}%"
        return ToolResult(True, summary, data)


def screenshots_dir() -> Path:
    path = Path.home() / "Pictures" / "JARVIS"
    path.mkdir(parents=True, exist_ok=True)
    return path


def grab_screen():
    from PIL import ImageGrab

    return ImageGrab.grab(all_screens=True)


class ScreenshotTool(Tool):
    name = "take_screenshot"
    quick_reply = True
    description = "Take a screenshot of the screen and save it to Pictures\\JARVIS."
    permission_level = PermissionLevel.low_risk

    async def execute(self, ctx: ToolContext, **_: Any) -> ToolResult:
        def work() -> Path:
            image = grab_screen()
            path = screenshots_dir() / f"screenshot-{datetime.now():%Y%m%d-%H%M%S}.png"
            image.save(path)
            return path

        path = await asyncio.to_thread(work)
        return ToolResult(True, "Saved a screenshot to Pictures\\JARVIS", {"path": str(path)})
