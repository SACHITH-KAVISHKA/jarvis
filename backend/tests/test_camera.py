"""Camera vision + browser tools, with a fake camera and fake Gemini (no hardware)."""
import base64

import numpy as np
import pytest

from app.core.config import Settings
from app.tools.base import ToolContext
from app.tools.builtin import camera

cv2 = pytest.importorskip("cv2")


class FakeGemini:
    def __init__(self, answer: str):
        self.answer = answer
        self.payloads = []

    async def generate_content(self, payload, **_):
        self.payloads.append(payload)
        return {"candidates": [{"content": {"parts": [{"text": self.answer}]}}]}


@pytest.fixture
def pictures(tmp_path, monkeypatch):
    monkeypatch.setattr(camera, "screenshots_dir", lambda: tmp_path)
    return tmp_path


async def test_look_through_camera_identifies_and_keeps_photo(monkeypatch, pictures):
    frame = np.random.default_rng(0).integers(40, 200, (720, 1280, 3), dtype=np.uint8)
    monkeypatch.setattr(camera, "capture_photo", lambda index=-1: frame)
    gemini = FakeGemini("That's a Logitech M185 wireless mouse.")
    ctx = ToolContext(user_id=1, settings=Settings(), gemini=gemini)

    result = await camera.LookThroughCameraTool().execute(ctx, question="What is this?")

    assert result.success
    assert result.data["observation"] == "That's a Logitech M185 wireless mouse."
    sent = gemini.payloads[0]["contents"][0]["parts"][0]["inlineData"]
    assert sent["mimeType"] == "image/jpeg" and base64.b64decode(sent["data"])[:2] == b"\xff\xd8"
    assert list(pictures.glob("camera-*.jpg"))  # a copy is kept for the user


async def test_camera_failure_is_reported_not_crashing(monkeypatch, pictures):
    def broken(index=-1):
        raise camera.CameraError("No working camera found")

    monkeypatch.setattr(camera, "capture_photo", broken)
    ctx = ToolContext(user_id=1, settings=Settings(), gemini=FakeGemini("x"))
    result = await camera.LookThroughCameraTool().execute(ctx, question="what is this")
    assert not result.success and "camera" in result.summary.lower()


def test_virtual_black_cameras_are_skipped():
    black = np.zeros((720, 1280, 3), dtype=np.uint8)
    placeholder = np.full((720, 1280, 3), 150, dtype=np.uint8)
    placeholder[300:400, 500:800] = 60  # a flat logo-like image: little real detail
    real = np.random.default_rng(1).integers(0, 255, (720, 1280, 3), dtype=np.uint8)
    assert not camera._looks_real(black)
    assert not camera._looks_real(placeholder)
    assert camera._looks_real(real)


def test_auto_mode_picks_the_most_detailed_camera(monkeypatch):
    frames = {
        0: np.full((72, 128, 3), 150, dtype=np.uint8),  # virtual placeholder
        1: np.random.default_rng(2).integers(0, 255, (72, 128, 3), dtype=np.uint8),  # real webcam
    }
    monkeypatch.setattr(camera, "_grab", lambda i: frames.get(i))
    monkeypatch.setattr(camera, "_chosen_index", None)
    assert camera.capture_photo() is frames[1]
    assert camera._chosen_index == 1


async def test_show_in_browser_opens_chrome_with_specific_search(monkeypatch):
    launched = []
    monkeypatch.setattr(camera, "_chrome_path", lambda: r"C:\Chrome\chrome.exe")
    monkeypatch.setattr(camera.subprocess, "Popen", lambda args, **kw: launched.append(args))
    ctx = ToolContext(user_id=1, settings=Settings())

    result = await camera.ShowInBrowserTool().execute(ctx, query="Logitech M185 mouse", kind="shopping")

    assert result.success and "Chrome" in result.summary
    assert launched == [[r"C:\Chrome\chrome.exe",
                         "https://www.google.com/search?tbm=shop&q=Logitech+M185+mouse"]]


def test_camera_tools_registered():
    from app.tools.registry import default_registry

    names = {t.name for t in default_registry().all()}
    assert {"look_through_camera", "show_in_browser"} <= names
