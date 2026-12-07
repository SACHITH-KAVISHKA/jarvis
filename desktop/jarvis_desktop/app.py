"""JARVIS desktop app entry point: HUD + tray + voice loop + backend."""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from logging.handlers import RotatingFileHandler

from jarvis_desktop import winplatform
from jarvis_desktop.assistant import EventsPoller, VoiceLoop
from jarvis_desktop.backend import BackendClient, BackendError, BackendProcess
from jarvis_desktop.config import BACKEND_DIR, LOG_DIR, DesktopConfig, ensure_dirs, read_env_file
from jarvis_desktop.hud import Bridge, Hud
from jarvis_desktop.speech import Speaker

log = logging.getLogger("jarvis")


def setup_logging() -> None:
    ensure_dirs()
    handler = RotatingFileHandler(LOG_DIR / "desktop.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr:  # console runs (python -m jarvis_desktop) also print logs
        root.addHandler(logging.StreamHandler())
    for noisy in ("httpx", "httpcore", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def greeting(address: str) -> str:
    hour = datetime.now().hour
    part = "morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 18 else "evening"
    who = f", {address}" if address else ""
    return f"Good {part}{who}. All systems are online."


class DesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.cfg = DesktopConfig.load()
        self.bridge = Bridge()
        self.client = BackendClient(self.cfg.backend_url)
        self.backend = BackendProcess(self.client)
        self.speaker = Speaker(self.cfg.voice)
        self.loop: VoiceLoop | None = None
        self.mic = None
        self.muted = False
        self._quitting = False
        self._startup_warning = ""

        self.hud = Hud(root, self.bridge, on_text=self.submit_text, on_talk=self.talk_now,
                       on_quit=self.quit, speaker_level=lambda: self.speaker.level,
                       core_size=self.cfg.core_size)
        self.bridge.set_state("starting", "Starting…")
        self.tray = self._make_tray()
        root.protocol("WM_DELETE_WINDOW", self.hud.hide)
        threading.Thread(target=self._startup, name="jarvis-startup", daemon=True).start()
        # Independent of startup, so a stuck/failed start still gets recovered.
        threading.Thread(target=self._watch_backend, name="jarvis-watchdog", daemon=True).start()

    # ------------------------------------------------------------- startup

    def _startup(self) -> None:
        def status(msg: str) -> None:
            log.info("Startup: %s", msg)
            self.bridge.set_state("starting", msg)

        log.info("JARVIS desktop starting (backend %s, voice %s)", self.cfg.backend_url, self.cfg.voice)
        health: dict = {}
        try:
            if self.cfg.start_backend:
                health = self.backend.ensure_running(on_status=status)
            else:
                health = self.client.health() or {}
        except BackendError as exc:
            log.error("Backend unavailable: %s", exc)
            self.bridge.set_state("error", str(exc))
            # The HUD shows no text, so problems are spoken.
            threading.Thread(target=self.speaker.speak, args=(str(exc),), daemon=True).start()

        mic = detector = None
        try:
            from jarvis_desktop.audio import MicStream

            status("Opening microphone…")
            mic = MicStream()
            mic.start()
        except Exception as exc:  # noqa: BLE001
            log.warning("No microphone: %s", exc)
            mic = None
        if mic is not None:
            try:
                from jarvis_desktop.audio import WakeWordDetector

                status("Loading wake word…")
                detector = WakeWordDetector(self.cfg.wake_threshold)
            except Exception as exc:  # noqa: BLE001
                log.exception("Wake word unavailable")
                self._startup_warning = "My wake word isn't working. Press Control Alt J to talk to me."
        self.mic = mic
        if mic is None:
            self._startup_warning = ("I can't find a microphone. You can still type to me: "
                                     "right-click my core and choose type a command.")
        log.info("Ready: backend=%s ai=%s mic=%s wake_word=%s", bool(health),
                 health.get("ai_provider"), mic is not None, detector is not None)

        clap = None
        if mic is not None and self.cfg.clap_wake:
            from jarvis_desktop.triggers import ClapDetector

            clap = ClapDetector(self.cfg.clap_sensitivity)
        self.loop = VoiceLoop(client=self.client, speaker=self.speaker, ui=self.bridge,
                              mic=mic, detector=detector, clap=clap, address=self.cfg.address)
        if mic is not None and self.cfg.wake_phrases:
            threading.Thread(target=self._load_phrases, name="jarvis-phrases", daemon=True).start()
        if self.muted:
            self.loop.muted.set()
        self.loop.start()
        EventsPoller(self.client, self.loop).start()
        if self.cfg.hotkey_enabled and winplatform.is_windows():
            winplatform.GlobalHotkey(self.talk_now).start()

        address = read_env_file(BACKEND_DIR / ".env").get("ADDRESS_AS", "sir")
        if self._startup_warning:
            self.loop.say(self._startup_warning)
        if not health:
            return
        if health.get("ai_provider") in ("not_configured", "error") or not self.cfg.ai_key_present:
            self.loop.say("I'm online, but I can't reach my AI service. Please add a valid "
                          "Gemini API key to the backend dot env file, then restart me.")
        else:
            self.loop.say(greeting(address))

    WATCHDOG_INTERVAL = 15.0

    def _watch_backend(self) -> None:
        """Keep the brain alive: if the backend stops (or wasn't ready at boot,
        e.g. MySQL still starting), restart it instead of staying silent."""
        import time

        failures = 0
        while not self._quitting:
            time.sleep(self.WATCHDOG_INTERVAL)
            if self._quitting:
                return
            if self.client.health():
                if failures:
                    log.info("Backend is back")
                    self.bridge.set_state("idle", "")
                failures = 0
                continue
            failures += 1
            log.warning("Backend not responding (check %d)", failures)
            if failures == 2:
                self.bridge.set_state("error", "Backend down")
            if failures >= 2 and self.cfg.start_backend:
                try:
                    self.backend.ensure_running(on_status=lambda m: log.info("Watchdog: %s", m))
                    log.info("Watchdog restarted the backend")
                    self.bridge.set_state("idle", "")
                    failures = 0
                except BackendError as exc:
                    log.warning("Watchdog could not start the backend: %s", exc)
                    time.sleep(min(120, 15 * failures))  # back off, then try again

    def _load_phrases(self) -> None:
        """'Wake up buddy' needs a ~40 MB offline model: load it in the background."""
        try:
            from jarvis_desktop.triggers import PhraseDetector, ensure_vosk_model

            model_dir = ensure_vosk_model(download=True)
            if model_dir is None:
                return
            detector = PhraseDetector(model_dir, self.cfg.wake_phrases)
            if self.loop is not None:
                self.loop.phrase = detector
            log.info("Wake phrases ready: %s", ", ".join(self.cfg.wake_phrases))
        except Exception as exc:  # noqa: BLE001 - optional feature
            log.warning("Wake phrases unavailable: %s", exc)

    # ------------------------------------------------------------- actions

    def talk_now(self) -> None:
        if self.loop:
            if self.loop.speaking:
                self.loop.interrupt()
            self.loop.talk_now()

    def submit_text(self, text: str) -> None:
        if self.loop:
            self.loop.submit_text(text)

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if self.loop:
            if muted:
                self.loop.muted.set()
                self.bridge.set_state("muted", "Microphone muted")
            else:
                self.loop.muted.clear()
                self.bridge.set_state("idle", 'Say "Hey Jarvis"')

    # ---------------------------------------------------------------- tray

    def _make_tray(self):
        try:
            import pystray
        except ImportError:
            log.warning("pystray missing: no tray icon")
            return None
        on_ui = self.bridge.call  # tray callbacks run on pystray's thread

        def toggle_autostart(icon, item):
            try:
                winplatform.set_autostart(not winplatform.autostart_enabled())
            except Exception as exc:  # noqa: BLE001
                log.warning("Autostart change failed: %s", exc)

        menu = pystray.Menu(
            pystray.MenuItem("Show / hide JARVIS", lambda: on_ui(self.hud.toggle), default=True),
            pystray.MenuItem("Talk now  (Ctrl+Alt+J)", lambda: on_ui(self.talk_now)),
            pystray.MenuItem("Type a command…", lambda: on_ui(self.hud.prompt_text)),
            pystray.MenuItem("Mute microphone", lambda: on_ui(lambda: self.set_muted(not self.muted)),
                             checked=lambda item: self.muted),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Start with Windows", toggle_autostart,
                             checked=lambda item: winplatform.is_windows() and winplatform.autostart_enabled()),
            pystray.MenuItem("Open chat history (web)", lambda: webbrowser.open("http://localhost:5173")),
            pystray.MenuItem("Open logs folder", lambda: webbrowser.open(LOG_DIR.as_uri())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit JARVIS", lambda: on_ui(self.quit)),
        )
        icon = pystray.Icon("JARVIS", winplatform.draw_icon_image(64), "JARVIS", menu)
        icon.run_detached()
        return icon

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.bridge.set_state("starting", "Shutting down…")
        if self.loop:
            self.loop.shutdown()
        if self.mic:
            try:
                self.mic.stop()
            except Exception:  # noqa: BLE001
                pass
        if self.tray:
            self.tray.stop()
        self.backend.stop()
        self.root.destroy()


def _enable_dpi_awareness() -> None:
    try:  # crisp rendering on scaled (125%/150%) displays
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    setup_logging()
    if winplatform.is_windows():
        if not winplatform.acquire_single_instance():
            log.info("JARVIS is already running")
            return 0
        _enable_dpi_awareness()
    root = tk.Tk()
    app = DesktopApp(root)
    try:
        root.mainloop()
    finally:
        if not app._quitting:
            app._quitting = True
            if app.loop:
                app.loop.shutdown()
            app.backend.stop()
            if app.tray:
                app.tray.stop()
    return 0
