"""Model Manager singleton orchestrating PhoASR, TranslateGemma, RapidOCR, and Hybrid TTS."""
from __future__ import annotations

import asyncio
import logging

from app.core.config import settings
from app.models.asr_adapter import ASRAdapter
from app.models.ocr_adapter import OCRAdapter
from app.models.translation_adapter import TranslationAdapter
from app.models.tts_adapter import TTSAdapter
from app.models.vad_adapter import VADAdapter, get_vad_adapter

logger = logging.getLogger(__name__)


class ModelManager:
    """Singleton model coordinator managing lifecycle, memory, and inference dispatch."""

    def __init__(self) -> None:
        self.device = settings.effective_device()
        self._asr: ASRAdapter | None = None
        self._translation: TranslationAdapter | None = None
        self._ocr: OCRAdapter | None = None
        self._tts: TTSAdapter | None = None
        self._vad: VADAdapter | None = None
        self._is_started: bool = False
        self._startup_errors: dict[str, str] = {}

    async def startup(self) -> None:
        """Initialize core models at server boot, loading them eagerly."""
        if not self._is_started:
            logger.info("Initializing ModelManager on %s...", self.device)
            self._startup_errors = {}
            
            # Load ASR model (runs in executor to avoid blocking the event loop)
            try:
                self._asr = ASRAdapter(device=self.device)
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, self._asr.load)
                logger.info("PhoASR model loaded successfully.")
            except Exception as e:
                logger.error("Failed to load PhoASR model: %s", e)
                self._startup_errors["asr"] = str(e)
                self._asr = None

            # Load the Silero speech/non-speech gate used by the ASR adapter.
            try:
                self._vad = get_vad_adapter()
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, self._vad.load)
                if self._asr is not None:
                    self._asr.set_vad(self._vad)
                logger.info("Silero VAD loaded successfully.")
            except Exception as e:
                logger.error("Failed to load Silero VAD: %s", e)
                self._startup_errors["vad"] = str(e)
                self._vad = None

            # Load Translation model
            try:
                self._translation = TranslationAdapter()
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, self._translation.load)
                logger.info("TranslateGemma model loaded successfully.")
            except Exception as e:
                logger.error("Failed to load TranslateGemma model: %s", e)
                self._startup_errors["translation"] = str(e)
                self._translation = None
            
            # Initialize OCR adapter (CPU, no heavy loading)
            try:
                self._ocr = OCRAdapter(
                    engine=getattr(settings, "OCR_ENGINE", "rapidocr"),
                    paddle_lang=getattr(settings, "OCR_PADDLE_LANG", "en"),
                    paddle_enable_mkldnn=getattr(settings, "OCR_PADDLE_ENABLE_MKLDNN", False),
                    auto_fallback=getattr(settings, "OCR_AUTO_FALLBACK", True),
                    fallback_min_items=getattr(settings, "OCR_FALLBACK_MIN_ITEMS", 2),
                    fallback_min_chars=getattr(settings, "OCR_FALLBACK_MIN_CHARS", 12),
                )
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, self._ocr.load)
                logger.info("OCR engine initialized (engine=%s).", self._ocr.engine)
            except Exception as e:
                logger.error("Failed to initialize OCR engine: %s", e)
                self._startup_errors["ocr"] = str(e)
                self._ocr = None
            
            # Initialize TTS adapter (CPU, lazy loading of models)
            self._tts = TTSAdapter()
            
            self._is_started = True
            logger.info("ModelManager startup complete.")

    async def shutdown(self) -> None:
        """Unload models and release hardware memory."""
        logger.info("Shutting down ModelManager...")
        if self._asr is not None:
            self._asr.unload()
            self._asr = None
        if self._vad is not None:
            self._vad.unload()
            self._vad = None
        self._translation = None
        self._ocr = None
        self._tts = None
        self._is_started = False
        logger.info("ModelManager shutdown complete.")

    async def get_asr(self) -> ASRAdapter:
        """Return the active ASR adapter. Raises RuntimeError if not loaded after startup."""
        if self._asr is None:
            if self._is_started:
                raise RuntimeError(
                    "ASR adapter not available (failed to load during startup). "
                    f"Error: {self._startup_errors.get('asr', 'unknown error')}"
                )
            # Pre-startup: create instance (should not happen in normal flow)
            self._asr = ASRAdapter(device=self.device)
        return self._asr

    async def get_translation(self) -> TranslationAdapter:
        """Return the active Translation adapter. Raises RuntimeError if not loaded after startup."""
        if self._translation is None:
            if self._is_started:
                raise RuntimeError(
                    "Translation adapter not available (failed to load during startup). "
                    f"Error: {self._startup_errors.get('translation', 'unknown error')}"
                )
            # Pre-startup: create instance (should not happen in normal flow)
            self._translation = TranslationAdapter()
        return self._translation

    async def get_ocr(self) -> OCRAdapter:
        """Return the active OCR adapter. Raises RuntimeError if not loaded after startup."""
        if self._ocr is None:
            if self._is_started:
                raise RuntimeError(
                    "OCR adapter not available (failed to load during startup). "
                    f"Error: {self._startup_errors.get('ocr', 'unknown error')}"
                )
            # Pre-startup: create instance (should not happen in normal flow)
            self._ocr = OCRAdapter(
                engine=getattr(settings, "OCR_ENGINE", "rapidocr"),
                paddle_lang=getattr(settings, "OCR_PADDLE_LANG", "en"),
                paddle_enable_mkldnn=getattr(settings, "OCR_PADDLE_ENABLE_MKLDNN", False),
                auto_fallback=getattr(settings, "OCR_AUTO_FALLBACK", True),
                fallback_min_items=getattr(settings, "OCR_FALLBACK_MIN_ITEMS", 2),
                fallback_min_chars=getattr(settings, "OCR_FALLBACK_MIN_CHARS", 12),
            )
        return self._ocr

    async def get_tts(self) -> TTSAdapter:
        """Return the active TTS adapter."""
        if self._tts is None:
            self._tts = TTSAdapter()
        return self._tts

    def get_vad(self) -> VADAdapter:
        """Return the Silero speech/non-speech detector."""
        if self._vad is None:
            self._vad = get_vad_adapter()
        return self._vad

    def get_status(self) -> dict:
        """Report which models are currently loaded (used by GET /api/metrics)."""
        return {
            "device": self.device,
            "started": self._is_started,
            "models_loaded": {
                "asr": self._asr is not None and self._asr._pipe is not None,
                "vad": self._vad is not None and self._vad.backend != "none",
                "translation": self._translation is not None
                and self._translation._llm is not None,
                "ocr": self._ocr is not None and self._ocr._engine is not None,
                "tts_pocket": (
                    self._tts is not None
                    and bool(getattr(self._tts, "_pocket_models", None))
                    and any(m is not None for m in self._tts._pocket_models.values())
                ),
            },
            "load_errors": self._startup_errors.copy(),
        }


_manager_instance: ModelManager | None = None


def get_model_manager() -> ModelManager:
    """Return singleton ModelManager instance."""
    global _manager_instance
    if _manager_instance is None:
        _manager_instance = ModelManager()
    return _manager_instance
