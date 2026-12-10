"""Application configuration using pydantic-settings."""
import logging
from functools import lru_cache

import torch
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _resolve_effective_device(device_setting: str) -> str:
    """Evaluate and cache effective device availability with fallback to CPU."""
    if device_setting.startswith("cuda"):
        if not torch.cuda.is_available():
            logger.warning("CUDA requested but torch.cuda.is_available() is False — falling back to CPU.")
            return "cpu"
        try:
            # Parse device index if specified (e.g., "cuda:1")
            device_index = 0
            if ":" in device_setting:
                parts = device_setting.split(":")
                if parts[1].isdigit():
                    device_index = int(parts[1])
            # Test kernel execution on the specified device (catches older compute capability mismatch)
            t = torch.tensor([1.0], device=f"cuda:{device_index}")
            _ = t * 2
            return device_setting
        except Exception as e:
            logger.warning(
                f"CUDA device {device_setting} test failed ({e}) — falling back to CPU."
            )
            return "cpu"
    return device_setting


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables or .env file.

    All fields have sensible defaults so the app runs without a .env file,
    but production deployments should always set GEMMA_GGUF_PATH explicitly.
    """

    # ── Model identifiers / paths ──────────────────────────────────────────
    MODELS_DIR: str = "./models"
    PHOASR_MODEL_ID: str = "Qualcomm-AI-Research/PhoASR-whisper-small"
    PHOASR_LOCAL_DIR: str = "./models/phoasr"
    GEMMA_GGUF_PATH: str = "./models/gemma/translategemma-4b-it.Q5_K_M.gguf"
    # Vision encoder (mmproj) required by POST /api/ocr: TranslateGemma reads
    # text straight from the photo. When this path is empty or missing, the
    # adapter also looks for an mmproj file next to the GGUF.
    GEMMA_MMPROJ_PATH: str = "./models/gemma/translategemma-4b-it.mmproj-f16.gguf"

    # ── Compute device ─────────────────────────────────────────────────────
    DEVICE: str = "cuda"

    # ── Gemma llama-cpp options ────────────────────────────────────────────
    GEMMA_N_CTX: int = 4096
    GEMMA_N_GPU_LAYERS: int = -1  # -1 = all layers on GPU

    # ── Audio constraints ──────────────────────────────────────────────────
    MAX_AUDIO_DURATION_S: float = 30.0

    # ── ASR speech gate (reject silence/noise before Whisper) ──────────────
    ASR_VAD_FRAME_MS: int = 30
    ASR_VAD_MIN_DBFS: float = -45.0
    ASR_VAD_NOISE_MARGIN_DB: float = 8.0
    ASR_VAD_MIN_SPEECH_MS: float = 200.0
    # Speech/non-speech classifier used after the cheap energy gate. "silero"
    # rejects breath/wind that the energy VAD mistakes for speech.
    ASR_VAD_ENGINE: str = "silero"
    ASR_VAD_ALLOW_FALLBACK: bool = True
    ASR_SILERO_THRESHOLD: float = 0.5
    ASR_SILERO_MIN_SPEECH_MS: float = 200.0
    ASR_SILERO_USE_ONNX: bool = False
    # Drop transcripts that match known Whisper hallucination patterns.
    ASR_HALLUCINATION_FILTER: bool = True
    ASR_HALLUCINATION_MAX_REPEAT: int = 3

    # ── Live streaming: near-streaming partial ASR cadence ─────────────────
    # How often a partial transcript is refreshed while the user is still
    # speaking. Lower values make text appear sooner but run ASR more often.
    STREAM_PARTIAL_MIN_S: float = 0.6
    STREAM_PARTIAL_INTERVAL_S: float = 0.7
    STREAM_PARTIAL_MIN_GROWTH_S: float = 0.4

    # ── Online fallback ────────────────────────────────────────────────────
    ALLOW_ONLINE_FALLBACK: bool = False

    # ── TTS options ────────────────────────────────────────────────────────
    EDGE_TTS_ENABLED: bool = True

    # ── Server options ─────────────────────────────────────────────────────
    API_PREFIX: str = "/api"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    API_KEY: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    def effective_device(self) -> str:
        """Return 'cuda' if CUDA is actually available and executable, otherwise fall back to 'cpu'."""
        return _resolve_effective_device(self.DEVICE)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached singleton Settings instance."""
    return Settings()


# Convenience singleton for direct import
settings: Settings = get_settings()
