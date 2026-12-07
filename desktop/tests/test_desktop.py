"""Desktop app logic tests (no microphone, speakers, network or Qt needed)."""
from __future__ import annotations

import io
import queue
import threading
import time
import wave

import numpy as np

from jarvis_desktop.assistant import VoiceLoop
from jarvis_desktop.audio import FRAME, NoiseFloor, record_command, to_wav
from jarvis_desktop.config import read_env_file
from jarvis_desktop.speech import split_sentences, to_speakable

QUIET = np.zeros(FRAME, dtype=np.int16)
rng = np.random.default_rng(0)


def loud() -> np.ndarray:
    return (rng.standard_normal(FRAME) * 4000).astype(np.int16)


def reader(frames):
    it = iter(frames)
    return lambda: next(it, QUIET)


# ------------------------------------------------------------------- audio


def test_record_command_captures_speech_until_pause():
    frames = [QUIET] * 5 + [loud() for _ in range(15)] + [QUIET] * 20
    samples = record_command(reader(frames), NoiseFloor(100), end_silence=0.9)
    assert samples is not None
    # 15 speech frames + pre-roll + trailing silence (~0.9 s = 12 frames)
    assert 15 * FRAME <= samples.size <= (15 + 5 + 13) * FRAME


def test_record_command_returns_none_when_nobody_speaks():
    assert record_command(reader([QUIET] * 200), NoiseFloor(100), start_timeout=1.0) is None


def test_record_command_ignores_single_click():
    frames = [QUIET] * 3 + [loud()] + [QUIET] * 100  # one 80 ms burst is not speech
    assert record_command(reader(frames), NoiseFloor(100), start_timeout=2.0) is None


def test_record_command_has_max_length():
    frames = [loud() for _ in range(1000)]
    samples = record_command(reader(frames), NoiseFloor(100), max_seconds=3.0)
    assert samples.size <= int(3.2 * 16000)


def test_noise_floor_adapts_but_ignores_loud_speech():
    nf = NoiseFloor(100)
    for _ in range(200):
        nf.update(400)
    assert 350 < nf.value < 420
    nf.update(20000)  # a shout shouldn't raise the floor
    assert nf.value < 420


def test_to_wav_is_valid_16k_mono():
    data = to_wav(np.zeros(16000, dtype=np.int16))
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (16000, 1, 2, 16000)


# ------------------------------------------------------------------ speech


def test_to_speakable():
    assert to_speakable("**Done.** Set `AI_API_KEY` in [docs](https://x.y)") == "Done. Set AI API KEY in docs"
    assert "code shown on screen" in to_speakable("Here:\n```py\nprint(1)\n```")


def test_split_sentences_merges_tiny_fragments():
    assert split_sentences("Yes. Opening Spotify now. It should appear in a moment.") == [
        "Yes. Opening Spotify now.", "It should appear in a moment."]


def test_read_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# c\nA=1\nB = two words  # comment\nC='q'\nBAD\n", encoding="utf-8")
    assert read_env_file(env) == {"A": "1", "B": "two words", "C": "q"}


# --------------------------------------------------------------- voice loop


class FakeMic:
    def __init__(self):
        self.q: queue.Queue = queue.Queue()

    def feed(self, frames):
        for f in frames:
            self.q.put(f)

    def read(self, timeout=0.5):
        try:
            return self.q.get(timeout=min(timeout, 0.05))
        except queue.Empty:
            return QUIET

    def flush(self):
        pass  # keep scripted frames


WAKE = np.full(FRAME, 7, dtype=np.int16)  # marker frame the fake detector reacts to


class FakeDetector:
    threshold = 0.5

    def detected(self, frame, threshold=None):
        return bool(frame.size and frame[0] == 7 and frame[-1] == 7)

    def reset(self):
        pass


class FakeSpeaker:
    level = 0.0

    def __init__(self):
        self.spoken, self.chimes = [], 0

    def speak(self, text):
        self.spoken.append(text)

    def chime(self):
        self.chimes += 1

    def cancel_cue(self):
        self.cancel_cues = getattr(self, "cancel_cues", 0) + 1

    def stop(self):
        pass


class FakeClient:
    def __init__(self, voice_results):
        self.voice_results = list(voice_results)
        self.voice_calls, self.commands = 0, []

    def voice(self, audio, mime="audio/wav", filename="command.wav"):
        assert mime in ("audio/ogg", "audio/wav") and audio
        self.voice_calls += 1
        return self.voice_results.pop(0)

    def command(self, text):
        self.commands.append(text)
        return {"reply": f"Done: {text}", "actions": []}


class RecordingUI:
    def __init__(self):
        self.events = []

    def set_state(self, state, detail=""):
        self.events.append(("state", state))

    def set_level(self, level):
        pass

    def heard(self, text):
        self.events.append(("heard", text))

    def replied(self, text, actions):
        self.events.append(("reply", text, [a["summary"] for a in actions]))

    def notice(self, text):
        self.events.append(("notice", text))

    def show(self):
        self.events.append(("show",))

    def hide(self):
        self.events.append(("hide",))


def run_loop(loop, until, timeout=8.0):
    loop.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not until():
        time.sleep(0.05)
    loop.shutdown()
    loop.join(2)


def speech_frames(n=10):
    return [loud() for _ in range(n)] + [QUIET] * 15


def test_wake_word_then_command_is_sent_and_spoken():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([{"transcript": "open spotify", "reply": "Spotify is open.",
                          "actions": [{"summary": "Opened Spotify", "status": "done"}]}])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=FakeDetector())
    mic.feed([QUIET] * 3 + [WAKE] + speech_frames())
    run_loop(loop, until=lambda: speaker.spoken)
    assert speaker.chimes == 1
    assert ("heard", "open spotify") in ui.events
    assert ("reply", "Spotify is open.", ["Opened Spotify"]) in ui.events
    assert speaker.spoken == ["Spotify is open."]


def test_no_wake_word_means_nothing_is_sent():
    mic, ui = FakeMic(), RecordingUI()
    client = FakeClient([])
    loop = VoiceLoop(client=client, speaker=FakeSpeaker(), ui=ui, mic=mic, detector=FakeDetector())
    mic.feed(speech_frames(20))  # people talking, no "Hey Jarvis"
    run_loop(loop, until=lambda: False, timeout=1.5)
    assert client.voice_calls == 0


def test_question_reply_listens_for_answer_without_wake_word():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([
        {"transcript": "shut down the computer", "reply": "Are you sure you want me to shut down?", "actions": []},
        {"transcript": "yes", "reply": "Shutting down in 60 seconds.", "actions": []},
    ])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=FakeDetector())
    mic.feed([WAKE] + speech_frames() + speech_frames())  # second utterance has no wake word
    run_loop(loop, until=lambda: len(speaker.spoken) >= 2)
    assert client.voice_calls == 2
    assert speaker.spoken[-1] == "Shutting down in 60 seconds."
    assert speaker.chimes == 1  # follow-up doesn't chime


def test_unclear_audio_is_not_answered():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([{"transcript": "", "reply": "", "actions": []}])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=FakeDetector())
    mic.feed([WAKE] + speech_frames())
    run_loop(loop, until=lambda: client.voice_calls == 1 and ("state", "idle") in ui.events[-2:])
    assert speaker.spoken == []


def test_typed_command_and_announcement():
    speaker, ui = FakeSpeaker(), RecordingUI()
    client = FakeClient([])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=None, detector=None)
    loop.submit_text("what's the weather")
    loop.say("Reminder: call mum")
    run_loop(loop, until=lambda: len(speaker.spoken) >= 2)
    assert client.commands == ["what's the weather"]
    assert set(speaker.spoken) == {"Done: what's the weather", "Reminder: call mum"}
    assert ("notice", "Reminder: call mum") in ui.events


def test_muted_ignores_wake_word():
    mic, ui = FakeMic(), RecordingUI()
    client = FakeClient([])
    loop = VoiceLoop(client=client, speaker=FakeSpeaker(), ui=ui, mic=mic, detector=FakeDetector())
    loop.muted.set()
    mic.feed([WAKE] + speech_frames())
    run_loop(loop, until=lambda: False, timeout=1.0)
    assert client.voice_calls == 0


def test_recordings_are_compressed_for_upload():
    from jarvis_desktop.audio import encode_for_upload

    speechy = (np.sin(np.linspace(0, 2000, 16000 * 3)) * 3000).astype(np.int16)
    data, mime, name = encode_for_upload(speechy)
    assert mime == "audio/ogg" and name.endswith(".ogg") and data[:4] == b"OggS"
    assert len(data) < len(to_wav(speechy)) / 4


def test_dead_mic_is_reported_and_recovers():
    mic, ui = FakeMic(), RecordingUI()
    loop = VoiceLoop(client=FakeClient([]), speaker=FakeSpeaker(), ui=ui, mic=mic, detector=FakeDetector())
    digital_zero = np.zeros(FRAME, dtype=np.int16)
    mic.feed([digital_zero] * 70)  # ~5.6 s of exact silence = muted mic
    real_room = (rng.standard_normal(FRAME) * 40).astype(np.int16)
    loop.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(e[0] == "notice" for e in ui.events):
        time.sleep(0.05)
    assert any(e[0] == "notice" and "muted" in e[1] for e in ui.events)
    assert any("muted" in text for text in list(loop._say.queue) + loop.speaker.spoken)  # spoken too
    assert ("state", "error") in ui.events
    mic.feed([real_room] * 5)  # user unmutes
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and ui.events[-1] != ("state", "idle"):
        time.sleep(0.05)
    loop.shutdown(); loop.join(2)
    assert ui.events[-1] == ("state", "idle")
