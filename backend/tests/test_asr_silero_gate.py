"""Regression tests for the Silero speech/non-speech gate.

Energy-only VAD mistakes breath/wind for speech because the audio is loud.
These tests cover the second layer that keeps such non-speech audio away from
Whisper, using a real Vietnamese speech clip as the positive sample.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("silero_vad")

from app.core.config import settings
from app.models.asr_adapter import ASRAdapter, has_speech
from app.models.vad_adapter import VADAdapter

_SAMPLE_RATE = 16000
_FIXTURE = Path(__file__).parent / "fixtures" / "speech_vi.flac"
_BREATH_FIXTURE = Path(__file__).parent / "fixtures" / "breath_vi.flac"


@pytest.fixture(scope="module")
def vad() -> VADAdapter:
    return VADAdapter()


@pytest.fixture(scope="module")
def speech() -> np.ndarray:
    import soundfile as sf

    audio, sr = sf.read(_FIXTURE, dtype="float32")
    assert sr == _SAMPLE_RATE
    return audio


@pytest.fixture(scope="module")
def breath() -> np.ndarray:
    import soundfile as sf

    audio, sr = sf.read(_BREATH_FIXTURE, dtype="float32")
    assert sr == _SAMPLE_RATE
    return audio


def _pink_noise(seed: int = 7, duration_s: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    samples = int(_SAMPLE_RATE * duration_s)
    walk = np.cumsum(rng.normal(0.0, 0.1, samples))
    walk -= walk.mean()
    return (walk / np.max(np.abs(walk)) * 0.1).astype(np.float32)


def _breath_bursts(seed: int = 8, duration_s: float = 1.0) -> np.ndarray:
    """Short broadband bursts: loud like breath, with no voiced speech."""
    rng = np.random.default_rng(seed)
    samples = int(_SAMPLE_RATE * duration_s)
    out = np.zeros(samples, dtype=np.float32)
    burst = int(_SAMPLE_RATE * 0.08)
    step = int(_SAMPLE_RATE * 0.15)
    for start in range(0, samples, step):
        end = min(start + burst, samples)
        out[start:end] = rng.normal(0.0, 0.1, end - start)
    return out


def test_fixture_is_actual_speech(speech: np.ndarray, vad: VADAdapter) -> None:
    assert has_speech(speech, engine="silero", detector=vad)


@pytest.mark.parametrize("noise_factory", [_pink_noise, _breath_bursts])
def test_loud_non_speech_passes_energy_but_silero_rejects(
    noise_factory, vad: VADAdapter
) -> None:
    noise = noise_factory()
    # The bug: these noises are loud enough for the energy gate to accept them.
    assert has_speech(noise, engine="energy")
    # The fix: Silero still classifies them as non-speech.
    assert not has_speech(noise, engine="silero", detector=vad)


def test_real_breath_fixture_passes_energy_but_silero_rejects(
    breath: np.ndarray, vad: VADAdapter
) -> None:
    # Recorded blowing into the microphone: loud enough for the old energy gate.
    assert has_speech(breath, engine="energy")
    assert not has_speech(breath, engine="silero", detector=vad)


def test_real_breath_is_rejected_before_model(
    breath: np.ndarray, vad: VADAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = ASRAdapter(device="cpu")
    adapter.set_vad(vad)
    loaded: list[str] = []
    pipeline_calls: list[np.ndarray] = []

    def _fake_load() -> None:
        loaded.append("load")

    def _fake_pipe(audio, **kwargs):
        pipeline_calls.append(audio)
        return {"text": "Xe buýt kẹt kẹt kẹt kẹt"}

    monkeypatch.setattr(adapter, "load", _fake_load)
    monkeypatch.setattr(adapter, "_pipe", _fake_pipe)

    result = adapter.transcribe_array(breath, len(breath) / _SAMPLE_RATE)

    assert result["text"] == ""
    assert loaded == [], "Whisper must not be loaded for recorded breath"
    assert pipeline_calls == [], "Whisper must not run for recorded breath"


def test_transcribe_array_never_loads_model_for_breath(
    vad: VADAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = ASRAdapter(device="cpu")
    adapter.set_vad(vad)
    loaded: list[str] = []
    pipeline_calls: list[np.ndarray] = []

    def _fail_load() -> None:
        loaded.append("load")

    def _fake_pipe(audio, **kwargs):
        pipeline_calls.append(audio)
        return {"text": "hãy đăng ký kênh"}

    monkeypatch.setattr(adapter, "load", _fail_load)
    monkeypatch.setattr(adapter, "_pipe", _fake_pipe)

    result = adapter.transcribe_array(_breath_bursts(), 1.0)

    assert result["text"] == ""
    assert loaded == [], "Whisper must not be loaded for non-speech audio"
    assert pipeline_calls == [], "Whisper must not run for non-speech audio"


def test_energy_fallback_when_silero_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BrokenVAD:
        def is_speech(self, audio: np.ndarray) -> bool:
            raise RuntimeError("vad unavailable")

    monkeypatch.setattr(settings, "ASR_VAD_ALLOW_FALLBACK", True)
    assert has_speech(_pink_noise(), engine="silero", detector=_BrokenVAD())

    monkeypatch.setattr(settings, "ASR_VAD_ALLOW_FALLBACK", False)
    with pytest.raises(RuntimeError):
        has_speech(_pink_noise(), engine="silero", detector=_BrokenVAD())
