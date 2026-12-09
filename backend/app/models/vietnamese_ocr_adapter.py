"""Vietnamese line recognition with VietOCR (``vgg_transformer``) on CPU.

PP-OCRv6's multilingual vocabulary holds only 23 of the 67 Vietnamese letters, so
its recognizer cannot read tone marks. Vietnamese images therefore keep
PP-OCRv6 **detection** (the boxes come from the same detector) and let VietOCR
read each detected line: its dictionary is the full Vietnamese alphabet and its
output is already NFC.

Other languages keep PP-OCRv6 recognition. VietOCR runs on the CPU next to the
PP-OCRv6 ONNX session, so OCR still costs 0 MB of VRAM.

``vietocr`` and its ``torch`` dependency are optional at import time: when the
package or the weights are missing, ``VietnameseOCRAdapter.load`` returns
``None`` and the caller keeps PP-OCRv6 text for every language.
"""
from __future__ import annotations

import io
import logging
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.models.vietocr_vocab import VIETOCR_VOCAB

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_WEIGHTS_FILENAME = "vgg_transformer.pth"
_IMAGE_HEIGHT = 32
_IMAGE_MIN_WIDTH = 32
_IMAGE_MAX_WIDTH = 512
# Detection boxes hug the glyphs; a small margin keeps accents from being cut.
_CROP_PADDING_RATIO = 0.06
_MIN_CROP_SIDE = 4
# Two boxes belong to the same line when their vertical overlap covers at least
# this share of the shorter box. Splits caused by detector upscaling overlap far
# more than half; separate lines sitting close together overlap far less.
_SAME_LINE_OVERLAP_RATIO = 0.5


def resolve_vietocr_weights(configured_dir: str) -> Path:
    """Resolve the weights file, anchoring a relative dir to the repository root.

    Mirrors the RapidOCR model-directory rule: an existing path relative to the
    current working directory wins, so custom deployments keep working, otherwise
    the repository root is used no matter where uvicorn was started from.
    """
    configured = Path(configured_dir).expanduser()
    if configured.is_absolute():
        return configured / _WEIGHTS_FILENAME
    from_cwd = (Path.cwd() / configured).resolve()
    if from_cwd.exists():
        return from_cwd / _WEIGHTS_FILENAME
    return (_PROJECT_ROOT / configured).resolve() / _WEIGHTS_FILENAME


def build_vietocr_config(weights_path: str) -> dict[str, Any]:
    """Return the exact architecture of the released ``vgg_transformer`` weights.

    Built in code because the upstream config host (``vocr.vn``) is not a
    reliable runtime dependency and a mismatched config would silently scramble
    the character mapping.
    """
    return {
        "vocab": VIETOCR_VOCAB,
        "device": "cpu",
        "seq_modeling": "transformer",
        "transformer": {
            "d_model": 256,
            "nhead": 8,
            "num_encoder_layers": 6,
            "num_decoder_layers": 6,
            "dim_feedforward": 2048,
            "max_seq_length": 1024,
            "pos_dropout": 0.1,
            "trans_dropout": 0.1,
        },
        "backbone": "vgg19_bn",
        "cnn": {
            "pretrained": False,
            "ss": [[2, 2], [2, 2], [2, 1], [2, 1], [1, 1]],
            "ks": [[2, 2], [2, 2], [2, 1], [2, 1], [1, 1]],
            "hidden": 256,
        },
        "dataset": {
            "image_height": _IMAGE_HEIGHT,
            "image_min_width": _IMAGE_MIN_WIDTH,
            "image_max_width": _IMAGE_MAX_WIDTH,
        },
        "predictor": {"beamsearch": False},
        "weights": weights_path,
        "quiet": True,
    }


def _decode_image(image: Any) -> Any:
    """Return the image as an RGB numpy array (bytes, path, PIL image or array)."""
    import numpy as np
    from PIL import Image, ImageOps

    if isinstance(image, (bytes, bytearray)):
        with Image.open(io.BytesIO(image)) as source:
            return np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
    if isinstance(image, (str, Path)):
        with Image.open(image) as source:
            return np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
    if isinstance(image, Image.Image):
        return np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    return np.asarray(image, dtype=np.uint8)


def _box_rect(points: Any) -> tuple[float, float, float, float] | None:
    """Return the axis-aligned bounds of one four-corner box."""
    try:
        quad = [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError):
        return None
    if len(quad) != 4:
        return None
    xs = [p[0] for p in quad]
    ys = [p[1] for p in quad]
    return min(xs), min(ys), max(xs), max(ys)


def merge_same_line_boxes(boxes: Sequence[Any]) -> list[list[list[float]]]:
    """Union detection boxes that share a line and overlap horizontally.

    PP-OCRv6 detection can split one line into several overlapping chunks when
    the uploaded image is small enough to be upscaled inside the detector
    (short side under ~736 px). Reading each chunk would repeat the overlapping
    words ("Quán cà p" + "phê s" + "sữa đá"), so overlapping boxes on the same
    line are merged into one line box before recognition. Boxes on different
    lines, or side by side without overlap, are left untouched.
    """
    rects = [rect for rect in (_box_rect(box) for box in boxes) if rect is not None]
    if len(rects) < 2:
        return _as_quads(rects)

    merged = True
    while merged:
        merged = False
        result: list[tuple[float, float, float, float]] = []
        for rect in rects:
            for index, kept in enumerate(result):
                if _boxes_join(kept, rect):
                    result[index] = (
                        min(kept[0], rect[0]),
                        min(kept[1], rect[1]),
                        max(kept[2], rect[2]),
                        max(kept[3], rect[3]),
                    )
                    merged = True
                    break
            else:
                result.append(rect)
        rects = result
    return _as_quads(rects)


def _as_quads(rects: Sequence[tuple[float, float, float, float]]) -> list[list[list[float]]]:
    """Convert rectangles to the top-left/top-right/bottom-right/bottom-left order."""
    return [
        [[left, top], [right, top], [right, bottom], [left, bottom]]
        for left, top, right, bottom in rects
    ]


def _same_line(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    """True when the boxes sit on one text line, judged by vertical overlap."""
    overlap = min(first[3], second[3]) - max(first[1], second[1])
    if overlap <= 0:
        return False
    shortest = min(first[3] - first[1], second[3] - second[1])
    return shortest > 0 and overlap / shortest >= _SAME_LINE_OVERLAP_RATIO


def _boxes_join(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    """True when two boxes are one line split apart, i.e. they share pixels in x."""
    if not _same_line(first, second):
        return False
    horizontal_overlap = min(first[2], second[2]) - max(first[0], second[0])
    return horizontal_overlap > 0


def _crop_quad(rgb: Any, points: Sequence[Sequence[float]]) -> Any:
    """Straighten one detected quadrilateral into an upright line crop."""
    import cv2
    import numpy as np

    try:
        quad = np.array(points, dtype=np.float32)
    except (TypeError, ValueError):
        return None
    if quad.shape != (4, 2):
        return None

    center = quad.mean(axis=0)
    quad = (quad - center) * (1 + _CROP_PADDING_RATIO) + center
    width = int(
        max(np.linalg.norm(quad[0] - quad[1]), np.linalg.norm(quad[2] - quad[3]))
    )
    height = int(
        max(np.linalg.norm(quad[0] - quad[3]), np.linalg.norm(quad[1] - quad[2]))
    )
    if width < _MIN_CROP_SIDE or height < _MIN_CROP_SIDE:
        return None

    target = np.float32(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]
    )
    matrix = cv2.getPerspectiveTransform(quad, target)
    return cv2.warpPerspective(
        rgb, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE
    )


class VietnameseOCRAdapter:
    """Read Vietnamese text lines with VietOCR, one crop per detected box."""

    def __init__(self, weights_path: str | Path | None = None) -> None:
        self._weights_path = (
            Path(weights_path)
            if weights_path is not None
            else resolve_vietocr_weights(settings.VIETOCR_MODEL_DIR)
        )
        self._predictor: Any = None
        self._unavailable = False
        self._load_lock = threading.Lock()
        self._predict_lock = threading.Lock()

    @property
    def weights_path(self) -> Path:
        """Path of the ``vgg_transformer`` weights this adapter will load."""
        return self._weights_path

    def is_available(self) -> bool:
        """True when the weights are on disk and loading has not failed."""
        return self._weights_path.is_file() and not self._unavailable

    def load(self) -> Any:
        """Load VietOCR once; return ``None`` when it cannot be used."""
        if self._predictor is not None:
            return self._predictor
        if self._unavailable:
            return None
        with self._load_lock:
            if self._predictor is not None:
                return self._predictor
            if not self._weights_path.is_file():
                logger.warning(
                    "VietOCR weights not found at %s; Vietnamese lines keep "
                    "PP-OCRv6 text (tone marks lost). Run download_models.py.",
                    self._weights_path,
                )
                self._unavailable = True
                return None
            try:
                from vietocr.tool.config import Cfg
                from vietocr.tool.predictor import Predictor
            except ImportError:
                logger.warning(
                    "vietocr is not installed; Vietnamese lines keep PP-OCRv6 text."
                )
                self._unavailable = True
                return None
            try:
                self._predictor = Predictor(
                    Cfg(build_vietocr_config(str(self._weights_path)))
                )
            except Exception as exc:  # noqa: BLE001 - OCR must survive a bad model
                logger.warning("Could not load VietOCR: %s", exc)
                self._unavailable = True
                return None
            logger.info("VietOCR vgg_transformer ready (CPU, 0MB VRAM).")
            return self._predictor

    def recognize(self, image: Any, boxes: Sequence[Any]) -> list[str] | None:
        """Read every box of ``image``, in order, one string per box.

        Returns ``None`` when the recognizer is unusable, so the caller can fall
        back to PP-OCRv6 instead of losing the text. A box that cannot be cropped
        keeps its slot as an empty string.
        """
        predictor = self.load()
        if predictor is None or not boxes:
            return None
        try:
            from PIL import Image

            pixels = _decode_image(image)
        except Exception as exc:  # noqa: BLE001
            logger.warning("VietOCR could not decode the image: %s", exc)
            return None

        texts: list[str] = []
        try:
            for box in boxes:
                crop = _crop_quad(pixels, box)
                if crop is None:
                    texts.append("")
                    continue
                with self._predict_lock:
                    value = predictor.predict(Image.fromarray(crop))
                texts.append(str(value).strip())
        except Exception as exc:  # noqa: BLE001 - keep the lines read so far
            logger.warning("VietOCR recognition failed: %s", exc)
            return None
        return texts


_adapter: VietnameseOCRAdapter | None = None
_adapter_lock = threading.Lock()


def get_vietnamese_ocr_adapter() -> VietnameseOCRAdapter:
    """Return the process-wide VietOCR adapter."""
    global _adapter
    if _adapter is None:
        with _adapter_lock:
            if _adapter is None:
                _adapter = VietnameseOCRAdapter()
    return _adapter
