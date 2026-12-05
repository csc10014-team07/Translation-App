"""TTS Adapter providing Hybrid Voice-Cloning and Natural Neural Speech."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app.core.config import settings

logger = logging.getLogger(__name__)

# Pocket TTS supported languages mapping (short code -> canonical model name)
POCKET_TTS_LANG_MAP: dict[str, str] = {
    "en": "english", "english": "english",
    "fr": "french", "french": "french",
    "de": "german", "german": "german",
    "es": "spanish", "spanish": "spanish",
    "pt": "portuguese", "portuguese": "portuguese",
    "it": "italian", "italian": "italian",
    "nl": "dutch", "dutch": "dutch",
}
POCKET_TTS_LANGUAGES = set(POCKET_TTS_LANG_MAP.keys())

# Edge TTS language to voice mapping
EDGE_VOICES_FEMALE = {
    "vi": "vi-VN-HoaiMyNeural", "vietnamese": "vi-VN-HoaiMyNeural", "vie": "vi-VN-HoaiMyNeural",
    "en": "en-US-JennyNeural", "english": "en-US-JennyNeural",
    "ja": "ja-JP-NanamiNeural", "japanese": "ja-JP-NanamiNeural",
    "zh": "zh-CN-XiaoxiaoNeural", "chinese": "zh-CN-XiaoxiaoNeural",
    "ko": "ko-KR-SunHiNeural", "korean": "ko-KR-SunHiNeural",
    "fr": "fr-FR-DeniseNeural", "french": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural", "german": "de-DE-KatjaNeural",
    "es": "es-ES-ElviraNeural", "spanish": "es-ES-ElviraNeural",
    "pt": "pt-BR-FranciscaNeural", "portuguese": "pt-BR-FranciscaNeural",
    "it": "it-IT-ElsaNeural", "italian": "it-IT-ElsaNeural",
    "ru": "ru-RU-SvetlanaNeural", "russian": "ru-RU-SvetlanaNeural",
}

EDGE_VOICES_MALE = {
    "vi": "vi-VN-NamMinhNeural", "vietnamese": "vi-VN-NamMinhNeural", "vie": "vi-VN-NamMinhNeural",
    "en": "en-US-GuyNeural", "english": "en-US-GuyNeural",
    "ja": "ja-JP-KeitaNeural", "japanese": "ja-JP-KeitaNeural",
    "zh": "zh-CN-YunxiNeural", "chinese": "zh-CN-YunxiNeural",
    "ko": "ko-KR-InJoonNeural", "korean": "ko-KR-InJoonNeural",
    "fr": "fr-FR-HenriNeural", "french": "fr-FR-HenriNeural",
    "de": "de-DE-KillianNeural", "german": "de-DE-KillianNeural",
    "es": "es-ES-AlvaroNeural", "spanish": "es-ES-AlvaroNeural",
    "pt": "pt-BR-AntonioNeural", "portuguese": "pt-BR-AntonioNeural",
    "it": "it-IT-DiegoNeural", "italian": "it-IT-DiegoNeural",
    "ru": "ru-RU-DmitryNeural", "russian": "ru-RU-DmitryNeural",
}

EDGE_VOICES = EDGE_VOICES_FEMALE

_VOICE_STATE_CACHE_MAX = 4
_REFERENCE_HASH_CHUNK_BYTES = 1024 * 1024


class TTSResult(tuple):
    """Tuple of (audio_array, sample_rate) with synthesis metadata."""
    audio: np.ndarray
    sample_rate: int
    engine: str
    voice_note: str
    voice_cloned: bool
    reference_used: bool

    def __new__(
        cls,
        audio: np.ndarray,
        sample_rate: int,
        engine: str = "edge_tts",
        voice_note: str = "",
        voice_cloned: bool = False,
        reference_used: bool = False,
    ) -> TTSResult:
        obj = super().__new__(cls, (audio, sample_rate))
        obj.audio = audio
        obj.sample_rate = sample_rate
        obj.engine = engine
        obj.voice_note = voice_note
        obj.voice_cloned = voice_cloned
        obj.reference_used = reference_used
        return obj


class TTSAdapter:
    """Hybrid TTS adapter: Pocket TTS (CPU Voice Cloning) + Edge-TTS (Native Vietnamese & Neutral)."""

    def __init__(self) -> None:
        self._pocket_models: dict[str, Any] = {}
        self._pocket_load_locks: dict[str, threading.Lock] = {}
        self._pocket_inference_lock = threading.Lock()
        self._voice_state_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        # Pre-create locks for all Pocket TTS canonical languages
        for lang in set(POCKET_TTS_LANG_MAP.values()):
            self._pocket_load_locks[lang] = threading.Lock()

    def _load_pocket_tts(self, language: str) -> Any:
        """Load Pocket TTS model for a specific language."""
        lang_key = language.strip().lower()
        canonical_lang = POCKET_TTS_LANG_MAP.get(lang_key, lang_key)
        if canonical_lang not in self._pocket_models:
            lock = self._pocket_load_locks.get(canonical_lang)
            if lock is None:
                lock = threading.Lock()
                self._pocket_load_locks[canonical_lang] = lock
            with lock:
                # Double-check after acquiring lock
                if canonical_lang not in self._pocket_models:
                    try:
                        from pocket_tts import TTSModel
                        logger.info("Loading Pocket TTS model for %s on CPU (0MB VRAM)...", canonical_lang)
                        model = TTSModel.load_model(language=canonical_lang)
                        self._pocket_models[canonical_lang] = model
                        logger.info("Pocket TTS loaded successfully for %s on CPU.", canonical_lang)
                    except Exception as e:  # noqa: BLE001
                        logger.warning("Could not load Pocket TTS for %s: %s", canonical_lang, e)
                        self._pocket_models[canonical_lang] = None
        return self._pocket_models.get(canonical_lang)

    @staticmethod
    def _reference_digest(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(_REFERENCE_HASH_CHUNK_BYTES), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _cache_voice_state(self, key: str, state: dict[str, Any]) -> None:
        self._voice_state_cache[key] = state
        self._voice_state_cache.move_to_end(key)
        while len(self._voice_state_cache) > _VOICE_STATE_CACHE_MAX:
            self._voice_state_cache.popitem(last=False)

    def _cached_voice_state(self, key: str) -> dict[str, Any] | None:
        state = self._voice_state_cache.get(key)
        if state is not None:
            self._voice_state_cache.move_to_end(key)
        return state

    def _get_default_pocket_voice_for_language(self, language: str) -> str:
        """Get the default voice name for a Pocket TTS language."""
        try:
            from pocket_tts.default_parameters import get_default_voice_for_language

            return get_default_voice_for_language(language)
        except Exception:  # noqa: BLE001
            return "alba"

    def _get_pocket_voice_state(
        self,
        model: Any,
        reference_audio_path: str | Path | None,
        language: str,
    ) -> tuple[dict[str, Any], str, bool]:
        """Return (voice_state, note, cloned) preferring reference audio."""
        clone_error: Exception | None = None
        if reference_audio_path is not None:
            ref_path = Path(reference_audio_path)
            if ref_path.exists():
                key = f"clone:{language}:{self._reference_digest(ref_path)}"
                cached = self._cached_voice_state(key)
                if cached is not None:
                    return cached, "voice cloned from reference audio", True
                try:
                    state = model.get_state_for_audio_prompt(str(ref_path), truncate=True)
                    self._cache_voice_state(key, state)
                    logger.info("Pocket TTS voice cloning active from user reference audio.")
                    return state, "voice cloned from reference audio", True
                except Exception as e:  # noqa: BLE001
                    clone_error = e
                    logger.warning("Pocket TTS cloning failed (%s), using default voice.", e)

        voice_name = self._get_default_pocket_voice_for_language(language)
        key = f"default:{language}:{voice_name}"
        state = self._cached_voice_state(key)
        if state is None:
            state = model.get_state_for_audio_prompt(voice_name)
            self._cache_voice_state(key, state)
        if clone_error is not None:
            return (
                state,
                f"cloning failed ({clone_error}), using default voice '{voice_name}'",
                False,
            )
        return state, f"using default voice '{voice_name}'", False

    def _resolve_edge_voice(self, language: str, voice_style: str | None = None) -> tuple[str, str]:
        """Resolve the appropriate Edge-TTS voice based on language and voice_style.
        
        Returns:
            tuple of (voice_name, voice_note)
        """
        lang_key = language.strip().lower()
        voice_note = ""
        
        if voice_style:
            style_key = voice_style.strip().lower()
            if "neural" in style_key:
                return voice_style.strip(), f"explicit voice: {voice_style}"
            if style_key in ("male", "nam", "boy", "man"):
                voice = EDGE_VOICES_MALE.get(lang_key, "en-US-GuyNeural")
                voice_note = f"male voice: {voice}"
                return voice, voice_note
            if style_key in ("female", "nu", "girl", "woman"):
                voice = EDGE_VOICES_FEMALE.get(lang_key, "en-US-JennyNeural")
                voice_note = f"female voice: {voice}"
                return voice, voice_note
        
        voice = EDGE_VOICES_FEMALE.get(lang_key, "en-US-JennyNeural")
        voice_note = f"default voice: {voice}"
        return voice, voice_note

    def _is_edge_language_supported(self, language: str) -> bool:
        """Check if a language is supported by Edge-TTS."""
        lang_key = language.strip().lower()
        # All languages that have entries in EDGE_VOICES_FEMALE or EDGE_VOICES_MALE are supported
        supported = set(EDGE_VOICES_FEMALE.keys()) | set(EDGE_VOICES_MALE.keys())
        return lang_key in supported

    async def _synthesize_edge_tts(
        self, text: str, language: str, voice_style: str | None = None
    ) -> TTSResult:
        """Synthesize using Edge-TTS with async/await."""
        if not settings.EDGE_TTS_ENABLED:
            raise RuntimeError("Edge-TTS is disabled (EDGE_TTS_ENABLED=false)")
        
        if not self._is_edge_language_supported(language):
            lang_key = language.strip().lower()
            raise ValueError(f"Unknown Edge-TTS language: {language} (lang_key: {lang_key})")
        
        import aiohttp
        import edge_tts

        voice, voice_note = self._resolve_edge_voice(language, voice_style)

        def _run_edge_tts() -> tuple[np.ndarray, int]:
            import asyncio as _asyncio

            async def _synth() -> tuple[np.ndarray, int]:
                connector = aiohttp.TCPConnector(limit=10, force_close=True, limit_per_host=5)
                comm = edge_tts.Communicate(
                    text,
                    voice,
                    connector=connector,
                    connect_timeout=10,
                    receive_timeout=20,
                )
                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False, mode='wb') as tmp:
                    tmp_path = tmp.name
                try:
                    await comm.save(tmp_path)
                    data, sr = await _asyncio.to_thread(sf.read, tmp_path)
                    if data.ndim > 1:
                        data = data.mean(axis=1)
                    return data.astype(np.float32), int(sr)
                finally:
                    Path(tmp_path).unlink(missing_ok=True)

            return _asyncio.run(_synth())

        audio_arr, sr = await asyncio.to_thread(_run_edge_tts)
        return TTSResult(
            audio_arr,
            sr,
            engine="edge_tts",
            voice_note=voice_note,
            reference_used=False,
        )

    async def synthesize(
        self,
        text: str,
        language: str = "English",
        reference_audio_path: str | Path | None = None,
        voice_style: str | None = None,
        preferred_engine: str | None = None,
    ) -> TTSResult:
        """
        Synthesize speech from text.

        For Pocket TTS supported languages (en/fr/de/es/pt/it), use Pocket TTS on CPU
        with voice cloning when reference audio is provided.
        For other languages, use Edge-TTS for native neural speech.

        Returns:
            TTSResult: Tuple of (audio_array: np.ndarray, sample_rate: int) with .engine and .voice_note attributes
        Raises:
            ValueError: If the requested engine is not available or language is unsupported
            RuntimeError: If Edge-TTS is disabled but required, or synthesis fails
        """
        lang_lower = language.strip().lower()
        is_vietnamese = lang_lower in ("vi", "vietnamese", "vie")

        # Explicit engine selection
        if preferred_engine:
            preferred_lower = preferred_engine.lower()
            if preferred_lower == "pocket_tts":
                canonical_lang = POCKET_TTS_LANG_MAP.get(lang_lower)
                if not canonical_lang:
                    raise ValueError(f"Pocket TTS does not support language: {language}")
                loop = asyncio.get_running_loop()
                return await loop.run_in_executor(
                    None,
                    self._synthesize_pocket_tts,
                    text,
                    canonical_lang,
                    reference_audio_path,
                    voice_style,
                )
            if preferred_lower == "edge_tts":
                if not settings.EDGE_TTS_ENABLED:
                    raise RuntimeError("Edge-TTS is disabled (EDGE_TTS_ENABLED=false)")
                if not self._is_edge_language_supported(language):
                    raise ValueError(f"Unknown Edge-TTS language: {language}")
                return await self._synthesize_edge_tts(text, language, voice_style)

        # Vietnamese always uses Edge-TTS
        if is_vietnamese:
            if not settings.EDGE_TTS_ENABLED:
                raise RuntimeError("Edge-TTS is disabled (EDGE_TTS_ENABLED=false)")
            if not self._is_edge_language_supported(language):
                raise ValueError(f"Unknown Edge-TTS language: {language}")
            return await self._synthesize_edge_tts(text, language, voice_style)

        # Pocket TTS languages: use Pocket TTS when a real reference audio exists
        canonical_lang = POCKET_TTS_LANG_MAP.get(lang_lower)
        if canonical_lang and reference_audio_path is not None:
            ref_path = Path(reference_audio_path)
            if ref_path.exists():
                loop = asyncio.get_running_loop()
                return await loop.run_in_executor(
                    None,
                    self._synthesize_pocket_tts,
                    text,
                    canonical_lang,
                    reference_audio_path,
                    voice_style,
                )

        # Default: Edge-TTS
        if not settings.EDGE_TTS_ENABLED:
            raise RuntimeError("Edge-TTS is disabled (EDGE_TTS_ENABLED=false)")
        if not self._is_edge_language_supported(language):
            raise ValueError(f"Unknown Edge-TTS language: {language}")
        return await self._synthesize_edge_tts(text, language, voice_style)

    def _synthesize_pocket_tts(
        self,
        text: str,
        language: str,
        reference_audio_path: str | Path | None,
        voice_style: str | None,
    ) -> TTSResult:
        """Synthesize using Pocket TTS with per-language model loading."""
        # Load Pocket TTS for this language
        model = self._load_pocket_tts(language)
        if model is None:
            raise RuntimeError(f"Pocket TTS model failed to load for {language}")
        
        try:
            with self._pocket_inference_lock:
                state, voice_note, cloned = self._get_pocket_voice_state(
                    model, reference_audio_path, language
                )

                if voice_style and voice_style.lower() != "pocket_tts":
                    try:
                        state = model.get_state_for_audio_prompt(voice_style)
                        voice_note = f"voice style: {voice_style}"
                        cloned = False
                    except Exception as e:  # noqa: BLE001
                        logger.warning(
                            "Voice style '%s' not recognized, using current voice: %s",
                            voice_style,
                            e,
                        )
                        voice_note = (
                            f"voice style '{voice_style}' not recognized, "
                            "using current voice"
                        )

                audio_tensor = model.generate_audio(state, text, max_tokens=250)
                audio_np = audio_tensor.squeeze().cpu().numpy().astype(np.float32)

                return TTSResult(
                    audio_np,
                    model.sample_rate,
                    engine="pocket_tts",
                    voice_note=voice_note,
                    voice_cloned=cloned,
                    reference_used=reference_audio_path is not None,
                )
        except Exception as e:  # noqa: BLE001
            logger.warning("Pocket TTS synthesis failed for %s: %s", language, e)
            raise RuntimeError(f"Pocket TTS synthesis failed: {e}") from e
