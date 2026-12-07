"""Microphone input, offline wake word, and command recording.

Everything in this module runs locally. Audio only leaves the PC after the wake
word fires (the recorded command is sent to the backend for transcription).
"""
from __future__ import annotations

import io
import logging
import queue
import wave
from collections import deque
from collections.abc import Callable

import numpy as np

log = logging.getLogger("jarvis.audio")

SAMPLE_RATE = 16_000
FRAME = 1_280  # 80 ms: the frame size openWakeWord expects


def rms(frame: np.ndarray) -> float:
    if frame.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))


def to_wav(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(samples.astype(np.int16).tobytes())
    return buf.getvalue()


def encode_for_upload(samples: np.ndarray) -> tuple[bytes, str, str]:
    """Compress a recording for upload: Opus/OGG is ~9x smaller than WAV, which
    matters on slow connections. Falls back to WAV if encoding is unavailable."""
    try:
        import soundfile as sf

        buf = io.BytesIO()
        sf.write(buf, samples.astype(np.int16), SAMPLE_RATE, format="OGG", subtype="OPUS")
        return buf.getvalue(), "audio/ogg", "command.ogg"
    except Exception as exc:  # noqa: BLE001
        log.debug("Opus encoding unavailable (%s); sending WAV", exc)
        return to_wav(samples), "audio/wav", "command.wav"


class MicStream:
    """Continuous 16 kHz mono capture into a bounded queue of 80 ms frames."""

    def __init__(self) -> None:
        import sounddevice as sd

        self._q: queue.Queue[np.ndarray] = queue.Queue(maxsize=250)  # ~20 s
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME,
            callback=self._callback,
        )

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        frame = indata[:, 0].copy()
        try:
            self._q.put_nowait(frame)
        except queue.Full:  # we were busy; drop the oldest audio
            try:
                self._q.get_nowait()
                self._q.put_nowait(frame)
            except queue.Empty:
                pass

    def start(self) -> None:
        self._stream.start()

    def stop(self) -> None:
        self._stream.stop()
        self._stream.close()

    def read(self, timeout: float = 0.5) -> np.ndarray | None:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                return


class WakeWordDetector:
    """openWakeWord's pretrained "hey jarvis" model, run with ONNX on the CPU."""

    MODEL = "hey_jarvis"

    def __init__(self, threshold: float = 0.5) -> None:
        import openwakeword
        from openwakeword.model import Model

        self.threshold = threshold
        try:
            self._model = Model(wakeword_models=[self.MODEL], inference_framework="onnx")
        except Exception:  # first run: model files not downloaded yet
            log.info("Downloading wake-word model (one time, a few MB)...")
            openwakeword.utils.download_models(model_names=[self.MODEL])
            self._model = Model(wakeword_models=[self.MODEL], inference_framework="onnx")

    def score(self, frame: np.ndarray) -> float:
        prediction = self._model.predict(frame)
        return max(prediction.values()) if prediction else 0.0

    def detected(self, frame: np.ndarray, threshold: float | None = None) -> bool:
        return self.score(frame) >= (threshold or self.threshold)

    def reset(self) -> None:
        self._model.reset()


class NoiseFloor:
    """Tracks background loudness so speech detection adapts to the room."""

    def __init__(self, initial: float = 200.0) -> None:
        self.value = initial

    def update(self, level: float) -> None:
        if level < self.value * 4 or level < 1500:  # ignore loud speech bursts
            self.value = 0.95 * self.value + 0.05 * max(level, 30.0)

    @property
    def speech_threshold(self) -> float:
        return max(self.value * 2.8, 350.0)


def record_command(
    read: Callable[[], np.ndarray | None],
    noise: NoiseFloor,
    *,
    start_timeout: float = 5.0,
    max_seconds: float = 15.0,
    end_silence: float = 0.9,
    on_level: Callable[[float], None] | None = None,
    should_stop: Callable[[], bool] = lambda: False,
) -> np.ndarray | None:
    """Record one utterance: wait for speech, stop after a pause.

    Returns int16 samples, or None if nobody spoke within `start_timeout`.
    """
    frame_s = FRAME / SAMPLE_RATE
    threshold = noise.speech_threshold
    pre_roll: deque[np.ndarray] = deque(maxlen=5)  # keep ~0.4 s before speech starts
    captured: list[np.ndarray] = []
    started = False
    loud_run = 0
    silence = 0.0
    waited = 0.0
    total = 0.0

    while not should_stop():
        frame = read()
        if frame is None:
            waited += 0.5
            if not started and waited >= start_timeout:
                return None
            continue
        level = rms(frame)
        if on_level:
            on_level(min(1.0, level / 6000))
        if not started:
            pre_roll.append(frame)
            waited += frame_s
            loud_run = loud_run + 1 if level > threshold else 0
            if loud_run >= 2:  # 160 ms of speech: it's real, not a click
                started = True
                captured.extend(pre_roll)
            elif waited >= start_timeout:
                return None
            continue
        captured.append(frame)
        total += frame_s
        silence = silence + frame_s if level < threshold * 0.7 else 0.0
        if silence >= end_silence or total >= max_seconds:
            break
    if not captured:
        return None
    return np.concatenate(captured)
