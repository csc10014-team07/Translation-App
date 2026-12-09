"""OCR Adapter: RapidOCR for layout, EasyOCR for Vietnamese recognition.

RapidOCR converts the PaddleOCR models to ONNX and runs them through ONNX
Runtime on the CPU, so OCR never consumes GPU VRAM. Its PP-OCRv6 multilingual
dictionary, however, only carries base Latin letters (``ơ``, ``ă``, ``đ``) and
no tone-marked vowels (``ế``, ``ộ``, ``ữ``), so Vietnamese text loses its tones
and becomes unreadable. The layout (detection) still comes from RapidOCR, and
the cropped line images are read by EasyOCR's Vietnamese recognition model,
which knows the full tone-marked alphabet.

Chinese and Japanese keep RapidOCR recognition, because the Vietnamese model
cannot read CJK glyphs.
"""
from __future__ import annotations

import io
import logging
import threading
from pathlib import Path
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]

# EasyOCR's Vietnamese recognition model carries the full tone-marked alphabet
# and still reads English perfectly, so both Latin languages use it.
_EASYOCR_MODEL_LANGUAGES = ("vi",)
# The Vietnamese model cannot read CJK glyphs: Chinese and Japanese stay on
# the PP-OCRv6 recognizer.
_RAPIDOCR_ONLY_LANGUAGES = frozenset({"zh", "ja"})
# Detection boxes hug the glyphs and can clip the accents stacked above a vowel
# (ế, ộ), so every crop gets a little vertical breathing room.
_EASYOCR_CROP_PADDING_RATIO = 0.15
# One recognition batch for all lines of an image is faster than line by line.
_EASYOCR_BATCH_SIZE = 8
# PP-OCRv6 ships with 0.5/0.3 detection thresholds. A handheld photo often
# carries small or low-contrast print right below that bar: with the defaults a
# 12 px page produced no box at all and only 1 of 8 lines at 14 px, while a
# photo without text still produced none after lowering them.
_DETECTION_BOX_THRESHOLD = 0.3
_DETECTION_THRESHOLD = 0.2


def _resolve_model_root_dir(
    configured_value: str,
    *,
    cwd: Path | None = None,
    project_root: Path | None = None,
) -> Path:
    """Resolve a possibly-relative RapidOCR model directory.

    Relative defaults are anchored to the repository root so running uvicorn
    from ``backend/`` still finds weights downloaded by ``download_models.py``.
    An existing path relative to the current working directory is kept for
    custom deployments.
    """
    configured = Path(configured_value).expanduser()
    if configured.is_absolute():
        return configured

    working_dir = cwd or Path.cwd()
    root = project_root or _PROJECT_ROOT
    cwd_candidate = (working_dir / configured).resolve()
    if cwd_candidate.exists():
        return cwd_candidate

    project_candidate = (root / configured).resolve()
    if project_candidate.exists() or (root / "backend" / "app").is_dir():
        return project_candidate
    return cwd_candidate


def _clamp_box(
    points: list[list[float]], image_width: int, image_height: int
) -> dict[str, Any] | None:
    """Build an axis-aligned 4-corner box clamped to the image bounds."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    left = max(0.0, min(xs))
    top = max(0.0, min(ys))
    right = min(float(image_width), max(xs))
    bottom = min(float(image_height), max(ys))
    if right <= left or bottom <= top:
        return None
    return {
        "points": points,
        "rect": [[left, top], [right, top], [right, bottom], [left, bottom]],
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
    }


def _parse_points(raw: Any) -> list[list[float]] | None:
    try:
        points = [[float(p[0]), float(p[1])] for p in raw]
    except Exception:
        return None
    return points if len(points) == 4 else None


def _resolve_bounds(raw_boxes: list[Any], image_width: int, image_height: int) -> tuple[int, int]:
    """Fall back to the largest observed coordinate when size is unknown."""
    if image_width > 0 and image_height > 0:
        return image_width, image_height
    max_x = 0.0
    max_y = 0.0
    for raw in raw_boxes:
        points = _parse_points(raw)
        if points is None:
            continue
        max_x = max(max_x, max(p[0] for p in points))
        max_y = max(max_y, max(p[1] for p in points))
    return max(1, int(max_x)), max(1, int(max_y))


def _prefers_easyocr_recognition(language_hint: str | None) -> bool:
    """Return True unless the user explicitly asked for Chinese or Japanese.

    The mobile app always sends the selected source language, so Chinese and
    Japanese images keep the PP-OCRv6 recognizer. When the hint is missing,
    Vietnamese/English is the safe default: the app's default source language
    is Vietnamese.
    """
    return (language_hint or "").strip().lower() not in _RAPIDOCR_ONLY_LANGUAGES


def _easyocr_crop_boxes(
    raw_boxes: list[Any], image_width: int, image_height: int
) -> list[list[int]]:
    """Turn detected quadrilaterals into EasyOCR ``horizontal_list`` crops.

    The returned list is aligned with ``raw_boxes``: an unparseable box keeps
    its slot as a 1x1 crop instead of shifting every later line onto the wrong
    text.
    """
    width = max(1, int(image_width))
    height = max(1, int(image_height))
    crops: list[list[int]] = []
    for raw in raw_boxes:
        points = _parse_points(raw)
        if points is None:
            crops.append([0, 1, 0, 1])
            continue
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        left = min(width - 1, max(0, int(min(xs))))
        right = min(width, max(left + 1, int(max(xs))))
        top = max(0, int(min(ys)))
        bottom = min(height, max(top + 1, int(max(ys))))
        padding = max(2, int((bottom - top) * _EASYOCR_CROP_PADDING_RATIO))
        crops.append(
            [
                left,
                right,
                max(0, top - padding),
                min(height, bottom + padding),
            ]
        )
    return crops


def build_text_boxes(
    raw_boxes: list[Any], image_width: int, image_height: int
) -> list[dict[str, Any]]:
    """Convert rapid OCR detections into axis-aligned 4-corner boxes.

    Every box holds four corners in pixel coordinates ordered top-left,
    top-right, bottom-right, bottom-left, so one uploaded image can carry
    many independent text regions.
    """
    result: list[dict[str, Any]] = []
    for raw in raw_boxes or []:
        points = _parse_points(raw)
        if points is None:
            continue
        box = _clamp_box(points, image_width, image_height)
        if box is not None:
            result.append(box)
    return result


def build_text_regions(
    raw_boxes: list[Any],
    texts: list[str] | tuple[str, ...] | None,
    image_width: int,
    image_height: int,
) -> list[dict[str, Any]]:
    """Pair every detected box with its recognized text.

    Boxes that cannot be parsed are skipped, so the pairing is computed while
    walking the raw detections instead of zipping two filtered lists.
    """
    width, height = _resolve_bounds(raw_boxes or [], image_width, image_height)
    text_items = list(texts or [])
    regions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_boxes or []):
        points = _parse_points(raw)
        if points is None:
            continue
        box = _clamp_box(points, width, height)
        if box is None:
            continue
        box["text"] = str(text_items[index]).strip() if index < len(text_items) else ""
        regions.append(box)
    return regions


_VIETNAMESE_CHARS = frozenset(
    "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
)
# A Vietnamese sentence has diacritics on a large share of its letters. A few
# accented characters in otherwise English text (browser tabs, names, loan
# words) must not flip the whole image to Vietnamese.
_VIETNAMESE_DIACRITIC_RATIO = 0.08
# One misread CJK glyph (icons, symbols) must not turn an English photo into
# Chinese, so require both a minimum count and a minimum share.
_MIN_CJK_CHARS = 2
_CJK_CHAR_RATIO = 0.05


def detect_language(text: str) -> str:
    """Heuristic / frequency auto-language detector for Vietnamese, English, Chinese, Japanese."""
    stripped = text.strip()
    if not stripped:
        return "en"

    lower = stripped.lower()
    letters = [char for char in lower if char.isalpha()]
    if letters:
        vietnamese_letters = sum(
            1 for char in letters if char in _VIETNAMESE_CHARS
        )
        if vietnamese_letters / len(letters) >= _VIETNAMESE_DIACRITIC_RATIO:
            return "vi"

    # Japanese Hiragana / Katakana
    for char in stripped:
        cp = ord(char)
        if (0x3040 <= cp <= 0x309F) or (0x30A0 <= cp <= 0x30FF):
            return "ja"

    # Chinese CJK Unified Ideographs
    cjk_chars = sum(1 for char in stripped if 0x4E00 <= ord(char) <= 0x9FFF)
    if cjk_chars >= _MIN_CJK_CHARS and cjk_chars / len(stripped) >= _CJK_CHAR_RATIO:
        return "zh"

    return "en"


def _split_engine_result(result: Any) -> tuple[list[Any], list[str], Any]:
    """Normalise both RapidOCR result shapes into boxes, texts and the result object.

    Legacy rapidocr-onnxruntime returns ``(list[[box, text, score]], elapse)``;
    rapidocr>=3 returns an object with ``boxes``/``txts`` attributes.
    """
    if isinstance(result, tuple):
        detections = result[0] or []
        return [item[0] for item in detections], [item[1] for item in detections], None
    raw_boxes_obj = getattr(result, "boxes", None)
    texts_obj = getattr(result, "txts", None)
    raw_boxes = list(raw_boxes_obj) if raw_boxes_obj is not None else []
    texts = list(texts_obj) if texts_obj is not None else []
    return raw_boxes, texts, result


class OCRAdapter:
    """Two-Stage OCR adapter: RapidOCR layout + Vietnamese-aware recognition."""

    def __init__(self) -> None:
        self._engine: Any = None
        self._legacy_engine: bool = False
        self._easyocr: Any = None
        self._easyocr_unavailable: bool = False
        self._lock = threading.Lock()

    def _create_engine(self) -> Any:
        """Create a RapidOCR engine, preferring the v3 multilingual models."""
        model_root = _resolve_model_root_dir(settings.RAPIDOCR_MODEL_DIR)
        try:
            model_root.mkdir(parents=True, exist_ok=True)
            from rapidocr import EngineType, ModelType, OCRVersion, RapidOCR

            params = {
                "Global.model_root_dir": str(model_root),
                "Global.log_level": "warning",
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Det.model_type": ModelType.SMALL,
                "Det.ocr_version": OCRVersion.PPOCRV6,
                "Det.box_thresh": _DETECTION_BOX_THRESHOLD,
                "Det.thresh": _DETECTION_THRESHOLD,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.model_type": ModelType.SMALL,
                "Rec.ocr_version": OCRVersion.PPOCRV6,
            }
            logger.info(
                "Loading RapidOCR PP-OCRv6 small (ONNX Runtime, CPU, 0MB VRAM) from %s...",
                model_root,
            )
            self._legacy_engine = False
            return RapidOCR(params=params)
        except ImportError:
            # Compatibility with the legacy rapidocr-onnxruntime package.
            from rapidocr_onnxruntime import RapidOCR

            logger.warning(
                "rapidocr>=3 is not installed; falling back to legacy "
                "rapidocr-onnxruntime (Chinese/English models only)."
            )
            self._legacy_engine = True
            return RapidOCR()

    def load(self) -> None:
        """Load the RapidOCR engine (lazy models on first inference)."""
        if self._engine is None:
            try:
                self._engine = self._create_engine()
                logger.info("RapidOCR ready.")
            except ImportError:
                logger.error("rapidocr is not installed.")
                self._engine = None

    def _load_easyocr(self) -> Any:
        """Load EasyOCR's Vietnamese recognizer, or None when it is unusable.

        Only the recognition model is loaded: RapidOCR already produced the
        line boxes, so downloading the CRAFT detector would be wasted work.
        """
        if self._easyocr is not None:
            return self._easyocr
        if self._easyocr_unavailable:
            return None
        try:
            import easyocr

            model_dir = _resolve_model_root_dir(settings.EASYOCR_MODEL_DIR)
            model_dir.mkdir(parents=True, exist_ok=True)
            logger.info(
                "Loading EasyOCR Vietnamese recognizer (CPU, 0MB VRAM) from %s...",
                model_dir,
            )
            recognizer = easyocr.Reader(
                list(_EASYOCR_MODEL_LANGUAGES),
                gpu=False,
                detector=False,
                model_storage_directory=str(model_dir),
                verbose=False,
            )
            recognizer.batch_size = _EASYOCR_BATCH_SIZE
            self._easyocr = recognizer
            logger.info("EasyOCR Vietnamese recognizer ready.")
            return recognizer
        except Exception as exc:  # noqa: BLE001 - any failure means "use RapidOCR text"
            logger.warning(
                "EasyOCR Vietnamese recognizer unavailable (%s); "
                "falling back to RapidOCR text (Vietnamese tones may be lost).",
                exc,
            )
            self._easyocr_unavailable = True
            return None

    def _recognize_lines(
        self, recognizer: Any, image_input: bytes | str | Path, raw_boxes: list[Any]
    ) -> list[str] | None:
        """Read every detected line with EasyOCR, in one batched pass."""
        try:
            import numpy as np
            from PIL import Image, ImageOps

            source: Any = (
                io.BytesIO(image_input)
                if isinstance(image_input, (bytes, bytearray))
                else image_input
            )
            with Image.open(source) as pil_img:
                # Phone photos carry their rotation in EXIF; the detection boxes
                # are already upright, so the crops must be too.
                pixels = np.asarray(ImageOps.exif_transpose(pil_img).convert("RGB"))
            # The crop bounds come from the upright pixels: a rotated photo has
            # swapped width/height compared with the raw EXIF size.
            crops = _easyocr_crop_boxes(raw_boxes, pixels.shape[1], pixels.shape[0])
            # EasyOCR crops with OpenCV conventions, i.e. blue-green-red.
            image = pixels[:, :, ::-1]
            results = recognizer.recognize(
                image, horizontal_list=crops, free_list=[], detail=1
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("EasyOCR recognition failed (%s); using RapidOCR text.", exc)
            return None

        texts = [""] * len(crops)
        for index, item in enumerate(results or []):
            if index >= len(texts) or not item or len(item) < 2:
                continue
            texts[index] = str(item[1]).strip()
        return texts

    def _image_size(self, result: Any, image_input: bytes | str | Path) -> tuple[int, int]:
        """Return the pixel size that the returned boxes live in.

        ``result.img`` is the frame *after* RapidOCR preprocessing, which scales
        any photo whose longest side exceeds ``Global.max_side_len`` (2000 px by
        default) down to that limit. Detected boxes are mapped back to the
        original pixels, so using the preprocessed shape clamps them to the
        smaller size and drops every box in the right/bottom half of a phone
        photo. Read the original size from the input instead.
        """
        try:
            from PIL import Image, ImageOps

            if isinstance(image_input, (bytes, bytearray)):
                with Image.open(io.BytesIO(image_input)) as pil_img:
                    return pil_img.size
            if isinstance(image_input, (str, Path)):
                with Image.open(image_input) as pil_img:
                    # RapidOCR rotates path inputs by EXIF before detecting.
                    return ImageOps.exif_transpose(pil_img).size
        except Exception:
            logger.debug("Could not resolve image size for OCR output", exc_info=True)

        image = getattr(result, "img", None)
        shape = getattr(image, "shape", None)
        if shape is not None and len(shape) >= 2:
            return int(shape[1]), int(shape[0])
        return 0, 0

    def _run_engine(self, image_input: bytes | str | Path, *, recognize: bool) -> Any:
        """Run RapidOCR with explicit flags.

        RapidOCR treats ``None`` as "keep the previous value", so a
        detection-only call would silence recognition for every later image
        unless each call states what it wants.
        """
        if self._legacy_engine:
            return self._engine(image_input)
        return self._engine(
            image_input,
            use_det=True,
            use_cls=recognize,
            use_rec=recognize,
        )

    def extract_text_regions(
        self, image_input: bytes | str | Path, language_hint: str | None = None
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Extract text and per-line regions from an image.

        Args:
            image_input: Image bytes or a path.
            language_hint: Source language chosen by the user. Chinese and
                Japanese keep the RapidOCR recognizer; everything else is read
                by the Vietnamese model.

        Returns:
            Tuple of (full_text, detected_language, regions). Each region holds
            the recognized ``text`` plus its four-corner box and bounds.
        """
        self.load()
        if self._engine is None:
            raise RuntimeError(
                "RapidOCR engine is not available. Please verify rapidocr is installed."
            )

        use_easyocr = not self._legacy_engine and _prefers_easyocr_recognition(
            language_hint
        )
        recognizer = self._load_easyocr() if use_easyocr else None

        with self._lock:
            try:
                # Skip RapidOCR's narrow-dictionary recognition when EasyOCR
                # reads the lines afterwards.
                result = self._run_engine(image_input, recognize=recognizer is None)
            except Exception as exc:
                raise RuntimeError(f"RapidOCR inference failed: {exc}") from exc

            raw_boxes, texts, result_obj = _split_engine_result(result)
            if not raw_boxes:
                return "", "en", []

            if recognizer is not None:
                recognized = self._recognize_lines(recognizer, image_input, raw_boxes)
                if recognized is None or not any(text.strip() for text in recognized):
                    # Never lose the text because the second recognizer failed:
                    # fall back to RapidOCR's own recognition for this image.
                    try:
                        result = self._run_engine(image_input, recognize=True)
                    except Exception as exc:
                        raise RuntimeError(f"RapidOCR inference failed: {exc}") from exc
                    raw_boxes, texts, result_obj = _split_engine_result(result)
                    if not raw_boxes:
                        return "", "en", []
                else:
                    texts = recognized

        image_width, image_height = self._image_size(result_obj, image_input)
        regions = build_text_regions(raw_boxes, texts, image_width, image_height)
        full_text = " ".join(region["text"] for region in regions if region["text"]).strip()
        language = detect_language(full_text)
        return full_text, language, regions

    def extract_text(
        self, image_input: bytes | str | Path
    ) -> tuple[str, str, list[Any]]:
        """Backward-compatible wrapper returning boxes without paired text."""
        full_text, language, regions = self.extract_text_regions(image_input)
        boxes = [{k: v for k, v in region.items() if k != "text"} for region in regions]
        return full_text, language, boxes


_ocr_singleton: OCRAdapter | None = None


def get_ocr_adapter() -> OCRAdapter:
    global _ocr_singleton
    if _ocr_singleton is None:
        _ocr_singleton = OCRAdapter()
    return _ocr_singleton
