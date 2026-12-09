"""OCR Adapter: PP-OCRv6 (medium) detection, VietOCR for Vietnamese lines.

RapidOCR converts the PaddleOCR PP-OCRv6 models to ONNX and runs them through
ONNX Runtime on the CPU, so OCR never consumes GPU VRAM. Detection is always
PP-OCRv6 medium.

Recognition is routed by language. The PP-OCRv6 vocabulary is embedded in the
ONNX model and holds only 23 of the 67 Vietnamese letters: every
``hỏi``/``ngã``/``nặng`` form is missing, along with many circumflex and hook
forms (``ế``, ``ộ``, ``ữ``, ``ờ``), so Vietnamese lines lose marks and even whole
letters (``người`` -> ``ngưi``). When the caller states the source is Vietnamese,
the PP-OCRv6 boxes are read by VietOCR's ``vgg_transformer`` instead, whose
dictionary covers all 67 letters. Every other language keeps PP-OCRv6
recognition, which reads Latin, Chinese and Japanese with one model.

Detection boxes that the detector split across one line are merged before
reading, for every language: on small images the detector upscales and returns
overlapping chunks, which otherwise repeat words or cut numbers in half. See
``app/models/ocr_boxes.py``.

VietOCR is optional: when the package or its weights are missing, the adapter
logs once and keeps PP-OCRv6 text for Vietnamese too. ``TranslationAdapter.
restore_vietnamese_diacritics`` then repairs the spelling from context before
translation; see ``app/api/routes/ocr.py``.

Known limitation: the VietOCR path does not apply the PP-OCRv6 angle classifier,
so a line rendered upside down in the photo is read as-is.
"""
from __future__ import annotations

import io
import logging
import threading
import unicodedata
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.models.ocr_boxes import (
    group_same_line_boxes,
    merge_same_line_boxes,
    union_quad,
)

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
# PP-OCRv6 ships with 0.5/0.3 detection thresholds. A handheld photo often
# carries small or low-contrast print right below that bar: with the defaults a
# 12 px page produced no box at all and only 1 of 8 lines at 14 px, while a
# photo without text still produced none after lowering them.
_DETECTION_BOX_THRESHOLD = 0.3
_DETECTION_THRESHOLD = 0.2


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
    """PP-OCRv6 medium detection, with VietOCR reading Vietnamese lines."""

    def __init__(self, vietnamese_recognizer: Any = None) -> None:
        self._engine: Any = None
        self._legacy_engine: bool = False
        self._lock = threading.Lock()
        self._vietnamese_recognizer = vietnamese_recognizer
        self._vietnamese_disabled: bool = not settings.VIETOCR_ENABLED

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
                "Det.box_thresh": _DETECTION_BOX_THRESHOLD,
                "Det.thresh": _DETECTION_THRESHOLD,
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
        """Load the RapidOCR engine (lazy models on first inference).

        VietOCR is loaded on the first Vietnamese request instead, so an
        installation that never sees Vietnamese does not pay for importing
        torch or loading its 145 MiB of weights.
        """
        if self._engine is None:
            try:
                self._engine = self._create_engine()
                logger.info("RapidOCR ready.")
            except ImportError:
                logger.error("rapidocr is not installed.")
                self._engine = None

    def _vietnamese_predictor(self) -> Any:
        """Return the VietOCR predictor, or ``None`` when it cannot be used.

        Resolved once: a missing package or weights file disables the Vietnamese
        recognizer for the process instead of retrying on every request.
        """
        if self._vietnamese_disabled:
            return None
        if self._vietnamese_recognizer is None:
            from app.models.vietnamese_ocr_adapter import get_vietnamese_ocr_adapter

            self._vietnamese_recognizer = get_vietnamese_ocr_adapter()
        predictor = self._vietnamese_recognizer.load()
        if predictor is None:
            self._vietnamese_disabled = True
        return predictor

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

    def _run_engine(self, image_input: bytes | str | Path, *, use_rec: bool = True) -> Any:
        """Run RapidOCR on one image with detection, angle classification and recognition.

        ``use_rec=False`` stops after detection, which is what the Vietnamese path
        needs: the boxes come from PP-OCRv6, the text from VietOCR. The legacy
        engine cannot skip recognition, so it always runs in full.
        """
        if self._legacy_engine:
            return self._engine(image_input)
        return self._engine(
            image_input,
            use_det=True,
            use_cls=True,
            use_rec=use_rec,
        )

    def extract_text_regions(
        self, image_input: bytes | str | Path, language_hint: str | None = None
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Extract text and per-line regions from an image.

        Args:
            image_input: Image bytes or a path.
            language_hint: Source language chosen by the caller. ``vi`` routes
                recognition to VietOCR (PP-OCRv6 still finds the boxes); any
                other value, or ``None``, keeps PP-OCRv6 recognition.

        Returns:
            Tuple of (full_text, detected_language, regions). Each region holds
            the recognized ``text`` plus its four-corner box and bounds.
        """
        self.load()
        if self._engine is None:
            raise RuntimeError(
                "RapidOCR engine is not available. Please verify rapidocr is installed."
            )

        wants_vietnamese = (language_hint or "").strip().lower().startswith("vi")
        use_vietnamese = wants_vietnamese and self._vietnamese_predictor() is not None

        with self._lock:
            try:
                result = self._run_engine(image_input, use_rec=not use_vietnamese)
            except Exception as exc:
                raise RuntimeError(f"RapidOCR inference failed: {exc}") from exc
            raw_boxes, texts, result_obj = _split_engine_result(result)

        if not raw_boxes:
            return "", "en", []

        image_width, image_height = self._image_size(result_obj, image_input)
        if use_vietnamese:
            merged_boxes, vietnamese_texts = self._read_vietnamese_lines(
                image_input, raw_boxes
            )
            if vietnamese_texts is not None:
                raw_boxes, texts = merged_boxes, vietnamese_texts
                language = "vi"
            else:
                # VietOCR gave up mid-request; fall back to PP-OCRv6 text.
                raw_boxes, texts, language = self._recognize_with_ppocrv6(
                    image_input, raw_boxes
                )
        else:
            # Every language gets the same repair for lines the detector split.
            raw_boxes, texts = self._merge_split_lines(image_input, raw_boxes, texts)
            language = ""

        texts = [normalize_ocr_text(text) for text in texts]
        regions = build_text_regions(raw_boxes, texts, image_width, image_height)
        full_text = " ".join(region["text"] for region in regions if region["text"]).strip()
        return full_text, language or detect_language(full_text), regions

    def _recognize_with_ppocrv6(
        self, image_input: bytes | str | Path, raw_boxes: list[Any]
    ) -> tuple[list[Any], list[str], str]:
        """Read detections again with PP-OCRv6 recognition (degraded path)."""
        with self._lock:
            try:
                result = self._run_engine(image_input)
            except Exception as exc:
                raise RuntimeError(f"RapidOCR inference failed: {exc}") from exc
            boxes, texts, _ = _split_engine_result(result)
        # Detection is deterministic, so keep the original boxes when the rerun
        # finds nothing new; only the text is needed here.
        return (boxes or raw_boxes), texts, ""

    def _read_vietnamese_lines(
        self, image_input: bytes | str | Path, raw_boxes: list[Any]
    ) -> tuple[list[Any], list[str] | None]:
        """Read every detected line with VietOCR, merging split line boxes."""
        recognizer = self._vietnamese_recognizer
        if recognizer is None:
            return raw_boxes, None
        merged_boxes = merge_same_line_boxes(raw_boxes)
        texts = recognizer.recognize(image_input, merged_boxes)
        if texts is None:
            self._vietnamese_disabled = True
            return raw_boxes, None
        return merged_boxes, texts

    def _merge_split_lines(
        self, image_input: bytes | str | Path, raw_boxes: list[Any], texts: list[str]
    ) -> tuple[list[Any], list[str]]:
        """Merge boxes the detector split and re-read each merged line once.

        PP-OCRv6 reads every detected box on its own, so a line split into
        overlapping chunks repeats the shared words ("No smoking i" + "inside
        the") or cuts a number in half ("8:00 - 2" + "22:00"). The merged crop is
        read back through the engine's own crop/recognize steps, so the
        preprocessing matches a normal run. Any failure keeps the original
        boxes and text rather than losing the line.
        """
        groups = group_same_line_boxes(raw_boxes)
        # A box that cannot be parsed is dropped from every group; leave the
        # output untouched rather than silently losing that line.
        if sum(len(group) for group in groups) != len(raw_boxes):
            return raw_boxes, texts
        split = [group for group in groups if len(group) > 1]
        if not split or self._legacy_engine or self._engine is None:
            return raw_boxes, texts

        quads = [union_quad(raw_boxes, group) for group in split]
        if any(quad is None for quad in quads):
            return raw_boxes, texts

        try:
            import numpy as np

            engine = self._engine
            crops = engine.crop_text_regions(
                engine.load_img(image_input), np.array(quads, dtype=np.float32)
            )
            if getattr(engine, "use_cls", False):
                crops, _ = engine.cls_and_rotate(crops)
            reread = list(engine.recognize_txt(crops).txts or [])
        except Exception as exc:  # noqa: BLE001 - the raw detections are still usable
            logger.warning("Could not re-read merged OCR lines: %s", exc)
            return raw_boxes, texts

        if len(reread) != len(split):
            logger.warning(
                "Merged OCR re-read returned %d lines for %d crops", len(reread), len(split)
            )
            return raw_boxes, texts

        merged_boxes: list[Any] = []
        merged_texts: list[str] = []
        split_index = 0
        for group in groups:
            if len(group) == 1:
                index = group[0]
                merged_boxes.append(raw_boxes[index])
                merged_texts.append(texts[index] if index < len(texts) else "")
                continue
            merged_boxes.append(quads[split_index])
            merged_texts.append(reread[split_index])
            split_index += 1
        return merged_boxes, merged_texts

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
