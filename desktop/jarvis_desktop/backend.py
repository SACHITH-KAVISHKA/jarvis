"""Talks to the JARVIS backend and starts it if needed.

The backend (FastAPI on 127.0.0.1:8000) is the brain: Gemini, tools, MySQL.
The desktop app is the ears, voice and face.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from typing import Any

import httpx

from jarvis_desktop.config import BACKEND_DIR, LOG_DIR, VENV_SCRIPTS

log = logging.getLogger("jarvis.backend")
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class BackendError(Exception):
    pass


class BackendClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self._http = httpx.Client(base_url=base_url, timeout=httpx.Timeout(120, connect=5))
        self.conversation_id: int | None = None
        self._last_used = 0.0

    # A new conversation after 10 idle minutes keeps context relevant and short.
    def _conversation(self) -> int | None:
        if time.monotonic() - self._last_used > 600:
            self.conversation_id = None
        self._last_used = time.monotonic()
        return self.conversation_id

    def health(self) -> dict[str, Any] | None:
        try:
            resp = self._http.get("/api/health", timeout=4)
            return resp.json() if resp.status_code == 200 else None
        except httpx.HTTPError:
            return None

    def _post(self, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            resp = self._http.post(path, **kwargs)
        except httpx.HTTPError as exc:
            raise BackendError("I can't reach my backend right now.") from exc
        if resp.status_code != 200:
            try:
                message = resp.json().get("error", {}).get("message", "")
            except ValueError:
                message = ""
            raise BackendError(message or f"Backend error {resp.status_code}")
        data = resp.json()
        if data.get("conversation_id"):
            self.conversation_id = data["conversation_id"]
        return data

    def voice(self, audio: bytes, mime: str = "audio/wav", filename: str = "command.wav") -> dict[str, Any]:
        cid = self._conversation()
        form = {"conversation_id": str(cid)} if cid else {}
        return self._post("/api/agent/voice", files={"audio": (filename, audio, mime)}, data=form)

    def command(self, text: str) -> dict[str, Any]:
        return self._post("/api/agent/command", json={
            "text": text, "conversation_id": self._conversation(), "channel": "voice"})

    def events(self, after: int, timeout: float = 25) -> dict[str, Any]:
        resp = self._http.get("/api/agent/events", params={"after": after, "timeout": timeout},
                              timeout=timeout + 10)
        return resp.json()


class BackendProcess:
    """Starts uvicorn (hidden) when the backend isn't already running."""

    def __init__(self, client: BackendClient) -> None:
        self.client = client
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()  # startup and the watchdog may both call this

    def ensure_running(self, on_status=lambda msg: None, timeout: float = 90) -> dict[str, Any]:
        with self._lock:
            return self._ensure_running(on_status, timeout)

    def _ensure_running(self, on_status, timeout: float) -> dict[str, Any]:
        health = self.client.health()
        if health:
            return health
        python = VENV_SCRIPTS / "python.exe"
        if not python.exists():
            raise BackendError("Backend virtual environment not found. Run start-jarvis.bat once.")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        on_status("Updating database…")
        migrate = subprocess.run(
            [str(python), "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR,
            capture_output=True, text=True, creationflags=NO_WINDOW,
        )
        if migrate.returncode != 0:
            log.error("Migrations failed:\n%s", migrate.stderr[-2000:])
            raise BackendError("Database is not reachable. Is MySQL running?")
        on_status("Starting my brain…")
        logfile = open(LOG_DIR / "backend.log", "ab")  # noqa: SIM115 - lives with the process
        env = dict(os.environ, PYTHONUNBUFFERED="1")  # write logs immediately, not on exit
        self.proc = subprocess.Popen(
            [str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=BACKEND_DIR, stdout=logfile, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, env=env,
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise BackendError("The backend stopped while starting. See logs\\backend.log.")
            health = self.client.health()
            if health:
                return health
            time.sleep(0.5)
        raise BackendError("The backend took too long to start.")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
