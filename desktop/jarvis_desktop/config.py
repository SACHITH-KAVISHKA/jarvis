"""Desktop app configuration.

Read from backend/.env (one config file for the whole app). Only DESKTOP_* and
a few shared keys are used here; the AI key never leaves the backend.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
VENV_SCRIPTS = BACKEND_DIR / ".venv" / "Scripts"
DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "JARVIS"
LOG_DIR = DATA_DIR / "logs"


def read_env_file(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE parser (comments and blank lines ignored)."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        values[key.strip()] = value
    return values


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass
class DesktopConfig:
    backend_url: str = "http://127.0.0.1:8000"
    voice: str = "en-GB-RyanNeural"        # Microsoft neural voice (edge-tts)
    wake_threshold: float = 0.5            # openWakeWord score needed to wake
    hotkey_enabled: bool = True            # Ctrl+Alt+J push-to-talk
    start_backend: bool = True             # launch the backend if it isn't running
    core_size: int = 340                   # size of the animated core, in pixels
    clap_wake: bool = True                 # double clap / double knock wakes JARVIS
    clap_sensitivity: float = 1.0          # higher = reacts to softer claps
    wake_phrases: tuple[str, ...] = ("wake up buddy", "wake up jarvis", "jarvis wake up")
    address: str = "sir"
    ai_key_present: bool = False

    @classmethod
    def load(cls) -> "DesktopConfig":
        env = read_env_file(BACKEND_DIR / ".env")
        return cls(
            backend_url=env.get("DESKTOP_BACKEND_URL", cls.backend_url).rstrip("/"),
            voice=env.get("DESKTOP_VOICE", cls.voice) or cls.voice,
            wake_threshold=min(0.95, max(0.2, _float(env.get("DESKTOP_WAKE_THRESHOLD"), cls.wake_threshold))),
            hotkey_enabled=env.get("DESKTOP_HOTKEY", "true").lower() != "false",
            start_backend=env.get("DESKTOP_START_BACKEND", "true").lower() != "false",
            core_size=int(_float(env.get("DESKTOP_CORE_SIZE"), cls.core_size)),
            clap_wake=env.get("DESKTOP_CLAP_WAKE", "true").lower() != "false",
            clap_sensitivity=_float(env.get("DESKTOP_CLAP_SENSITIVITY"), cls.clap_sensitivity),
            wake_phrases=tuple(p.strip().lower() for p in env.get(
                "DESKTOP_WAKE_PHRASES", ",".join(cls.wake_phrases)).split(",") if p.strip()),
            address=env.get("ADDRESS_AS", cls.address),
            ai_key_present=bool(env.get("AI_API_KEY")),
        )


def ensure_dirs() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
