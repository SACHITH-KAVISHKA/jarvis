"""Extra ways to wake JARVIS, all running offline on the microphone audio.

- ClapDetector: a double clap, or two quick knocks/taps on the laptop body.
- PhraseDetector: "wake up buddy" (and similar), using the Vosk offline speech
  recognizer restricted to a tiny grammar, so nothing leaves the PC.
"""
from __future__ import annotations

import json
import logging
import threading
import zipfile
from pathlib import Path

import numpy as np

from jarvis_desktop.config import DATA_DIR

log = logging.getLogger("jarvis.triggers")
SAMPLE_RATE = 16_000


class ClapDetector:
    """Detects two sharp transients (claps/knocks) 0.12-0.8 s apart.

    A clap or knock is *impulsive*: loudness jumps several-fold within ~10 ms
    and dies away within ~150 ms. Speech, music and steady noise rise more
    slowly and last longer, so they are rejected. Three or more transients in
    a row (applause, typing bursts) are ignored too.
    """

    SUB = 160                # 10 ms analysis slices
    MIN_GAP = 0.12           # seconds between the two claps
    MAX_GAP = 0.80
    MAX_DURATION = 0.15      # a clap must be over by then
    COOLDOWN = 2.0           # after a trigger, ignore further claps

    def __init__(self, sensitivity: float = 1.0) -> None:
        self.sensitivity = max(0.3, min(3.0, sensitivity))
        self.noise = 150.0           # running background loudness (RMS)
        self.prev_rms = 0.0
        self.clock = 0.0             # stream time in seconds
        self.claps: list[float] = []  # onset times of recent valid transients
        self._event: dict | None = None
        self._cooldown_until = 0.0
        self._pending_trigger_at: float | None = None
        self._last_onset = -10.0
        self._in_burst = False  # inside applause / a tapping rhythm

    TAIL = 0.08  # after a clap, this long must be quiet (rules out "p"/"t" + vowel)

    def reset(self) -> None:
        self.claps.clear()
        self._event = None
        self._pending_trigger_at = None
        self._in_burst = False

    def process(self, frame: np.ndarray) -> bool:
        """Feed an int16 frame; True when a double clap has just completed."""
        triggered = False
        x = frame.astype(np.float32)
        for start in range(0, len(x) - self.SUB + 1, self.SUB):
            sub = x[start:start + self.SUB]
            self.clock += self.SUB / SAMPLE_RATE
            if self._step(sub):
                triggered = True
        return triggered

    def _step(self, sub: np.ndarray) -> bool:
        rms = float(np.sqrt(np.mean(sub * sub))) + 1e-6
        peak = float(np.max(np.abs(sub)))
        now = self.clock
        onset_level = max(self.noise * 8.0, 1200.0) / self.sensitivity

        # Confirm a double clap only once no third clap follows (not applause).
        if self._pending_trigger_at is not None and now >= self._pending_trigger_at and self._event is None:
            self._pending_trigger_at = None
            if len(self.claps) == 2 and now >= self._cooldown_until:
                self.claps.clear()
                self._cooldown_until = now + self.COOLDOWN
                self.prev_rms = rms
                return True
            self.claps.clear()

        if self._event is not None and "tail_end" in self._event:
            ev = self._event
            ev["tail"] = max(ev["tail"], rms)
            if now >= ev["tail_end"]:
                # A real clap/knock leaves quiet behind; a consonant leads into a vowel.
                if ev["tail"] < max(self.noise * 4.0, ev["max"] * 0.2):
                    self._register(ev["start"])
                self._event = None
        elif self._event is not None:
            ev = self._event
            ev["max"] = max(ev["max"], rms)
            if rms < ev["max"] * 0.25:  # decayed: it was short and sharp
                if now - ev["start"] <= self.MAX_DURATION and ev["sharp"]:
                    ev["tail_end"] = now + self.TAIL
                    ev["tail"] = 0.0
                else:
                    self._event = None
            elif now - ev["start"] > self.MAX_DURATION:
                # Still loud: speech, music, a long noise. Not a clap; forget the sequence.
                self._event = None
                self.claps.clear()
                self._pending_trigger_at = None
        elif rms > onset_level and peak > 3000 / self.sensitivity and rms > self.prev_rms * 4.0:
            self._event = {"start": now, "max": rms, "sharp": self._broadband(sub)}
        else:
            # Quiet-ish: learn the background level (ignore loud moments).
            if rms < self.noise * 3:
                self.noise = 0.98 * self.noise + 0.02 * max(rms, 30.0)

        self.prev_rms = rms
        return False

    @staticmethod
    def _broadband(sub: np.ndarray) -> bool:
        """Claps/knocks spread energy across frequencies; vowels concentrate it low."""
        spectrum = np.abs(np.fft.rfft(sub * np.hanning(len(sub)))) ** 2
        freqs = np.fft.rfftfreq(len(sub), 1 / SAMPLE_RATE)
        total = float(spectrum.sum()) + 1e-9
        return float(spectrum[freqs >= 1500].sum()) / total > 0.15

    def _register(self, onset: float) -> None:
        gap = onset - self._last_onset
        if gap < self.MIN_GAP:
            return  # echo/rebound of the same clap
        self._last_onset = onset
        if self._in_burst:
            if gap <= self.MAX_GAP:
                return  # applause still going: ignore until it stops
            self._in_burst = False
        self.claps = [t for t in self.claps if onset - t <= self.MAX_GAP]
        self.claps.append(onset)
        if len(self.claps) == 2:
            self._pending_trigger_at = onset + 0.35  # wait briefly: is a third coming?
        elif len(self.claps) > 2:
            self._pending_trigger_at = None  # applause / tapping rhythm: ignore it all
            self.claps.clear()
            self._in_burst = True


# ----------------------------------------------------------------- phrases

VOSK_MODEL_NAME = "vosk-model-small-en-us-0.15"
VOSK_MODEL_URL = f"https://alphacephei.com/vosk/models/{VOSK_MODEL_NAME}.zip"
MODELS_DIR = DATA_DIR / "models"

DEFAULT_PHRASES = ("wake up buddy", "wake up jarvis", "jarvis wake up")

# Sound-alikes the recogniser may pick INSTEAD of a wake phrase. With a tiny
# grammar, anything similar would otherwise be forced onto "wake up buddy".
DECOY_PHRASES = (
    "what's up buddy", "what's up", "wake me up", "wake up", "hey buddy", "buddy",
    "make up", "shake it up", "pick up", "break up", "my buddy", "what up",
)


def _download_resumable(url: str, target: Path, attempts: int = 30) -> None:
    """Download with resume (HTTP Range) and retries; slow/flaky connections drop
    large downloads part-way, so partial data is kept and continued."""
    import time

    import httpx

    part = target.with_suffix(target.suffix + ".part")
    total: int | None = None
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if total is not None and have >= total:
            break
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with httpx.stream("GET", url, headers=headers, follow_redirects=True,
                              timeout=httpx.Timeout(60, connect=20)) as resp:
                if resp.status_code == 416:  # already complete
                    break
                resp.raise_for_status()
                if resp.status_code == 200 and have:  # server ignored Range: start over
                    have = 0
                    part.unlink(missing_ok=True)
                length = int(resp.headers.get("content-length", 0))
                total = have + length if length else total
                with open(part, "ab") as fh:
                    for chunk in resp.iter_bytes(65536):
                        fh.write(chunk)
        except httpx.HTTPError as exc:
            log.info("Download interrupted (%s), resuming (attempt %d)", type(exc).__name__, attempt)
            time.sleep(min(30, 2 * attempt))
            continue
        size = part.stat().st_size
        if total is None or size >= total:
            break
        log.info("Download cut short at %d/%d bytes, resuming", size, total)
    if not part.exists() or (total is not None and part.stat().st_size < total):
        raise OSError("Download did not complete")
    part.replace(target)


def ensure_vosk_model(download: bool = True) -> Path | None:
    """Path to the small English Vosk model, downloading it (~40 MB) if needed."""
    model_dir = MODELS_DIR / VOSK_MODEL_NAME
    if (model_dir / "am").exists():
        return model_dir
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    archive = MODELS_DIR / f"{VOSK_MODEL_NAME}.zip"
    if not archive.exists() or not zipfile.is_zipfile(archive):
        if not download:
            return None
        log.info("Downloading offline phrase model (~40 MB, one time)...")
        _download_resumable(VOSK_MODEL_URL, archive)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(MODELS_DIR)
    return model_dir if (model_dir / "am").exists() else None


class PhraseDetector:
    """Offline detection of wake phrases like "wake up buddy" (Vosk, grammar-limited).

    The recogniser may only output the listed phrases or "[unk]", which makes
    it light and accurate for this job; word confidences filter weak matches.
    """

    MIN_CONFIDENCE = 0.65

    def __init__(self, model_dir: Path, phrases: tuple[str, ...] = DEFAULT_PHRASES) -> None:
        import vosk

        vosk.SetLogLevel(-1)
        self.phrases = tuple(p.lower() for p in phrases)
        self._model = vosk.Model(str(model_dir))
        decoys = [d for d in DECOY_PHRASES if d not in self.phrases]
        grammar = json.dumps(list(self.phrases) + decoys + ["[unk]"])
        self._rec = vosk.KaldiRecognizer(self._model, SAMPLE_RATE, grammar)
        self._rec.SetWords(True)
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._rec.Reset()

    def process(self, frame: np.ndarray) -> bool:
        with self._lock:
            if not self._rec.AcceptWaveform(frame.astype(np.int16).tobytes()):
                return False
            result = json.loads(self._rec.Result())
        return self.matches(result)

    def flush(self) -> bool:
        """End of input (used in tests): evaluate whatever was heard."""
        with self._lock:
            result = json.loads(self._rec.FinalResult())
        return self.matches(result)

    def matches(self, result: dict) -> bool:
        text = result.get("text", "").strip()
        if not text or text not in self.phrases:
            return False
        words = result.get("result", [])
        confidence = min((w.get("conf", 0.0) for w in words), default=0.0)
        if confidence < self.MIN_CONFIDENCE:
            log.info("Wake phrase %r ignored (confidence %.2f)", text, confidence)
            return False
        log.info("Wake phrase heard: %r (confidence %.2f)", text, confidence)
        return True
