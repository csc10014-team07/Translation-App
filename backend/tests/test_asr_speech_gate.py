"""Unit tests for the ASR energy gate that blocks Whisper hallucinations.

These exercise the cheap energy engine in isolation. The Silero
speech/non-speech layer is covered in ``test_asr_silero_gate.py``.
"""
from __future__ import annotations

import numpy as np
from app.models.asr_adapter import ASRAdapter, has_speech

_SAMPLE_RATE = 16000


def _tone(duration_s: float, amplitude: float) -> np.ndarray:
    t = np.arange(int(_SAMPLE_RATE * duration_s)) / _SAMPLE_RATE
    return (amplitude * np.sin(2 * np.pi * 440 * t)).astype(np.float32)


def _speechlike(duration_s: float, amplitude: float) -> np.ndarray:
    """Bursts of tone separated by silence, mimicking syllable modulation."""
    total = int(_SAMPLE_RATE * duration_s)
    signal = np.zeros(total, dtype=np.float32)
    burst = int(_SAMPLE_RATE * 0.2)
    gap = int(_SAMPLE_RATE * 0.1)
    t = np.arange(burst) / _SAMPLE_RATE
    wave = (amplitude * np.sin(2 * np.pi * 180 * t)).astype(np.float32)
    for start in range(0, total, burst + gap):
        end = min(start + burst, total)
        signal[start:end] = wave[: end - start]
    return signal


def test_digital_silence_is_rejected() -> None:
    assert not has_speech(np.zeros(_SAMPLE_RATE, dtype=np.float32), engine="energy")


def test_quiet_uniform_noise_is_rejected() -> None:
    rng = np.random.default_rng(0)
    noise = rng.normal(0.0, 1e-4, _SAMPLE_RATE).astype(np.float32)
    assert not has_speech(noise, engine="energy")


def test_steady_loud_noise_is_rejected() -> None:
    rng = np.random.default_rng(1)
    noise = rng.normal(0.0, 0.1, _SAMPLE_RATE).astype(np.float32)
    assert not has_speech(noise, engine="energy")


def test_speechlike_bursts_are_accepted() -> None:
    assert has_speech(_speechlike(1.0, 0.1), engine="energy")


def test_short_tone_is_accepted() -> None:
    assert has_speech(_tone(0.3, 0.1), engine="energy")


def test_transcribe_array_skips_pipeline_for_silence(monkeypatch) -> None:
    adapter = ASRAdapter(device="cpu")
    loaded: list[str] = []
    monkeypatch.setattr(adapter, "load", lambda: loaded.append("load"))

    result = adapter.transcribe_array(
        np.zeros(_SAMPLE_RATE, dtype=np.float32),
        1.0,
    )

    assert result["text"] == ""
    assert loaded == [], "The model must not be loaded for silent audio"
