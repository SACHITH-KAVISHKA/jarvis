"""Text-free holographic HUD: an animated core floating on the desktop.

No panel, no words: just an original film-inspired hologram (rotating tick ring,
segmented arcs, a voice-reactive bar ring and a glowing core) drawn with Pillow
and shown through a Windows *layered window* (UpdateLayeredWindow), which gives
true per-pixel transparency, so only the glowing shape appears on the desktop.

State is shown by colour and motion only:
    cyan, slow       standing by        bright cyan, bars   listening
    amber, fast spin working            cyan, pulsing       speaking
    red              needs attention    grey                muted

Interaction: click = talk, drag = move, right-click = menu.

Threading: Tk is not thread-safe. Other threads talk to the HUD only through
`Bridge`, a queue drained on the Tk thread every frame.
"""
from __future__ import annotations

import ctypes
import math
import queue
import sys
import time
import tkinter as tk
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

STATE_COLORS = {
    "starting": (120, 170, 200),
    "idle": (64, 196, 255),
    "listening": (90, 232, 255),
    "thinking": (255, 176, 64),
    "speaking": (110, 220, 255),
    "muted": (120, 128, 140),
    "error": (255, 72, 80),
}
# Overall opacity per state: quiet when idle, bright when active.
STATE_OPACITY = {"idle": 0.55, "starting": 0.5, "muted": 0.4}
# Rotation speed multipliers.
STATE_SPEED = {"thinking": 4.0, "listening": 1.6, "speaking": 1.3, "error": 0.6}

# A fixed pattern of bright/dim segments for the segmented ring.
_SEGMENTS = [1, 1, 0, 1, 0, 0, 1, 1, 1, 0, 1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 1]


class Bridge:
    """Thread-safe UI interface used by the voice loop (implements assistant.UI).

    The HUD shows no text, so captions are accepted but not displayed.
    """

    def __init__(self) -> None:
        self.q: queue.Queue[tuple] = queue.Queue()

    def set_state(self, state: str, detail: str = "") -> None:
        self.q.put(("state", state))

    def set_level(self, level: float) -> None:
        self.q.put(("level", level))

    def heard(self, text: str) -> None:  # noqa: ARG002 - no captions by design
        pass

    def replied(self, text: str, actions: list[dict[str, Any]]) -> None:  # noqa: ARG002
        self.q.put(("pulse",))

    def notice(self, text: str) -> None:  # noqa: ARG002
        self.q.put(("pulse",))

    def call(self, fn: Callable[[], None]) -> None:
        """Run fn on the UI thread (used by the tray icon's thread)."""
        self.q.put(("call", fn))

    def show(self) -> None:
        self.q.put(("show",))

    def hide(self) -> None:
        self.q.put(("hide",))


# --------------------------------------------------------------- rendering


def _rgba(color: tuple[int, int, int], alpha: float) -> tuple[int, int, int, int]:
    return (*color, max(0, min(255, int(alpha * 255))))


class HoloRenderer:
    """Draws one RGBA frame of the hologram.

    Speed: rings whose shape never changes (ticks, segments, dashes) are drawn
    ONCE as supersampled alpha masks and only rotated each frame; just the
    voice-reactive parts are redrawn per frame. This keeps a large core cheap.
    """

    SS = 2  # supersampling for smooth edges

    def __init__(self, size: int) -> None:
        self.size = size
        self._glow: dict[tuple[int, int, int], Image.Image] = {}
        self._masks = self._static_masks()
        yy, xx = np.ogrid[:size, :size]
        self._dist = np.hypot(xx - size / 2, yy - size / 2).astype(np.float32)

    # ---------------------------------------------------------- static parts

    def _static_masks(self) -> dict[str, Image.Image]:
        S = self.size * self.SS
        c = R = S / 2

        def layer() -> tuple[Image.Image, ImageDraw.ImageDraw]:
            img = Image.new("L", (S, S), 0)
            return img, ImageDraw.Draw(img)

        ticks, d = layer()
        r_out = R * 0.95
        for i in range(120):
            a = math.radians(i * 3)
            major = i % 10 == 0
            r_in = r_out - R * (0.065 if major else 0.028)
            d.line([(c + r_out * math.cos(a), c + r_out * math.sin(a)),
                    (c + r_in * math.cos(a), c + r_in * math.sin(a))],
                   fill=int(255 * (0.85 if major else 0.35)), width=3 * self.SS // 2 if major else self.SS)
        d.ellipse([c - R * 0.865, c - R * 0.865, c + R * 0.865, c + R * 0.865], outline=64, width=self.SS)

        segments, d = layer()
        r = R * 0.80
        for i, bright in enumerate(_SEGMENTS):
            d.arc([c - r, c - r, c + r, c + r], i * 15, i * 15 + 11,
                  fill=int(255 * (0.9 if bright else 0.28)), width=int(R * 0.045))

        dashes, d = layer()
        r = R * 0.40
        for i in range(36):
            d.arc([c - r, c - r, c + r, c + r], i * 10, i * 10 + 5, fill=140, width=max(1, int(R * 0.018)))
        d.ellipse([c - R * 0.47, c - R * 0.47, c + R * 0.47, c + R * 0.47], outline=90, width=self.SS)

        size = (self.size, self.size)
        return {name: m.resize(size, Image.LANCZOS) for name, m in
                (("ticks", ticks), ("segments", segments), ("dashes", dashes))}

    def _glow_for(self, color: tuple[int, int, int]) -> Image.Image:
        if color not in self._glow:
            S = self.size
            img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            ImageDraw.Draw(img).ellipse([S * 0.22, S * 0.22, S * 0.78, S * 0.78], fill=(*color, 120))
            self._glow[color] = img.filter(ImageFilter.GaussianBlur(S * 0.09))
        return self._glow[color]

    # ----------------------------------------------------------------- frame

    def render(self, state: str, angle: float, level: float, t: float, opacity: float) -> Image.Image:
        size = self.size
        color = STATE_COLORS.get(state, STATE_COLORS["idle"])
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

        # Soft glow, stronger with sound.
        glow = self._glow_for(color)
        k = (0.45 + 0.55 * level) * opacity
        img.alpha_composite(Image.merge("RGBA", (*glow.split()[:3], glow.getchannel("A").point(lambda v: int(v * k)))))

        # Static rings: rotate the pre-drawn masks (each at its own speed/direction).
        alpha = ImageChops.lighter(
            ImageChops.lighter(
                self._masks["ticks"].rotate(-angle * 0.15, resample=Image.BILINEAR),
                self._masks["segments"].rotate(angle * 0.45, resample=Image.BILINEAR),
            ),
            self._masks["dashes"].rotate(-angle * 0.8, resample=Image.BILINEAR),
        )
        img.alpha_composite(self._colorize(alpha, color, opacity))

        # Live parts: voice bars and spinning arcs, redrawn each frame.
        S = size * self.SS
        c = R = S / 2
        live = Image.new("L", (S, S), 0)
        d = ImageDraw.Draw(live)
        r_bar = R * 0.63
        bar_alpha = int(255 * (0.45 + 0.5 * level))
        for i in range(72):
            a = math.radians(i * 5 - angle * 0.3)
            wave = abs(math.sin(i * 0.61 + t * 5.0) * math.sin(i * 0.23 - t * 2.7))
            length = R * (0.018 + level * 0.15 * (0.25 + 0.75 * wave))
            d.line([(c + r_bar * math.cos(a), c + r_bar * math.sin(a)),
                    (c + (r_bar + length) * math.cos(a), c + (r_bar + length) * math.sin(a))],
                   fill=bar_alpha, width=3 * self.SS // 2)
        r = R * 0.53
        for k3 in range(3):
            start = angle * 1.1 + k3 * 120
            d.arc([c - r, c - r, c + r, c + r], start, start + 55 + 20 * level, fill=242, width=int(R * 0.05))
        img.alpha_composite(self._colorize(live.resize((size, size), Image.LANCZOS), color, opacity))

        # Core: white-hot centre fading smoothly into the state colour.
        breathe = 0.5 + 0.5 * math.sin(t * (1.8 if state == "idle" else 3.6))
        radius = (size / 2) * (0.20 + 0.07 * level + 0.015 * breathe)
        core, offset = self._core(color, radius, opacity)
        img.alpha_composite(core, offset)
        return img

    @staticmethod
    def _colorize(mask: Image.Image, color: tuple[int, int, int], opacity: float) -> Image.Image:
        bands = [Image.new("L", mask.size, v) for v in color]
        return Image.merge("RGBA", (*bands, mask.point(lambda v: int(v * opacity))))

    def _core(self, color: tuple[int, int, int], radius: float, opacity: float) -> tuple[Image.Image, tuple[int, int]]:
        """Radial core gradient, computed only on the small square around it."""
        S = self.size
        half = int(radius) + 2
        lo, hi = max(0, S // 2 - half), min(S, S // 2 + half)
        f = self._dist[lo:hi, lo:hi] / max(radius, 1.0)  # 0 centre .. 1 rim
        whiteness = np.clip((0.55 - f) / 0.55, 0, 1)[..., None]
        base = np.array(color, dtype=np.float32)
        rgb = base + (255 - base) * whiteness
        alpha = np.clip(1.0 - (f - 0.55) / 0.45, 0, 1) * (0.97 * 255 * opacity)
        out = np.dstack([rgb, alpha[..., None]]).astype(np.uint8)
        return Image.fromarray(out, "RGBA"), (lo, lo)


# ------------------------------------------------------- layered window (Win32)


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class LayeredWindow:
    """Shows RGBA frames on a Tk toplevel with true per-pixel alpha."""

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TOOLWINDOW = 0x00000080  # no taskbar button
    WS_EX_TOPMOST = 0x00000008

    def __init__(self, root: tk.Tk, size: int) -> None:
        u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32  # type: ignore[attr-defined]
        u32.GetParent.restype = wintypes.HWND
        u32.GetParent.argtypes = [wintypes.HWND]
        u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        u32.GetDC.restype = wintypes.HDC
        u32.GetDC.argtypes = [wintypes.HWND]
        g32.CreateCompatibleDC.restype = wintypes.HDC
        g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g32.CreateDIBSection.restype = wintypes.HBITMAP
        g32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                         ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        g32.SelectObject.restype = wintypes.HGDIOBJ
        g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        u32.UpdateLayeredWindow.restype = wintypes.BOOL
        u32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
            wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
            ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD]
        self.u32 = u32
        self.size = size
        root.update_idletasks()
        self.hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
        style = u32.GetWindowLongPtrW(self.hwnd, self.GWL_EXSTYLE)
        u32.SetWindowLongPtrW(self.hwnd, self.GWL_EXSTYLE,
                              style | self.WS_EX_LAYERED | self.WS_EX_TOOLWINDOW | self.WS_EX_TOPMOST)

        self.hdc_screen = u32.GetDC(None)
        self.hdc_mem = g32.CreateCompatibleDC(self.hdc_screen)
        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth, bmi.biHeight = size, -size  # negative = top-down rows
        bmi.biPlanes, bmi.biBitCount = 1, 32
        self.bits = ctypes.c_void_p()
        hbmp = g32.CreateDIBSection(self.hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        g32.SelectObject(self.hdc_mem, hbmp)
        self.blend = _BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel alpha

    def show(self, frame: Image.Image, x: int, y: int) -> None:
        # Windows wants premultiplied BGRA; Pillow packs it in C (~8x faster than numpy).
        data = frame.tobytes("raw", "BGRa")
        ctypes.memmove(self.bits, data, len(data))
        self.u32.UpdateLayeredWindow(
            self.hwnd, self.hdc_screen, ctypes.byref(wintypes.POINT(x, y)),
            ctypes.byref(wintypes.SIZE(self.size, self.size)), self.hdc_mem,
            ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(self.blend), 2)  # ULW_ALPHA


def work_area(root: tk.Tk) -> tuple[int, int, int, int]:
    """Usable desktop rectangle, excluding the taskbar wherever it is docked."""
    try:
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # type: ignore[attr-defined]
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:  # noqa: BLE001 - non-Windows
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48


# ---------------------------------------------------------------------- HUD


class Hud:
    def __init__(
        self,
        root: tk.Tk,
        bridge: Bridge,
        *,
        on_text: Callable[[str], None],
        on_talk: Callable[[], None],
        on_quit: Callable[[], None] = lambda: None,
        speaker_level: Callable[[], float] = lambda: 0.0,
        core_size: int = 340,
    ) -> None:
        self.root = root
        self.bridge = bridge
        self.on_text = on_text
        self.on_talk = on_talk
        self.speaker_level = speaker_level
        self.state = "starting"
        self.level = 0.0
        self._target_level = 0.0
        self._opacity = 0.5
        self._pulse = 0.0
        self._angle = 0.0
        self._last_tick = time.monotonic()
        self._t0 = time.monotonic()
        self._press: tuple[int, int, int, int] | None = None
        self._dragging = False
        self._entry_win: tk.Toplevel | None = None

        k = max(1.0, root.winfo_fpixels("1i") / 96)  # Windows display scaling
        self.size = int(max(160, min(520, core_size)) * k)
        self.renderer = HoloRenderer(self.size)

        root.overrideredirect(True)
        root.configure(bg="black")
        left, top, right, bottom = work_area(root)
        self.x, self.y = right - self.size - int(12 * k), bottom - self.size - int(12 * k)
        root.geometry(f"{self.size}x{self.size}+{self.x}+{self.y}")
        self.layered = LayeredWindow(root, self.size) if sys.platform == "win32" else None

        root.bind("<ButtonPress-1>", self._on_press)
        root.bind("<B1-Motion>", self._on_drag)
        root.bind("<ButtonRelease-1>", self._on_release)
        self.menu = tk.Menu(root, tearoff=0)
        self.menu.add_command(label="Talk now", command=self.on_talk)
        self.menu.add_command(label="Type a command…", command=self.prompt_text)
        self.menu.add_separator()
        self.menu.add_command(label="Hide", command=self.hide)
        self.menu.add_command(label="Quit JARVIS", command=on_quit)
        root.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self._tick()

    # ------------------------------------------------------------- updates

    def _handle(self, item: tuple) -> None:
        kind = item[0]
        if kind == "state":
            self.state = item[1]
        elif kind == "level":
            self._target_level = max(0.0, min(1.0, item[1]))
        elif kind == "pulse":
            self._pulse = 1.0  # brief flash when a reply or reminder arrives
        elif kind == "call":
            item[1]()
        elif kind == "show":
            self.show()
        elif kind == "hide":
            self.hide()

    def _tick(self) -> None:
        try:
            while True:
                self._handle(self.bridge.q.get_nowait())
        except queue.Empty:
            pass

        now = time.monotonic()
        dt = min(0.25, now - self._last_tick)
        self._last_tick = now
        # Time-based: the spin speed is the same whatever the frame rate.
        self._angle = (self._angle + 24.0 * dt * STATE_SPEED.get(self.state, 1.0)) % 3600
        target = self.speaker_level() if self.state == "speaking" else self._target_level
        if self.state == "thinking":
            target = 0.25 + 0.15 * math.sin(time.monotonic() * 6)
        self.level += (max(target, self._pulse * 0.6) - self.level) * 0.3
        self._pulse *= 0.9
        want = STATE_OPACITY.get(self.state, 1.0)
        self._opacity += (want - self._opacity) * 0.12

        if self.layered is not None and self.root.state() != "withdrawn":
            frame = self.renderer.render(self.state, self._angle, self.level,
                                         time.monotonic() - self._t0, self._opacity)
            self.layered.show(frame, self.x, self.y)
        busy = self.state in ("listening", "thinking", "speaking")
        # 25 fps while active; 10 fps while standing by keeps CPU use low.
        self.root.after(40 if busy or self._pulse > 0.05 else 100, self._tick)

    # ------------------------------------------------------------ interaction

    def _on_press(self, e) -> None:
        self._press = (e.x_root, e.y_root, self.x, self.y)
        self._dragging = False

    def _on_drag(self, e) -> None:
        if not self._press:
            return
        dx, dy = e.x_root - self._press[0], e.y_root - self._press[1]
        if abs(dx) + abs(dy) > 6:
            self._dragging = True
        if self._dragging:
            self.x, self.y = self._press[2] + dx, self._press[3] + dy
            self.root.geometry(f"+{self.x}+{self.y}")

    def _on_release(self, _e) -> None:
        if self._press and not self._dragging:
            self.on_talk()  # a simple click means "listen now"
        self._press = None
        self._dragging = False

    def prompt_text(self) -> None:
        """Small on-demand command box (only shown when asked for)."""
        if self._entry_win is not None:
            self._entry_win.focus_force()
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#0b1422", highlightthickness=1, highlightbackground="#2a6f99")
        entry = tk.Entry(win, width=34, bg="#0b1422", fg="#d8f4ff", insertbackground="#7fdcff",
                         relief="flat", font=("Segoe UI", 11))
        entry.pack(padx=10, pady=8)
        win.update_idletasks()
        w = win.winfo_reqwidth()
        win.geometry(f"+{max(0, self.x + self.size // 2 - w // 2)}+{max(0, self.y - 48)}")

        def close(_e=None) -> None:
            self._entry_win = None
            win.destroy()

        def submit(_e=None) -> None:
            text = entry.get().strip()
            close()
            if text:
                self.on_text(text)

        entry.bind("<Return>", submit)
        entry.bind("<Escape>", close)
        entry.bind("<FocusOut>", close)
        self._entry_win = win
        win.after(50, lambda: (win.focus_force(), entry.focus_set()))

    def show(self) -> None:
        self.root.deiconify()

    def hide(self) -> None:
        self.root.withdraw()

    def toggle(self) -> None:
        if self.root.state() == "withdrawn":
            self.show()
        else:
            self.hide()
