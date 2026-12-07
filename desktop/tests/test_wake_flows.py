"""Clap / wake-phrase / sleep flows in the voice loop (fakes, no hardware)."""
import numpy as np

from jarvis_desktop.assistant import VoiceLoop
from jarvis_desktop.audio import FRAME
from tests.test_desktop import (
    QUIET, WAKE, FakeClient, FakeDetector, FakeMic, FakeSpeaker, RecordingUI, run_loop, speech_frames,
)

CLAP = np.full(FRAME, 9, dtype=np.int16)    # marker frames the fake detectors react to
PHRASE = np.full(FRAME, 11, dtype=np.int16)
GREETINGS = {"Yes, sir?", "At your service, sir.", "I'm here, sir.", "Online and ready, sir."}


class FakeTrigger:
    """Stands in for ClapDetector / PhraseDetector: fires on a marker frame."""

    def __init__(self, marker: int):
        self.marker = marker
        self.resets = 0

    def process(self, frame):
        return bool(frame.size and frame[0] == self.marker and frame[-1] == self.marker)

    def reset(self):
        self.resets += 1


def test_double_clap_wakes_with_spoken_reply_then_listens():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([{"transcript": "open spotify", "reply": "Opened Spotify, sir.", "actions": []}])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=FakeDetector(),
                     clap=FakeTrigger(9), address="sir")
    mic.feed([QUIET] * 3 + [CLAP] + speech_frames())
    run_loop(loop, until=lambda: len(speaker.spoken) >= 2)
    assert speaker.spoken[0] in GREETINGS
    assert speaker.chimes == 0  # a spoken reply instead of the chime
    assert client.voice_calls == 1 and speaker.spoken[-1] == "Opened Spotify, sir."
    assert ("show",) in ui.events


def test_wake_phrase_wakes_too():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([{"transcript": "hello", "reply": "Hello.", "actions": []}])
    phrase = FakeTrigger(11)
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=FakeDetector())
    loop.phrase = phrase  # the real app loads it later, in the background
    mic.feed([QUIET] * 2 + [PHRASE] + speech_frames())
    run_loop(loop, until=lambda: client.voice_calls == 1 and len(speaker.spoken) >= 2)
    assert client.voice_calls == 1 and phrase.resets >= 1
    assert speaker.spoken[0] in {g.replace("sir", "sir") for g in GREETINGS}


def test_sleep_hides_core_and_wake_word_brings_it_back_with_greeting():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([{"transcript": "hi", "reply": "Hi.", "actions": []}])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=FakeDetector(), address="sir")
    loop.go_to_sleep()
    assert loop.sleeping.is_set() and ("hide",) in ui.events
    mic.feed([WAKE] + speech_frames())  # "Hey Jarvis" while asleep
    run_loop(loop, until=lambda: client.voice_calls == 1 and len(speaker.spoken) >= 2)
    assert not loop.sleeping.is_set() and ("show",) in ui.events
    assert speaker.chimes == 0 and speaker.spoken[0] in GREETINGS


def test_claps_ignored_while_jarvis_speaks():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    loop = VoiceLoop(client=FakeClient([]), speaker=speaker, ui=ui, mic=mic, detector=None,
                     clap=FakeTrigger(9))

    class Busy:  # pretend JARVIS is mid-sentence
        def is_alive(self):
            return True

        def join(self, timeout=None):
            pass

    loop._speech_thread = Busy()
    mic.feed([CLAP] * 3)
    run_loop(loop, until=lambda: False, timeout=0.6)
    assert speaker.spoken == []


def test_no_address_greeting_reads_naturally():
    mic, speaker, ui = FakeMic(), FakeSpeaker(), RecordingUI()
    client = FakeClient([{"transcript": "x", "reply": "Done.", "actions": []}])
    loop = VoiceLoop(client=client, speaker=speaker, ui=ui, mic=mic, detector=None,
                     clap=FakeTrigger(9), address="")
    mic.feed([CLAP] + speech_frames())
    run_loop(loop, until=lambda: len(speaker.spoken) >= 2)
    assert speaker.spoken[0] in {"Yes?", "At your service.", "I'm here.", "Online and ready."}
