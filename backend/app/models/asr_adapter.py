"""ASR Adapter wrapping Qualcomm PhoASR-whisper-small."""
from __future__ import annotations

import logging
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import torch
from transformers import pipeline

from app.core.config import settings
from app.models.vad_adapter import VADAdapter, get_vad_adapter

logger = logging.getLogger(__name__)

# Whisper is known to "invent" these phrases for non-speech audio. Matching is
# case-insensitive and ignores surrounding punctuation.
_HALLUCINATION_PATTERNS: tuple[str, ...] = (
    "subscribe",
    "đăng ký kênh",
    "đăng kí kênh",
    "đừng quên đăng ký",
    "like và đăng ký",
    "like và subscribe",
    "hãy nhấn like",
    "ủng hộ kênh",
    "bật chuông thông báo",
    "nhấn chuông",
    "cảm ơn các bạn đã xem",
    "cảm ơn bạn đã xem",
    "cảm ơn các bạn đã theo dõi",
    "hẹn gặp lại các bạn",
    "video tiếp theo",
    "chia sẻ video này",
    "ghiền mì gõ",
)


def _normalize_for_match(text: str) -> str:
    """Lowercase and collapse punctuation/space so patterns match reliably."""
    return re.sub(r"[^\w\s]", " ", text.lower()).strip()


def looks_like_hallucination(text: str) -> bool:
    """Return True when an ASR transcript looks like a Whisper fabrication."""
    normalized = _normalize_for_match(text)
    if not normalized:
        return False

    if any(pattern in normalized for pattern in _HALLUCINATION_PATTERNS):
        return True

    tokens = normalized.split()
    if len(tokens) < 4:
        return False

    max_repeat = max(2, int(settings.ASR_HALLUCINATION_MAX_REPEAT))
    for size in (2, 3, 4):
        if len(tokens) < size * max_repeat:
            continue
        grams = Counter(
            " ".join(tokens[i : i + size])
            for i in range(len(tokens) - size + 1)
        )
        if any(count >= max_repeat for count in grams.values()):
            return True

    return False


def load_audio_file(audio_path: str | Path, target_sr: int = 16000) -> tuple[np.ndarray, float]:
    """
    Ingest audio file in WAV, MP3, M4A, FLAC, OGG, or WebM format,
    normalize to mono float32, and resample to target_sr (16 kHz).

    Returns:
        tuple of (audio_samples, duration_seconds)

    Raises:
        ValueError: If audio is corrupted, empty, or silent.
    """
    path_str = str(audio_path)
    audio_data: np.ndarray | None = None

    # First attempt decoding via PyAV (supports WAV, MP3, M4A/AAC, FLAC, OGG, WebM)
    try:
        import av

        container = av.open(path_str)
        try:
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=target_sr)
            frames = []
            for frame in container.decode(audio=0):
                for rf in resampler.resample(frame):
                    frames.append(rf.to_ndarray().flatten())
            if frames:
                audio_data = np.concatenate(frames).astype(np.float32)
        finally:
            container.close()
    except Exception as av_err:
        logger.debug("PyAV decode failed (%s), attempting soundfile fallback", av_err)
        try:
            data, sr = sf.read(path_str)
            if data.ndim > 1:
                data = data.mean(axis=1)
            if sr != target_sr:
                try:
                    import soxr

                    data = soxr.resample(data, sr, target_sr)
                except ImportError:
                    try:
                        import librosa

                        data = librosa.resample(data, orig_sr=sr, target_sr=target_sr)
                    except ImportError:
                        target_len = int(len(data) * target_sr / sr)
                        data = np.interp(
                            np.linspace(0, len(data), target_len, endpoint=False),
                            np.arange(len(data)),
                            data,
                        ).astype(np.float32)
            audio_data = data.astype(np.float32)
        except Exception as sf_err:
            raise ValueError(f"Unreadable audio content: {sf_err}") from sf_err

    if audio_data is None or len(audio_data) == 0:
        raise ValueError("Audio file is empty or contains no readable audio data.")

    # Check for silent audio (all zeros or near-zero amplitude)
    if float(np.abs(audio_data).max()) < 1e-4:
        raise ValueError("Audio is silent or contains no detectable speech.")

    duration = round(float(len(audio_data) / target_sr), 2)
    return audio_data, duration


def _frame_rms_dbfs(audio_data: np.ndarray, frame_length: int) -> np.ndarray:
    """Return per-frame RMS in dBFS for a mono float32 signal."""
    if audio_data.size == 0 or frame_length <= 0:
        return np.empty(0, dtype=np.float32)
    usable = audio_data.size - (audio_data.size % frame_length)
    if usable == 0:
        return np.empty(0, dtype=np.float32)
    frames = audio_data[:usable].reshape(-1, frame_length).astype(np.float32)
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    return (20.0 * np.log10(np.maximum(rms, 1e-10))).astype(np.float32)


def _energy_says_speech(
    audio: np.ndarray,
    *,
    sample_rate: int,
    frame_ms: int,
    min_dbfs: float,
    noise_margin_db: float,
    min_speech_ms: float,
) -> bool:
    """Cheap energy gate: is there sustained loudness above the noise floor?"""
    frame_length = max(1, int(sample_rate * frame_ms / 1000))
    frame_db = _frame_rms_dbfs(audio, frame_length)
    if frame_db.size == 0:
        return False

    total_ms = float(frame_db.size) * float(frame_ms)
    noise_floor_db = float(np.percentile(frame_db, 10))
    threshold_db = max(float(min_dbfs), noise_floor_db + float(noise_margin_db))
    voiced_ms = float(np.count_nonzero(frame_db > threshold_db)) * float(frame_ms)
    if voiced_ms >= float(min_speech_ms):
        return True

    # Clips shorter than two speech windows cannot yield a stable noise floor;
    # fall back to the loudest frame so a single short word still passes.
    if total_ms < float(min_speech_ms) * 2.0:
        return float(np.max(frame_db)) >= float(min_dbfs)
    return False


def has_speech(
    audio_data: np.ndarray,
    sample_rate: int = 16000,
    *,
    frame_ms: int | None = None,
    min_dbfs: float | None = None,
    noise_margin_db: float | None = None,
    min_speech_ms: float | None = None,
    detector: VADAdapter | None = None,
    engine: str | None = None,
) -> bool:
    """Return True when the clip holds actual speech.

    Whisper-family models generate plausible text for silence *and* for
    high-energy non-speech such as breath or wind. The cheap energy gate runs
    first; a Silero speech/non-speech check then rejects anything that merely
    sounds loud. Callers can force the energy-only engine for tests or for
    offline fallback.
    """
    frame_ms = settings.ASR_VAD_FRAME_MS if frame_ms is None else frame_ms
    min_dbfs = settings.ASR_VAD_MIN_DBFS if min_dbfs is None else min_dbfs
    noise_margin_db = (
        settings.ASR_VAD_NOISE_MARGIN_DB
        if noise_margin_db is None
        else noise_margin_db
    )
    min_speech_ms = (
        settings.ASR_VAD_MIN_SPEECH_MS if min_speech_ms is None else min_speech_ms
    )
    engine = (settings.ASR_VAD_ENGINE if engine is None else engine).lower()

    audio = np.asarray(audio_data, dtype=np.float32).flatten()
    if audio.size == 0:
        return False

    if not _energy_says_speech(
        audio,
        sample_rate=sample_rate,
        frame_ms=frame_ms,
        min_dbfs=float(min_dbfs),
        noise_margin_db=float(noise_margin_db),
        min_speech_ms=float(min_speech_ms),
    ):
        return False

    if engine != "silero":
        return True

    vad = detector if detector is not None else get_vad_adapter()
    try:
        return vad.is_speech(audio)
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        if settings.ASR_VAD_ALLOW_FALLBACK:
            logger.warning(
                "Silero VAD failed (%s); falling back to the energy gate.", exc
            )
            return True
        raise


class ASRAdapter:
    """High-accuracy Vietnamese ASR adapter using PhoASR-whisper-small."""

    def __init__(self, device: str | None = None) -> None:
        self.device = device or settings.effective_device()
        self.model_id = self._resolve_model_source()
        self._pipe = None
        self._lock = threading.Lock()
        self._vad: VADAdapter | None = None

    def set_vad(self, vad: VADAdapter) -> None:
        """Attach the speech/non-speech detector provided by ModelManager."""
        self._vad = vad

    @staticmethod
    def _resolve_model_source() -> str:
        """Prefer a complete local snapshot, falling back to the Hugging Face ID."""
        local_dir = Path(settings.PHOASR_LOCAL_DIR).expanduser()
        has_config = (local_dir / "config.json").is_file()
        has_weights = (local_dir / "model.safetensors").is_file() or (
            local_dir / "pytorch_model.bin"
        ).is_file()
        if has_config and has_weights:
            logger.info("Using local PhoASR snapshot: %s", local_dir)
            return str(local_dir.resolve())
        return settings.PHOASR_MODEL_ID

    def load(self) -> None:
        """Load PhoASR pipeline onto target device."""
        if self._pipe is None:
            logger.info("Loading PhoASR (%s) onto %s...", self.model_id, self.device)
            # Parse device string to get GPU index (e.g., "cuda:1" -> 1, "cuda" -> 0, else -1 for CPU)
            if self.device.startswith("cuda"):
                parts = self.device.split(":")
                device_arg = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            else:
                device_arg = -1
            self._pipe = pipeline(
                "automatic-speech-recognition",
                model=self.model_id,
                device=device_arg,
            )
            logger.info("PhoASR ready.")

    def transcribe_array(
        self,
        audio_data: np.ndarray,
        duration: float | None = None,
    ) -> dict[str, Any]:
        """Transcribe already-decoded mono float32 audio at 16 kHz.

        Avoids re-reading/re-decoding the audio when the caller already holds
        the samples in memory (e.g. raw PCM from the streaming endpoint).
        """
        audio = np.asarray(audio_data, dtype=np.float32).flatten()
        if duration is None:
            duration = round(float(audio.size / 16000), 2)

        # Gate silence/noise before loading or running Whisper. Without this the
        # model invents fluent text for non-speech audio (hallucination).
        if not has_speech(audio, detector=self._vad):
            peak = float(np.max(np.abs(audio))) if audio.size else 0.0
            logger.info(
                "ASR skipped: no speech detected (duration=%.2fs peak=%.4f)", duration, peak
            )
            return {
                "text": "",
                "language": "vi",
                "duration": duration,
                "word_timestamps": None,
            }

        self.load()
        generate_kwargs = {
            "task": "transcribe",
            "language": "vi",
        }
        with self._lock:
            res = self._pipe(audio, generate_kwargs=generate_kwargs)
        text = res.get("text", "").strip()

        if settings.ASR_HALLUCINATION_FILTER and looks_like_hallucination(text):
            logger.info(
                "ASR transcript dropped as likely hallucination (duration=%.2fs chars=%d)",
                duration,
                len(text),
            )
            text = ""

        return {
            "text": text,
            "language": "vi",
            "duration": duration,
            "word_timestamps": None,
        }

    def transcribe(self, audio_path: str | Path) -> dict[str, Any]:
        """
        Transcribe audio file into Vietnamese text.

        Returns:
            dict with 'text', 'language', and 'duration'.
        """
        data, duration = load_audio_file(audio_path, target_sr=16000)
        return self.transcribe_array(data, duration)

    def unload(self) -> None:
        """Free pipeline memory."""
        self._pipe = None
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        logger.info("PhoASR unloaded.")

