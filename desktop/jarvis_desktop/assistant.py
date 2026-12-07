"""The voice loop: wake word -> record -> backend -> speak -> (follow-up).

Runs on its own thread. UI updates go through the `ui` object (the Qt bridge
emits signals, so calls are thread-safe). No Qt imports here, so the loop can be
tested with fakes.
"""
from __future__ import annotations

import logging
import queue
import random
import threading
import time
from typing import Any, Protocol

import numpy as np

from jarvis_desktop.audio import NoiseFloor, encode_for_upload, record_command, rms
from jarvis_desktop.backend import BackendClient, BackendError

log = logging.getLogger("jarvis.loop")


class UI(Protocol):
    def set_state(self, state: str, detail: str = "") -> None: ...
    def set_level(self, level: float) -> None: ...
    def heard(self, text: str) -> None: ...
    def replied(self, text: str, actions: list[dict[str, Any]]) -> None: ...
    def notice(self, text: str) -> None: ...
    def show(self) -> None: ...
    def hide(self) -> None: ...


class VoiceLoop(threading.Thread):
    BARGE_IN_EXTRA = 0.2  # stricter wake threshold while JARVIS itself is talking

    def __init__(self, *, client: BackendClient, speaker, ui: UI, mic=None, detector=None,
                 clap=None, phrase=None, address: str = "sir") -> None:
        super().__init__(name="jarvis-voice", daemon=True)
        self.client = client
        self.speaker = speaker
        self.ui = ui
        self.mic = mic            # None -> typed commands only
        self.detector = detector  # None -> push-to-talk only
        self.clap = clap          # double clap / double knock (optional)
        self.phrase = phrase      # "wake up buddy" (optional, set later when loaded)
        self.address = address
        self.sleeping = threading.Event()  # core hidden; still listening for wake-ups
        self.noise = NoiseFloor()
        self.muted = threading.Event()
        self.push_to_talk = threading.Event()
        self._running = threading.Event()
        self._running.set()
        self._typed: queue.Queue[str] = queue.Queue()
        self._say: queue.Queue[str] = queue.Queue()
        self._speech_thread: threading.Thread | None = None
        self._silent_for = 0.0
        self._dead_mic_reported = False

    # ------------------------------------------------------------ controls

    def submit_text(self, text: str) -> None:
        if text.strip():
            self._typed.put(text.strip())

    def say(self, text: str) -> None:
        """Queue an announcement (e.g. a reminder) to be spoken when idle."""
        self._say.put(text)

    def talk_now(self) -> None:
        self.push_to_talk.set()

    def interrupt(self) -> None:
        self.speaker.stop()

    def shutdown(self) -> None:
        self._running.clear()
        self.speaker.stop()

    @property
    def speaking(self) -> bool:
        return bool(self._speech_thread and self._speech_thread.is_alive())

    # ---------------------------------------------------------------- loop

    def run(self) -> None:
        self._idle()
        while self._running.is_set():
            try:
                self._tick()
            except Exception:  # noqa: BLE001 - the loop must never die
                log.exception("Voice loop error")
                self.ui.set_state("error", "Something went wrong; still listening.")
                time.sleep(1)
                self._idle()

    def _idle(self) -> None:
        if self.muted.is_set():
            self.ui.set_state("muted", "Microphone muted")
        elif self.mic is None:
            self.ui.set_state("idle", "No microphone: type a command")
        else:
            self.ui.set_state("idle", 'Say "Hey Jarvis"')

    def _tick(self) -> None:
        # 1) Typed commands and announcements take priority.
        try:
            text = self._typed.get_nowait()
        except queue.Empty:
            text = None
        if text:
            self.speaker.stop()
            self._wait_speech_end()
            self.ui.heard(text)
            self._handle(lambda: self.client.command(text))
            return
        if not self.speaking:
            try:
                announcement = self._say.get_nowait()
                self.ui.notice(announcement)
                self._speak(announcement, then_idle=True)
                return
            except queue.Empty:
                pass

        # 2) No mic: just wait for typed input.
        if self.mic is None:
            if self.push_to_talk.is_set():
                self.push_to_talk.clear()
                self.ui.notice("No microphone available.")
            time.sleep(0.1)
            return

        frame = self.mic.read(timeout=0.2)
        if frame is None:
            return
        level = rms(frame)
        if self._check_dead_mic(frame):
            self.push_to_talk.clear()
            return
        if self.muted.is_set():
            self.push_to_talk.clear()
            return

        # 3) Push-to-talk (hotkey / tray / clicking the orb).
        if self.push_to_talk.is_set():
            self.push_to_talk.clear()
            self._listen(follow_up=False)
            return

        # 4) Wake word (also works while JARVIS is talking: "Hey Jarvis, stop").
        if self.detector is not None:
            threshold = self.detector.threshold + (self.BARGE_IN_EXTRA if self.speaking else 0)
            if self.detector.detected(frame, threshold):
                log.info("Wake word detected")
                self.speaker.stop()
                self._wait_speech_end()
                self._wake("wake_word")
                return
        if not self.speaking:
            # 5) Double clap / knock, and "wake up buddy" (offline).
            if self.clap is not None and self.clap.process(frame):
                log.info("Double clap detected")
                self._wake("clap")
                return
            phrase = self.phrase
            if phrase is not None and phrase.process(frame):
                self._wake("phrase")
                return
            self.noise.update(level)

    ACKNOWLEDGEMENTS = (("Yes", "?"), ("At your service", "."), ("I'm here", "."), ("Online and ready", "."))

    def _acknowledgement(self) -> str:
        words, end = random.choice(self.ACKNOWLEDGEMENTS)
        return f"{words}, {self.address}{end}" if self.address else f"{words}{end}"

    def _wake(self, trigger: str) -> None:
        """Bring JARVIS up and listen. Claps and wake phrases get a spoken reply."""
        was_asleep = self.sleeping.is_set()
        self.sleeping.clear()
        self.ui.show()
        for det in (self.clap, self.phrase):
            if det is not None:
                det.reset()
        if trigger == "wake_word" and not was_asleep:
            self._listen(follow_up=False)  # quick chime, then listen
            return
        self._speak(self._acknowledgement(), then_idle=False)
        self._wait_speech_end()
        if self.mic is not None and self._running.is_set():
            self.mic.flush()
            self._listen(follow_up=True)

    def go_to_sleep(self) -> None:
        """Hide the core; keep listening offline for a clap / wake phrase / wake word."""
        self.sleeping.set()
        self._wait_speech_end()  # let the goodbye finish first
        self.ui.hide()

    # A muted Windows mic (or a dead device) delivers exact digital silence.
    # Real rooms are never that quiet, so warn instead of failing silently.
    DEAD_MIC_SECONDS = 4.0
    DEAD_MIC_MESSAGE = ("I can't hear anything. Your microphone seems to be muted. "
                        "Please unmute it with the microphone key or in Windows sound settings.")

    def _check_dead_mic(self, frame) -> bool:
        """True while the mic is delivering pure silence (and tell the user once)."""
        silent = int(np.abs(frame).max()) <= 2
        if not silent:
            if self._dead_mic_reported:
                self._dead_mic_reported = False
                log.info("Microphone sound is back")
                self._idle()
            self._silent_for = 0.0
            return False
        self._silent_for += frame.size / 16000
        if self._silent_for >= self.DEAD_MIC_SECONDS and not self._dead_mic_reported:
            self._dead_mic_reported = True
            log.warning("Microphone delivers pure silence (muted?)")
            self.ui.set_state("error", "Microphone is muted or silent")
            self.ui.notice(self.DEAD_MIC_MESSAGE)
            self.say(self.DEAD_MIC_MESSAGE)
        return self._dead_mic_reported

    def _listen(self, *, follow_up: bool) -> None:
        if self.detector is not None:
            self.detector.reset()
        self.ui.set_state("listening", "Listening…")
        if not follow_up:
            self.speaker.chime()
        self.mic.flush()  # drop audio from before the chime (and the chime itself)
        samples = record_command(
            lambda: self.mic.read(timeout=0.5),
            self.noise,
            start_timeout=6.0 if follow_up else 5.0,
            on_level=self.ui.set_level,
            should_stop=lambda: not self._running.is_set(),
        )
        self.ui.set_level(0.0)
        if samples is None:
            log.info("No request heard after wake word")
            if follow_up:
                self._idle()
            else:  # no text on screen: a falling two-note cue means "didn't catch that"
                self.speaker.cancel_cue()
                self._idle()
            return
        audio, mime, filename = encode_for_upload(samples)
        self._handle(lambda: self.client.voice(audio, mime, filename), voice=True)

    def _handle(self, call, voice: bool = False) -> None:
        self.ui.set_state("thinking", "Thinking…")
        try:
            result = call()
        except BackendError as exc:
            self.ui.replied(str(exc), [])
            self._speak(str(exc), then_idle=True)
            return
        if voice:
            transcript = result.get("transcript", "")
            if not transcript:
                self.ui.set_state("idle", "I didn't catch that.")
                time.sleep(1.2)
                self._idle()
                return
            self.ui.heard(transcript)
        reply = result.get("reply", "")
        log.info("Command handled: actions=%s", [x.get("summary") for x in result.get("actions", [])])
        self.ui.replied(reply, result.get("actions", []))
        asked_question = reply.rstrip().endswith("?") and not result.get("error")
        self._speak(reply, then_idle=not asked_question)
        if asked_question and self.mic is not None:
            # JARVIS asked something (e.g. "Shall I shut down?"): listen for the
            # answer without needing the wake word again.
            self._wait_speech_end()
            if self._running.is_set() and not self.muted.is_set():
                self.mic.flush()
                self._listen(follow_up=True)

    def _speak(self, text: str, *, then_idle: bool) -> None:
        if not text:
            if then_idle:
                self._idle()
            return

        def run() -> None:
            self.ui.set_state("speaking", "")
            try:
                self.speaker.speak(text)
            except Exception:  # noqa: BLE001
                log.exception("Speech failed")
            finally:
                if self.mic is not None:
                    self.mic.flush()
                if self.detector is not None:
                    self.detector.reset()
                if then_idle and self._running.is_set():
                    self._idle()

        self._speech_thread = threading.Thread(target=run, name="jarvis-speech", daemon=True)
        self._speech_thread.start()

    def _wait_speech_end(self, timeout: float = 60) -> None:
        if self._speech_thread:
            self._speech_thread.join(timeout)


class EventsPoller(threading.Thread):
    """Long-polls the backend for reminders and hands them to the voice loop."""

    def __init__(self, client: BackendClient, loop: VoiceLoop) -> None:
        super().__init__(name="jarvis-events", daemon=True)
        self.client = client
        self.loop = loop

    def run(self) -> None:
        cursor = -1
        while self.loop._running.is_set():
            try:
                data = self.client.events(cursor, timeout=25)
                for event in data.get("events", []):
                    if event.get("kind") == "hud" and event.get("text") == "sleep":
                        threading.Thread(target=self.loop.go_to_sleep, daemon=True).start()
                    else:
                        self.loop.say(event["text"])
                cursor = data.get("cursor", cursor)
            except Exception:  # noqa: BLE001 - backend restarting etc.
                time.sleep(5)
                cursor = -1 if cursor < 0 else cursor


def silence(seconds: float) -> np.ndarray:
    """Helper for tests."""
    return np.zeros(int(16000 * seconds), dtype=np.int16)
