"""OCR Adapter: PP-OCRv6 (medium) detection + recognition on ONNX Runtime.

RapidOCR converts the PaddleOCR PP-OCRv6 models to ONNX and runs them through
ONNX Runtime on the CPU, so OCR never consumes GPU VRAM. A single multilingual
recognizer reads every supported script: Latin (including Vietnamese), Chinese
and Japanese.

The PP-OCRv6 vocabulary is embedded in the ONNX model and holds only 23 of the
67 Vietnamese letters: every ``hỏi``/``ngã``/``nặng`` form is missing, along
with many circumflex and hook forms (``ế``, ``ộ``, ``ữ``, ``ờ``). Recognition
therefore loses marks and can even drop the accented letter itself
(``người`` -> ``ngưi``). ``TranslationAdapter.restore_vietnamese_diacritics``
repairs the spelling from context before translation; see
``app/api/routes/ocr.py``.
"""
from __future__ import annotations

import io
import logging
import threading
import unicodedata
from pathlib import Path
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def normalize_ocr_text(value: Any) -> str:
    """Normalize recognized text to NFC so composed Vietnamese letters stay one codepoint."""
    return unicodedata.normalize("NFC", str(value)).strip()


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
    """PP-OCRv6 medium detection and recognition on CPU."""

    def __init__(self) -> None:
        self._engine: Any = None
        self._legacy_engine: bool = False
        self._lock = threading.Lock()

    def _create_engine(self) -> Any:
        """Create a RapidOCR engine with the PP-OCRv6 medium det/rec models."""
        model_root = _resolve_model_root_dir(settings.RAPIDOCR_MODEL_DIR)
        try:
            model_root.mkdir(parents=True, exist_ok=True)
            from rapidocr import EngineType, ModelType, OCRVersion, RapidOCR

            params = {
                "Global.model_root_dir": str(model_root),
                "Global.log_level": "warning",
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Det.model_type": ModelType.MEDIUM,
                "Det.ocr_version": OCRVersion.PPOCRV6,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.model_type": ModelType.MEDIUM,
                "Rec.ocr_version": OCRVersion.PPOCRV6,
            }
            logger.info(
                "Loading RapidOCR PP-OCRv6 medium (ONNX Runtime, CPU, 0MB VRAM) from %s...",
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

    def _image_size(self, result: Any, image_input: bytes | str | Path) -> tuple[int, int]:
        image = getattr(result, "img", None)
        shape = getattr(image, "shape", None)
        if shape is not None and len(shape) >= 2:
            return int(shape[1]), int(shape[0])

        try:
            from PIL import Image

            if isinstance(image_input, (bytes, bytearray)):
                with Image.open(io.BytesIO(image_input)) as pil_img:
                    return pil_img.size
            if isinstance(image_input, (str, Path)):
                with Image.open(image_input) as pil_img:
                    return pil_img.size
        except Exception:
            logger.debug("Could not resolve image size for OCR output", exc_info=True)
        return 0, 0

    def _run_engine(self, image_input: bytes | str | Path) -> Any:
        """Run RapidOCR on one image with detection, angle classification and recognition."""
        if self._legacy_engine:
            return self._engine(image_input)
        return self._engine(
            image_input,
            use_det=True,
            use_cls=True,
            use_rec=True,
        )

    def extract_text_regions(
        self, image_input: bytes | str | Path, language_hint: str | None = None
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Extract text and per-line regions from an image.

        Args:
            image_input: Image bytes or a path.
            language_hint: Kept for API compatibility. The PP-OCRv6 recognizer
                is multilingual, so one model reads every supported script.

        Returns:
            Tuple of (full_text, detected_language, regions). Each region holds
            the recognized ``text`` plus its four-corner box and bounds.
        """
        del language_hint
        self.load()
        if self._engine is None:
            raise RuntimeError(
                "RapidOCR engine is not available. Please verify rapidocr is installed."
            )

        with self._lock:
            try:
                result = self._run_engine(image_input)
            except Exception as exc:
                raise RuntimeError(f"RapidOCR inference failed: {exc}") from exc
            raw_boxes, texts, result_obj = _split_engine_result(result)

        if not raw_boxes:
            return "", "en", []

        texts = [normalize_ocr_text(text) for text in texts]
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
