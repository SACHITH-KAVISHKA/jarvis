"""Text-to-speech.

Primary: Microsoft neural voices via edge-tts (natural; needs internet).
Fallback: Windows' built-in SAPI voice via pyttsx3 (offline, more robotic).

Replies are synthesised sentence by sentence while earlier sentences play, so
JARVIS starts talking quickly, and can be interrupted at any moment.
"""
from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
import time

import numpy as np

log = logging.getLogger("jarvis.speech")
TTS_RATE = 24_000


def to_speakable(text: str) -> str:
    """Strip Markdown so replies sound natural (mirrors the web app's logic)."""
    text = re.sub(r"```[\s\S]*?```", " (code shown on screen) ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)
    text = re.sub(r"(\w)_(?=\w)", r"\1 ", text)
    text = re.sub(r"[*_~>#|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text)
    out: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # Merge only tiny fragments ("Yes.", "Sure."): keeping the first chunk short
        # means JARVIS starts talking sooner.
        if out and len(out[-1]) < 15:
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    return out


class Speaker:
    def __init__(self, voice: str) -> None:
        self.voice = voice
        self.level = 0.0  # current output loudness 0..1, for the HUD animation
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._edge_retry_at = 0.0  # after a network failure, retry the neural voice later

    # ---------------------------------------------------------------- public

    def stop(self) -> None:
        self._stop.set()

    def speak(self, text: str) -> None:
        """Blocking. Returns when done or interrupted by stop()."""
        text = to_speakable(text)
        if not text:
            return
        with self._lock:
            self._stop.clear()
            try:
                if time.monotonic() >= self._edge_retry_at:
                    self._speak_edge(text)
                    return
            except Exception as exc:  # noqa: BLE001 - offline etc.
                log.warning("Neural voice unavailable (%s); using Windows voice for 2 min",
                            type(exc).__name__)
                self._edge_retry_at = time.monotonic() + 120
            self._speak_sapi(text)
            self.level = 0.0

    def chime(self) -> None:
        """Short rising two-tone: 'I'm listening'."""
        t = np.linspace(0, 0.09, int(TTS_RATE * 0.09), False)
        env = np.sin(np.pi * np.linspace(0, 1, t.size))
        tone = np.concatenate([np.sin(2 * np.pi * 880 * t) * env, np.sin(2 * np.pi * 1320 * t) * env])
        self._play(np.int16(tone * 6000), interruptible=False)

    def cancel_cue(self) -> None:
        """Short falling two-tone: 'I didn't catch anything'."""
        t = np.linspace(0, 0.09, int(TTS_RATE * 0.09), False)
        env = np.sin(np.pi * np.linspace(0, 1, t.size))
        tone = np.concatenate([np.sin(2 * np.pi * 1100 * t) * env, np.sin(2 * np.pi * 740 * t) * env])
        self._play(np.int16(tone * 4500), interruptible=False)

    # ------------------------------------------------------------- internals

    def _synth_edge(self, sentence: str) -> np.ndarray:
        import edge_tts
        import miniaudio

        async def fetch() -> bytes:
            audio = bytearray()
            async for chunk in edge_tts.Communicate(sentence, self.voice).stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
            return bytes(audio)

        mp3 = asyncio.run(fetch())
        if not mp3:
            raise RuntimeError("empty audio")
        decoded = miniaudio.decode(
            mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=TTS_RATE
        )
        return np.frombuffer(decoded.samples, dtype=np.int16)

    def _speak_edge(self, text: str) -> None:
        sentences = split_sentences(text)
        ready: queue.Queue[np.ndarray | Exception | None] = queue.Queue(maxsize=3)

        def produce() -> None:
            for sentence in sentences:
                if self._stop.is_set():
                    break
                try:
                    ready.put(self._synth_edge(sentence))
                except Exception as exc:  # noqa: BLE001
                    ready.put(exc)
                    return
            ready.put(None)

        threading.Thread(target=produce, daemon=True).start()
        first = True
        while True:
            item = ready.get()
            if item is None:
                return
            if isinstance(item, Exception):
                if first:
                    raise item  # nothing spoken yet: let the caller fall back
                log.warning("Neural voice failed mid-reply: %s", item)
                return
            first = False
            if not self._play(item):
                return  # interrupted

    def _play(self, samples: np.ndarray, interruptible: bool = True) -> bool:
        import sounddevice as sd

        block = TTS_RATE // 20  # 50 ms
        with sd.OutputStream(samplerate=TTS_RATE, channels=1, dtype="int16") as out:
            for i in range(0, samples.size, block):
                if interruptible and self._stop.is_set():
                    self.level = 0.0
                    return False
                chunk = samples[i:i + block]
                self.level = min(1.0, float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / 5000)
                out.write(chunk.reshape(-1, 1))
        self.level = 0.0
        return True

    def _speak_sapi(self, text: str) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        for v in engine.getProperty("voices"):
            if re.search(r"(george|ryan|david|en-gb|english)", f"{v.name} {v.id}", re.I):
                engine.setProperty("voice", v.id)
                break
        engine.setProperty("rate", 185)

        done = threading.Event()

        def watch() -> None:  # lets stop() interrupt; exits when speech ends
            while not done.is_set():
                if self._stop.wait(0.1):
                    try:
                        engine.stop()
                    except Exception:  # noqa: BLE001
                        pass
                    return

        threading.Thread(target=watch, daemon=True).start()
        self.level = 0.4
        try:
            engine.say(text)
            engine.runAndWait()
        finally:
            done.set()
