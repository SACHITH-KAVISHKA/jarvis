"""Clap / knock detector tests with synthetic audio (offline, no microphone)."""
import numpy as np

from jarvis_desktop.triggers import ClapDetector

SR = 16000
rng = np.random.default_rng(7)


def room(seconds: float, level: float = 60) -> np.ndarray:
    return rng.standard_normal(int(SR * seconds)) * level


def clap(amplitude: float = 14000, decay_ms: float = 12) -> np.ndarray:
    """Sharp broadband burst: ~2 ms attack, fast exponential decay."""
    n = int(SR * 0.12)
    t = np.arange(n) / SR
    env = np.minimum(t / 0.002, 1.0) * np.exp(-t / (decay_ms / 1000))
    return rng.standard_normal(n) * env * amplitude


def knock(amplitude: float = 12000) -> np.ndarray:
    """Duller, lower thump (tapping the laptop): low-passed burst, a bit longer."""
    burst = clap(amplitude, decay_ms=18)
    kernel = np.ones(3) / 3  # gentle low-pass: knocks have less treble than claps
    return np.convolve(burst, kernel, mode="same")


def syllable(f0: float = 160, seconds: float = 0.25, amplitude: float = 9000) -> np.ndarray:
    """Speech-like vowel: harmonics with a smooth ~30 ms attack and long body."""
    t = np.arange(int(SR * seconds)) / SR
    env = np.minimum(t / 0.03, 1.0) * np.minimum((seconds - t) / 0.04, 1.0)
    wave = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 8))
    return wave * env * amplitude / 2


def plosive_syllable() -> np.ndarray:
    """'pa': a short burst immediately followed by a sustained vowel."""
    return np.concatenate([clap(9000, decay_ms=5)[: int(SR * 0.015)], syllable()])


def run(signal: np.ndarray, detector: ClapDetector | None = None) -> int:
    det = detector or ClapDetector()
    pcm = np.clip(signal, -32768, 32767).astype(np.int16)
    hits = 0
    for i in range(0, len(pcm) - 1279, 1280):
        hits += det.process(pcm[i:i + 1280])
    return hits


def seq(*parts) -> np.ndarray:
    return np.concatenate(parts)


def test_double_clap_triggers_once():
    assert run(seq(room(1.0), clap(), room(0.35), clap(), room(1.5))) == 1


def test_double_knock_on_laptop_triggers():
    assert run(seq(room(1.0), knock(), room(0.3), knock(), room(1.5))) == 1


def test_single_clap_does_not_trigger():
    assert run(seq(room(1.0), clap(), room(2.0))) == 0


def test_claps_too_far_apart_do_not_trigger():
    assert run(seq(room(1.0), clap(), room(1.5), clap(), room(1.5))) == 0


def test_applause_does_not_trigger():
    claps = [part for _ in range(6) for part in (clap(), room(0.18))]
    assert run(seq(room(1.0), *claps, room(1.5))) == 0


def test_speech_does_not_trigger():
    words = [part for f0 in (150, 180, 140, 200, 165, 155) for part in (syllable(f0), room(0.08))]
    talk = [part for _ in range(3) for part in (plosive_syllable(), room(0.1), plosive_syllable(), room(0.25))]
    assert run(seq(room(1.0), *words, room(0.5), *talk, room(1.0))) == 0


def test_continuous_loud_noise_does_not_trigger():
    assert run(seq(room(1.0), room(3.0, level=4000), room(1.0))) == 0


def test_cooldown_prevents_double_firing():
    double = seq(clap(), room(0.35), clap(), room(0.6))
    assert run(seq(room(1.0), double, double, room(3.0), double, room(1.0))) == 2


def test_quiet_claps_in_quiet_room_still_work():
    assert run(seq(room(1.0, level=25), clap(5000), room(0.4, level=25), clap(5000), room(1.5, level=25))) == 1
