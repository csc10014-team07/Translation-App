"""Voice activity detection adapter wrapping Silero VAD.

Silero is a small speech/non-speech classifier. The energy gate in
``asr_adapter.has_speech`` cannot tell a real voice from breath or wind that
carries enough energy, so this adapter provides the second opinion that keeps
non-speech audio away from Whisper.

The model ships inside the ``silero-vad`` package, so loading it does not
require a runtime download. Inference runs on CPU (a few MB, well under
real-time) and the model is stateful, hence the lock.
"""
from __future__ import annotations

import logging
import threading

import numpy as np

from app.core.config import settings

logger = logging.getLogger(__name__)

_SILERO_SAMPLE_RATE = 16000
# Silero processes fixed 512-sample windows at 16 kHz.
_SILERO_WINDOW_SAMPLES = 512


class VADAdapter:
    """Thread-safe wrapper around Silero VAD."""

    def __init__(
        self,
        *,
        device: str = "cpu",
        threshold: float | None = None,
        min_speech_ms: float | None = None,
        use_onnx: bool | None = None,
    ) -> None:
        self.device = device
        self.threshold = (
            settings.ASR_SILERO_THRESHOLD if threshold is None else threshold
        )
        self.min_speech_ms = (
            settings.ASR_SILERO_MIN_SPEECH_MS
            if min_speech_ms is None
            else min_speech_ms
        )
        self.use_onnx = (
            settings.ASR_SILERO_USE_ONNX if use_onnx is None else use_onnx
        )
        self.backend = "none"
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """Load the bundled Silero model, falling back to the other backend."""
        if self._model is not None:
            return

        from silero_vad import load_silero_vad

        backends = [self.use_onnx] if self.use_onnx else [False, True]
        errors: list[str] = []
        for use_onnx in backends:
            try:
                self._model = load_silero_vad(onnx=use_onnx)
                self.backend = "onnx" if use_onnx else "jit"
                logger.info(
                    "Silero VAD ready (backend=%s, device=%s).",
                    self.backend,
                    self.device,
                )
                return
            except Exception as exc:  # noqa: BLE001 - try the next backend
                errors.append(f"{'onnx' if use_onnx else 'jit'}: {exc}")

        raise RuntimeError(
            "Unable to load Silero VAD from any backend ("
            + "; ".join(errors)
            + ")"
        )

    def speech_duration_ms(self, audio_data: np.ndarray) -> float:
        """Return how many milliseconds Silero classifies as speech."""
        self.load()

        audio = np.asarray(audio_data, dtype=np.float32).flatten()
        if audio.size == 0:
            return 0.0
        if audio.size < _SILERO_WINDOW_SAMPLES:
            audio = np.pad(audio, (0, _SILERO_WINDOW_SAMPLES - audio.size))

        import torch
        from silero_vad import get_speech_timestamps

        tensor = torch.from_numpy(np.ascontiguousarray(audio))
        with self._lock:
            timestamps = get_speech_timestamps(
                tensor,
                self._model,
                threshold=self.threshold,
                sampling_rate=_SILERO_SAMPLE_RATE,
                min_speech_duration_ms=0,
                speech_pad_ms=0,
                return_seconds=True,
            )

        total_s = sum(
            float(segment["end"]) - float(segment["start"])
            for segment in timestamps
        )
        return total_s * 1000.0

    def is_speech(self, audio_data: np.ndarray) -> bool:
        """Return True when the clip contains enough classified speech."""
        return self.speech_duration_ms(audio_data) >= float(self.min_speech_ms)

    def unload(self) -> None:
        """Release the model reference."""
        self._model = None
        self.backend = "none"
        logger.info("Silero VAD unloaded.")


_vad_instance: VADAdapter | None = None


def get_vad_adapter() -> VADAdapter:
    """Return the process-wide Silero VAD adapter."""
    global _vad_instance
    if _vad_instance is None:
        _vad_instance = VADAdapter()
    return _vad_instance
