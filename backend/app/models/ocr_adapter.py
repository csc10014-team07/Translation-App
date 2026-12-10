"""OCR Adapter wrapping RapidOCR on CPU with Auto-Language Detection."""
from __future__ import annotations

import io
import logging
import tempfile
import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps

logger = logging.getLogger(__name__)

_MAX_OCR_DIM = 2200
_MIN_OCR_DIM_FOR_UPSCALE = 1000



def _bbox_from_points(points: Any) -> list[float]:
    """Return axis-aligned [x1,y1,x2,y2] from a 4-point polygon."""
    xs: list[float] = []
    ys: list[float] = []
    for pt in points or []:
        try:
            xs.append(float(pt[0]))
            ys.append(float(pt[1]))
        except Exception:
            continue
    if not xs or not ys:
        return [0.0, 0.0, 0.0, 0.0]
    return [min(xs), min(ys), max(xs), max(ys)]


def _normalize_text(text: str) -> str:
    return " ".join(str(text).replace("\u00a0", " ").split()).strip().lower()


def _normalize_text_key(text: str) -> str:
    """Normalization for dedupe: ignore spacing/punctuation differences from OCR noise."""
    norm = _normalize_text(text)
    # Keep letters/digits (unicode-aware) to merge variants like 'Ca phe ...' vs 'Caphe...'
    chars: list[str] = []
    for ch in norm:
        if ch.isalnum():
            chars.append(ch)
        # drop punctuation/spaces/symbols
    return "".join(chars)


def _is_same_text_for_dedupe(a: str, b: str) -> bool:
    na = _normalize_text(a)
    nb = _normalize_text(b)
    if na == nb:
        return True
    ka = _normalize_text_key(a)
    kb = _normalize_text_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    # Conservative fuzzy match for minor OCR char errors on same line/position.
    if abs(len(ka) - len(kb)) > max(2, len(max(ka, kb, key=len)) // 10):
        return False
    from difflib import SequenceMatcher

    return SequenceMatcher(None, ka, kb).ratio() >= 0.92


def _prepare_ocr_images(image_bytes: bytes) -> list[tuple[str, bytes, float, float]]:
    """Build deterministic OCR variants to improve recall on camera photos.

    Returns (name, png_bytes, scale_x_to_original, scale_y_to_original).
    Boxes from a variant must be multiplied by these scales to map back to the
    original image coordinates (which the mobile client uses for overlay).
    """
    variants: list[tuple[str, bytes, float, float]] = []
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            orig_w, orig_h = img.size
            if orig_w <= 0 or orig_h <= 0:
                return [("original", image_bytes, 1.0, 1.0)]

            def _emit(name: str, im: Image.Image) -> None:
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                vw, vh = im.size
                sx = orig_w / float(vw) if vw else 1.0
                sy = orig_h / float(vh) if vh else 1.0
                variants.append((name, buf.getvalue(), sx, sy))

            base = img.copy()
            max_dim = max(base.size)
            if max_dim > _MAX_OCR_DIM:
                scale = _MAX_OCR_DIM / float(max_dim)
                base = base.resize(
                    (max(1, int(base.size[0] * scale)), max(1, int(base.size[1] * scale))),
                    Image.LANCZOS,
                )
            _emit("base", base)

            min_dim = min(base.size)
            if min_dim < _MIN_OCR_DIM_FOR_UPSCALE:
                scale = min(2.0, _MIN_OCR_DIM_FOR_UPSCALE / float(max(1, min_dim)))
                up = base.resize(
                    (max(1, int(base.size[0] * scale)), max(1, int(base.size[1] * scale))),
                    Image.LANCZOS,
                )
                _emit("upscaled", up)
                base_for_enhance = up
            else:
                base_for_enhance = base

            gray = ImageOps.autocontrast(base_for_enhance.convert("L"))
            gray = ImageEnhance.Contrast(gray).enhance(1.6)
            gray = ImageEnhance.Sharpness(gray).enhance(1.8)
            _emit("enhanced_gray", gray.convert("RGB"))
    except Exception:
        return [("original", image_bytes, 1.0, 1.0)]

    # Deduplicate by bytes length+small checksum while preserving scale metadata.
    seen: set[tuple[int, int]] = set()
    uniq: list[tuple[str, bytes, float, float]] = []
    for name, data, sx, sy in variants:
        key = (len(data), sum(data[:64]) if data else 0)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((name, data, sx, sy))
    return uniq or [("original", image_bytes, 1.0, 1.0)]


def _sort_and_group_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort OCR items by reading order and group into visual lines."""
    if not items:
        return []

    enriched: list[dict[str, Any]] = []
    for it in items:
        text = str(it.get("text", "")).strip()
        if not text:
            continue
        box = it.get("box") or []
        x1, y1, x2, y2 = _bbox_from_points(box)
        enriched.append({
            "box": box,
            "text": text,
            "score": float(it.get("score", 0.0) or 0.0),
            "_x1": x1, "_y1": y1, "_x2": x2, "_y2": y2,
            "_h": max(1.0, y2 - y1), "_w": max(1.0, x2 - x1),
        })

    enriched.sort(key=lambda r: (r["_y1"], r["_x1"]))

    lines: list[list[dict[str, Any]]] = []
    for item in enriched:
        placed = False
        for line in lines:
            ly1 = min(r["_y1"] for r in line)
            ly2 = max(r["_y2"] for r in line)
            lh = max(1.0, ly2 - ly1)
            overlap = min(item["_y2"], ly2) - max(item["_y1"], ly1)
            thresh = min(item["_h"], lh) * 0.45
            if overlap >= thresh:
                line.append(item)
                placed = True
                break
        if not placed:
            lines.append([item])

    lines.sort(key=lambda line: min(r["_y1"] for r in line))
    ordered: list[dict[str, Any]] = []
    for line in lines:
        line.sort(key=lambda r: r["_x1"])
        for r in line:
            ordered.append({"box": r["box"], "text": r["text"], "score": r["score"]})
    return ordered


def _merge_ocr_items(item_groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Merge items from multiple OCR passes, deduping by normalized text+position."""
    merged: list[dict[str, Any]] = []
    for group in item_groups:
        for it in group:
            text = str(it.get("text", "")).strip()
            if not text:
                continue
            box = it.get("box") or []
            x1, y1, x2, y2 = _bbox_from_points(box)
            dup_idx = None
            for idx, existing in enumerate(merged):
                ex1, ey1, ex2, ey2 = _bbox_from_points(existing.get("box") or [])
                existing_text = str(existing.get("text", ""))
                same_text = _is_same_text_for_dedupe(existing_text, text)
                close_pos = (
                    abs(ex1 - x1) < 24 and abs(ey1 - y1) < 24
                    and abs(ex2 - x2) < 24 and abs(ey2 - y2) < 24
                )
                same_line = abs(ey1 - y1) < 18 and abs(ey2 - y2) < 18
                # If same position/line and one text contains the other (OCR split/merge noise), treat as duplicate.
                ka = _normalize_text_key(existing_text)
                kb = _normalize_text_key(text)
                containment_dup = bool(ka and kb and (ka in kb or kb in ka) and min(len(ka), len(kb)) >= 6)
                if (same_text and (close_pos or same_line)) or (containment_dup and (close_pos or same_line)):
                    dup_idx = idx
                    break
            if dup_idx is None:
                merged.append({"box": box, "text": text, "score": float(it.get("score", 0.0) or 0.0)})
            else:
                existing = merged[dup_idx]
                old_score = float(existing.get("score", 0.0) or 0.0)
                new_score = float(it.get("score", 0.0) or 0.0)
                old_text = str(existing.get("text", ""))
                # Prefer higher score; if scores close, prefer the more readable/spaced text.
                better = new_score > old_score + 0.01
                if not better and abs(new_score - old_score) <= 0.01:
                    old_spaces = old_text.count(" ")
                    new_spaces = text.count(" ")
                    old_clean = _normalize_text_key(old_text)
                    new_clean = _normalize_text_key(text)
                    better = (new_spaces > old_spaces) or (len(new_clean) > len(old_clean) and new_spaces >= old_spaces)
                if better:
                    merged[dup_idx] = {"box": box, "text": text, "score": new_score}
    return _sort_and_group_items(merged)


def detect_language(text: str) -> str:
    """Heuristic / frequency auto-language detector for Vietnamese, English, Chinese, Japanese."""
    if not text.strip():
        return "en"

    # Vietnamese specific diacritic characters
    vi_chars = set("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ")
    lower = text.lower()
    if any(c in vi_chars for c in lower):
        return "vi"

    # Japanese Hiragana / Katakana
    for char in text:
        cp = ord(char)
        if (0x3040 <= cp <= 0x309F) or (0x30A0 <= cp <= 0x30FF):
            return "ja"

    # Chinese CJK Unified Ideographs
    for char in text:
        cp = ord(char)
        if 0x4E00 <= cp <= 0x9FFF:
            return "zh"

    return "en"


class OCRAdapter:
    """Two-Stage OCR adapter using RapidOCR on CPU."""

    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """Load RapidOCR engine."""
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
                logger.info("Loading RapidOCR on CPU (ONNX Runtime, 0MB VRAM)...")
                self._engine = RapidOCR()
                logger.info("RapidOCR ready.")
            except ImportError:
                logger.error("rapidocr-onnxruntime is not installed.")
                self._engine = None

    def _run_engine(self, image_bytes: bytes) -> list[dict[str, Any]]:
        """Run RapidOCR on image bytes and return normalized item dicts."""
        temp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False, mode="wb") as tmp:
                tmp.write(image_bytes)
                temp_path = tmp.name

            with self._lock:
                raw = self._engine(temp_path)

            result = raw
            if isinstance(raw, tuple) and len(raw) >= 1:
                result = raw[0]
            if not result:
                return []

            items: list[dict[str, Any]] = []
            for row in result:
                try:
                    if isinstance(row, dict):
                        box = row.get("box") or row.get("boxes") or row.get("points") or []
                        text = str(row.get("text") or row.get("txt") or "").strip()
                        score = float(row.get("score") or row.get("confidence") or 0.0)
                    else:
                        # Expected: [box_points, text, score]
                        box = row[0] if len(row) > 0 else []
                        text = str(row[1]).strip() if len(row) > 1 else ""
                        score = float(row[2]) if len(row) > 2 else 0.0
                except Exception:
                    continue
                if not text:
                    continue
                items.append({"box": box, "text": text, "score": score})
            return items
        finally:
            if temp_path:
                Path(temp_path).unlink(missing_ok=True)

    def extract_text(
        self, image_input: bytes | str | Path
    ) -> tuple[str, str, list[Any], list[dict[str, Any]]]:
        """
        Extract text and detect language from an image.

        Returns:
            Tuple of (extracted_text, detected_language, bounding_boxes, items)
            where items is a list of {"box": points, "text": str, "score": float}
            sorted into reading order.
        """
        self.load()
        if self._engine is None:
            raise RuntimeError(
                "RapidOCR engine is not available. Please verify rapidocr-onnxruntime is installed."
            )

        # Load bytes once for multi-pass preprocessing.
        if isinstance(image_input, (bytes, bytearray)):
            image_bytes = bytes(image_input)
        else:
            image_bytes = Path(image_input).read_bytes()

        variants = _prepare_ocr_images(image_bytes)

        all_groups: list[list[dict[str, Any]]] = []
        for variant_name, variant_bytes, sx, sy in variants:
            try:
                items = self._run_engine(variant_bytes)
            except Exception as exc:
                logger.warning("OCR pass '%s' failed: %s", variant_name, exc)
                continue
            if not items:
                continue
            # Map boxes back to original-image coordinates for consistent overlay.
            if sx != 1.0 or sy != 1.0:
                scaled_items: list[dict[str, Any]] = []
                for it in items:
                    box = it.get("box") or []
                    scaled_box = []
                    for pt in box:
                        try:
                            scaled_box.append([float(pt[0]) * sx, float(pt[1]) * sy])
                        except Exception:
                            scaled_box.append(pt)
                    scaled_items.append({**it, "box": scaled_box})
                items = scaled_items
            logger.info("OCR pass '%s' found %d text regions", variant_name, len(items))
            all_groups.append(items)

        merged = _merge_ocr_items(all_groups)
        if not merged:
            return "", "en", [], []

        boxes = [it["box"] for it in merged]
        # Join with newlines to preserve structure (menus, signs, multi-line).
        full_text = "\n".join(it["text"] for it in merged).strip()
        lang = detect_language(full_text)
        return full_text, lang, boxes, merged


_ocr_singleton: OCRAdapter | None = None


def get_ocr_adapter() -> OCRAdapter:
    global _ocr_singleton
    if _ocr_singleton is None:
        _ocr_singleton = OCRAdapter()
    return _ocr_singleton
