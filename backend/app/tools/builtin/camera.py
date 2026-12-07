"""Camera vision and "show me more" in the browser.

look_through_camera: takes ONE photo with the webcam (its light turns on for a
moment), keeps a copy in Pictures\\JARVIS, and asks Gemini what it shows.
The camera is used only when the user asks; it is never left running.

show_in_browser: opens search results in Chrome (or the default browser) so the
user can see more about something, e.g. what JARVIS just identified.
"""
from __future__ import annotations

import asyncio
import base64
import os
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from app.core.logging import get_logger
from app.database.models.tool_permission import PermissionLevel
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.builtin.system import screenshots_dir

logger = get_logger("tools.camera")
_camera_lock = threading.Lock()  # one capture at a time
_chosen_index: int | None = None


class CameraError(Exception):
    pass


def _detail(frame) -> float:
    """How much real picture is in a frame. Virtual cameras (e.g. screen-share
    drivers) deliver black frames or flat placeholder images with little detail."""
    import numpy as np

    sample = frame[::8, ::8].reshape(-1, 3)
    colours = len(np.unique(sample // 8, axis=0))
    return float(frame.std()) * min(1.0, colours / 500)


def _looks_real(frame) -> bool:
    return float(frame.mean()) > 8 and _detail(frame) > 15


def _grab(index: int):
    import cv2  # opencv-python-headless

    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    try:
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        frame = None
        for _ in range(15):  # let auto-exposure / white balance settle
            ok, img = cap.read()
            if ok:
                frame = img
        return frame
    finally:
        cap.release()


def capture_photo(preferred_index: int = -1):
    """Return one BGR frame from the real webcam.

    First use (auto mode): try every camera and keep the one with the most real
    picture detail, skipping virtual/black cameras. Later uses go straight to it.
    """
    global _chosen_index
    with _camera_lock:
        if preferred_index >= 0:
            frame = _grab(preferred_index)
            if frame is not None and float(frame.mean()) > 8:
                return frame
            raise CameraError(f"Camera {preferred_index} gave no picture (CAMERA_INDEX in backend/.env)")
        if _chosen_index is not None:
            frame = _grab(_chosen_index)
            if frame is not None and _looks_real(frame):
                return frame
            _chosen_index = None  # camera changed: search again
        best = None
        for index in range(4):
            frame = _grab(index)
            if frame is not None and _looks_real(frame):
                score = _detail(frame)
                if best is None or score > best[0]:
                    best = (score, index, frame)
        if best is None:
            raise CameraError("No working camera found (is it covered, disabled, or used by another app?)")
        _chosen_index = best[1]
        logger.info("Using camera %s", _chosen_index)
        return best[2]


class LookThroughCameraTool(Tool):
    name = "look_through_camera"
    description = (
        "Look through the PC's webcam and answer about what is in front of it: identify an "
        "object the user is holding up, read a label or text, describe a scene. Use when the "
        "user says things like 'what is this?', 'look at this', 'open the camera and look', "
        "'can you see this?'. Takes one photo (the webcam light turns on briefly) and sends it "
        "to Google Gemini for analysis."
    )
    permission_level = PermissionLevel.low_risk

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "What to find out, e.g. 'What is this object?'"},
            },
            "required": ["question"],
        }

    async def execute(self, ctx: ToolContext, question: str = "", **_: Any) -> ToolResult:
        if ctx.gemini is None:
            return ToolResult(False, "Camera vision needs the Gemini provider")
        import cv2

        try:
            frame = await asyncio.to_thread(capture_photo, ctx.settings.camera_index)
        except CameraError as exc:
            return ToolResult(False, "Couldn't use the camera", {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            logger.exception("Camera capture failed")
            return ToolResult(False, "Couldn't use the camera", {"error": type(exc).__name__})

        h, w = frame.shape[:2]
        if max(h, w) > 1024:  # plenty for identification, ~5x faster to upload
            scale = 1024 / max(h, w)
            frame = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if not ok:
            return ToolResult(False, "Couldn't process the camera photo")
        path = screenshots_dir() / f"camera-{datetime.now():%Y%m%d-%H%M%S}.jpg"
        path.write_bytes(jpeg.tobytes())

        data = await ctx.gemini.generate_content({
            "contents": [{"role": "user", "parts": [
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpeg.tobytes()).decode()}},
                {"text": question or "What is this?"},
            ]}],
            "systemInstruction": {"parts": [{"text": (
                "This is a photo from the user's webcam; they are usually holding something up "
                "to show you. Identify the main object as precisely as you can (brand, model, "
                "species, book title, product name, plant, food, etc.) using any visible text or "
                "logos, say how sure you are if uncertain, and answer their question. Ignore the "
                "person unless asked about them, and never guess anyone's identity."
            )}]},
        }, timeout=30.0)
        cand = (data.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])
                       if not p.get("thought")).strip()
        if not text:
            return ToolResult(False, "Couldn't make out what's in front of the camera")
        return ToolResult(True, "Looked through the camera", {"observation": text, "photo": str(path)})


def _chrome_path() -> str | None:
    """Locate Chrome without relying on PATH."""
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


SEARCH_SITES = {
    "google": "https://www.google.com/search?q={}",
    "images": "https://www.google.com/search?tbm=isch&q={}",
    "shopping": "https://www.google.com/search?tbm=shop&q={}",
    "youtube": "https://www.youtube.com/results?search_query={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "maps": "https://www.google.com/maps/search/{}",
}


class ShowInBrowserTool(Tool):
    name = "show_in_browser"
    description = (
        "Open search results in Google Chrome so the user can see more details, e.g. after "
        "identifying something ('find more about it', 'show me more', 'look it up in Chrome', "
        "'where can I buy this', 'show me pictures of it'). Use a specific query (brand, model, "
        "name) from the conversation, not 'it'."
    )
    permission_level = PermissionLevel.low_risk
    quick_reply = True

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Specific search terms"},
                "kind": {"type": "string", "enum": sorted(SEARCH_SITES),
                         "description": "google (default), images, shopping, youtube, wikipedia, maps"},
            },
            "required": ["query"],
        }

    async def execute(self, ctx: ToolContext, query: str = "", kind: str = "google", **_: Any) -> ToolResult:
        query = query.strip()
        if not query:
            return ToolResult(False, "Nothing to search for")
        url = SEARCH_SITES.get(kind, SEARCH_SITES["google"]).format(quote_plus(query))
        chrome = _chrome_path()

        def launch() -> None:
            if chrome:
                subprocess.Popen([chrome, url], creationflags=0x08000000 if sys.platform == "win32" else 0)
            else:
                webbrowser.open(url)

        await asyncio.to_thread(launch)
        where = "Chrome" if chrome else "your browser"
        return ToolResult(True, f"Opened {where} with results for {query}", {"url": url})
