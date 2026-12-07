"""Windows integration: global hotkey, single instance, start-with-Windows, icon."""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from jarvis_desktop.config import DATA_DIR, PROJECT_ROOT, VENV_SCRIPTS

log = logging.getLogger("jarvis.win")
NO_WINDOW = 0x08000000

MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
WM_HOTKEY = 0x0312
VK_J = 0x4A


class GlobalHotkey(threading.Thread):
    """Ctrl+Alt+J anywhere in Windows -> callback (push-to-talk)."""

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__(name="jarvis-hotkey", daemon=True)
        self.callback = callback
        self.registered = False

    def run(self) -> None:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_J):
            log.warning("Ctrl+Alt+J is already used by another program")
            return
        self.registered = True
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.callback()
                except Exception:  # noqa: BLE001
                    log.exception("Hotkey callback failed")


_mutex = None


def acquire_single_instance() -> bool:
    """False if JARVIS desktop is already running."""
    global _mutex
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    _mutex = kernel32.CreateMutexW(None, False, "Local\\JARVIS-Desktop-SingleInstance")
    return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


# ------------------------------------------------------------ shortcuts


def _shell_folder(name: str) -> Path:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{name}')"],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    ).stdout.strip()
    return Path(out)


def startup_shortcut() -> Path:
    return _shell_folder("Startup") / "JARVIS.lnk"


def create_shortcut(path: Path, *, icon: Path | None = None) -> None:
    """A .lnk that starts the desktop app without a console window."""
    target = VENV_SCRIPTS / "pythonw.exe"
    workdir = PROJECT_ROOT / "desktop"
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:JARVIS_LNK);"
        "$s.TargetPath=$env:JARVIS_TARGET;$s.Arguments='-m jarvis_desktop';"
        "$s.WorkingDirectory=$env:JARVIS_WORKDIR;$s.Description='JARVIS personal assistant';"
        "if($env:JARVIS_ICON){$s.IconLocation=$env:JARVIS_ICON};$s.Save()"
    )
    env = dict(os.environ, JARVIS_LNK=str(path), JARVIS_TARGET=str(target),
               JARVIS_WORKDIR=str(workdir), JARVIS_ICON=str(icon) if icon else "")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True,
                   capture_output=True, creationflags=NO_WINDOW)


def autostart_enabled() -> bool:
    return startup_shortcut().exists()


def set_autostart(enabled: bool) -> None:
    lnk = startup_shortcut()
    if enabled:
        create_shortcut(lnk, icon=ensure_icon_file())
    elif lnk.exists():
        lnk.unlink()


# ------------------------------------------------------------------ icon


def draw_icon_image(size: int = 256):
    """The JARVIS app icon (original design): concentric rings with a bright core."""
    from PIL import Image, ImageDraw, ImageFilter

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size
    d.ellipse([s * 0.02, s * 0.02, s * 0.98, s * 0.98], fill=(8, 14, 24, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([s * 0.22, s * 0.22, s * 0.78, s * 0.78], fill=(70, 200, 255, 160))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(s * 0.08)))
    d = ImageDraw.Draw(img)
    w = max(2, s // 40)
    d.ellipse([s * 0.12, s * 0.12, s * 0.88, s * 0.88], outline=(90, 220, 255, 255), width=w)
    for start in (20, 140, 260):
        d.arc([s * 0.2, s * 0.2, s * 0.8, s * 0.8], start, start + 70, fill=(150, 235, 255, 255), width=w * 2)
    d.ellipse([s * 0.38, s * 0.38, s * 0.62, s * 0.62], fill=(220, 250, 255, 255))
    return img


def ensure_icon_file() -> Path:
    path = DATA_DIR / "jarvis.ico"
    if not path.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        draw_icon_image(256).save(path, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path


def is_windows() -> bool:
    return sys.platform == "win32"
