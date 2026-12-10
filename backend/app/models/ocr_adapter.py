"""OCR Adapter wrapping RapidOCR on CPU with Auto-Language Detection."""
from __future__ import annotations

import io
import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps

logger = logging.getLogger(__name__)

_MAX_OCR_DIM = 2200
_MIN_OCR_DIM_FOR_UPSCALE = 1000
_DEFAULT_OCR_ENGINE = "rapidocr"
_SUPPORTED_OCR_ENGINES = {"rapidocr", "paddleocr"}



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


def _restore_ascii_spacing(text: str) -> str:
    """Conservative spacing fix for OCR outputs that lose spaces (Latin/digits only).

    Only applies when the text looks like ASCII-heavy content with missing spaces
    around digit/letter boundaries. This avoids touching Vietnamese/other scripts.
    """
    s = str(text).strip()
    if not s or any(ch.isspace() for ch in s):
        return s
    # Only handle ASCII-heavy strings (menus/prices/codes). Skip accented/non-latin text.
    if any(ord(ch) > 127 for ch in s):
        return s
    if not re.search(r"[A-Za-z]", s) or not re.search(r"\d", s):
        return s

    # Insert spaces at letter<->digit boundaries: "da35000VND" -> "da 35000 VND"
    s2 = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", s)
    s2 = re.sub(r"(?<=\d)(?=[A-Za-z])", " ", s2)
    # Separate common currency/unit tokens glued to numbers/words.
    s2 = re.sub(r"(?<=\d)(?=(VND|USD|EUR|K|KG|G|ML|L)\b)", " ", s2, flags=re.IGNORECASE)
    # Collapse accidental duplicate spaces (should be none, but safe).
    s2 = " ".join(s2.split())
    return s2


def _postprocess_item_text(text: str) -> str:
    s = str(text).strip()
    if not s:
        return s
    s = _restore_ascii_spacing(s)
    return s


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
    """Two-Stage OCR adapter using RapidOCR (default) or PaddleOCR on CPU."""

    def __init__(
        self,
        engine: str = _DEFAULT_OCR_ENGINE,
        paddle_lang: str = "en",
        paddle_enable_mkldnn: bool = False,
        auto_fallback: bool = True,
        fallback_min_items: int = 2,
        fallback_min_chars: int = 12,
    ) -> None:
        self.engine = (engine or _DEFAULT_OCR_ENGINE).strip().lower()
        if self.engine not in _SUPPORTED_OCR_ENGINES:
            logger.warning("Unsupported OCR_ENGINE=%r, falling back to %s", engine, _DEFAULT_OCR_ENGINE)
            self.engine = _DEFAULT_OCR_ENGINE
        self.paddle_lang = paddle_lang or "en"
        self.paddle_enable_mkldnn = bool(paddle_enable_mkldnn)
        self.auto_fallback = bool(auto_fallback)
        self.fallback_min_items = max(1, int(fallback_min_items))
        self.fallback_min_chars = max(1, int(fallback_min_chars))
        self._engine = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """Load configured OCR engine."""
        if self._engine is not None:
            return

        if self.engine == "paddleocr":
            try:
                # PaddleOCR 3.x may try oneDNN/MKLDNN paths that fail on some Windows CPUs.
                # Default is disabled; can be re-enabled via config.
                os.environ.setdefault("FLAGS_use_mkldnn", "1" if self.paddle_enable_mkldnn else "0")
                from paddleocr import PaddleOCR

                logger.info(
                    "Loading PaddleOCR on CPU (lang=%s, mkldnn=%s)...",
                    self.paddle_lang,
                    self.paddle_enable_mkldnn,
                )
                # Speed-focused defaults for this app: OCR boxes/text only.
                # Disable document preprocessor/orientation/unwarping/textline orientation
                # (these add significant latency on screenshots/photos with simple layout).
                paddle_kwargs: dict[str, Any] = {
                    "lang": self.paddle_lang,
                    "device": "cpu",
                    "enable_mkldnn": self.paddle_enable_mkldnn,
                    "use_doc_orientation_classify": False,
                    "use_doc_unwarping": False,
                    "use_textline_orientation": False,
                }
                # Remove unsupported args for compatibility across PaddleOCR versions.
                while True:
                    try:
                        self._engine = PaddleOCR(**paddle_kwargs)
                        break
                    except TypeError as te:
                        msg = str(te)
                        removed = False
                        for key in list(paddle_kwargs.keys()):
                            if key != "lang" and f"'{key}'" in msg:
                                paddle_kwargs.pop(key, None)
                                removed = True
                        if not removed:
                            # Last resort: minimal constructor.
                            self._engine = PaddleOCR(lang=self.paddle_lang)
                            break
                logger.info("PaddleOCR ready.")
                return
            except Exception as exc:
                logger.error("Failed to load PaddleOCR engine: %s", exc)
                self._engine = None
                return

        try:
            from rapidocr_onnxruntime import RapidOCR
            logger.info("Loading RapidOCR on CPU (ONNX Runtime, 0MB VRAM)...")
            self._engine = RapidOCR()
            logger.info("RapidOCR ready.")
        except ImportError:
            logger.error("rapidocr-onnxruntime is not installed.")
            self._engine = None

    def _parse_rapidocr_result(self, raw: Any) -> list[dict[str, Any]]:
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

    def _parse_paddle_result(self, raw: Any) -> list[dict[str, Any]]:
        """Parse PaddleOCR 3.x predict() output into normalized items."""
        items: list[dict[str, Any]] = []
        if raw is None:
            return items

        # PaddleOCR 3.x typically returns a list of Result objects (dict-like via .res)
        records = raw if isinstance(raw, list) else [raw]
        for rec in records:
            data: Any = rec
            if hasattr(rec, "res"):
                data = rec.res
            elif not isinstance(rec, dict):
                data = getattr(rec, "__dict__", {})

            texts = scores = polys = None
            if isinstance(data, dict):
                texts = data.get("rec_texts") or data.get("rec_text") or data.get("text")
                scores = data.get("rec_scores") or data.get("rec_score") or data.get("score")
                polys = data.get("dt_polys") or data.get("rec_polys") or data.get("boxes") or data.get("box")

            # Some variants may expose top-level lists directly
            if texts is None and isinstance(rec, dict):
                texts = rec.get("rec_texts")
                scores = rec.get("rec_scores")
                polys = rec.get("dt_polys")

            if texts is None:
                # Try to parse legacy OCRResult-like structures
                if isinstance(data, list):
                    for row in data:
                        if isinstance(row, (list, tuple)) and len(row) >= 2:
                            box = row[0]
                            txt = str(row[1]).strip()
                            sc = float(row[2]) if len(row) > 2 and row[2] is not None else 0.0
                            if txt:
                                items.append({"box": box, "text": txt, "score": sc})
                continue

            # Normalize single-string outputs
            if isinstance(texts, str):
                texts = [texts]
            if not isinstance(texts, (list, tuple)):
                continue

            # Normalize polys/scores to per-text lists
            if polys is None:
                polys = [[] for _ in texts]
            if scores is None:
                scores = [0.0 for _ in texts]
            if isinstance(scores, (int, float)):
                scores = [scores for _ in texts]

            for i, txt_raw in enumerate(texts):
                txt = str(txt_raw or "").strip()
                if not txt:
                    continue
                box = []
                if i < len(polys):
                    box = polys[i]
                # Convert numpy arrays to plain lists for JSON/overlay
                if hasattr(box, "tolist"):
                    try:
                        box = box.tolist()
                    except Exception:
                        pass
                sc = 0.0
                if i < len(scores):
                    try:
                        sc = float(scores[i])
                    except Exception:
                        sc = 0.0
                items.append({"box": box, "text": txt, "score": sc})
        return items

    def _run_engine(self, image_bytes: bytes) -> list[dict[str, Any]]:
        """Run configured OCR engine on image bytes and return normalized item dicts."""
        temp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False, mode="wb") as tmp:
                tmp.write(image_bytes)
                temp_path = tmp.name

            with self._lock:
                if self.engine == "paddleocr":
                    raw = self._engine.predict(temp_path)
                else:
                    raw = self._engine(temp_path)

            if self.engine == "paddleocr":
                return self._parse_paddle_result(raw)
            return self._parse_rapidocr_result(raw)
        finally:
            if temp_path:
                Path(temp_path).unlink(missing_ok=True)

    def _score_result(self, items: list[dict[str, Any]], text: str) -> tuple[int, int, int]:
        compact_chars = len(_normalize_text_key(text))
        # Score favors more regions and more extracted chars (recall-oriented).
        return (len(items), compact_chars, len(text.strip()))

    def _is_weak_result(self, items: list[dict[str, Any]], text: str) -> bool:
        compact_chars = len(_normalize_text_key(text))
        return len(items) < self.fallback_min_items or compact_chars < self.fallback_min_chars

    def _extract_with_current_engine(
        self, image_bytes: bytes
    ) -> tuple[str, str, list[Any], list[dict[str, Any]]]:
        variants = _prepare_ocr_images(image_bytes)
        # PaddleOCR 3.x pipeline is much heavier than RapidOCR on CPU.
        # For speed, run the base image first and only use extra variants when needed.
        if self.engine == "paddleocr" and len(variants) > 1:
            base_first = [v for v in variants if v[0] == "base"]
            others = [v for v in variants if v[0] != "base"]
            variants = base_first + others

        all_groups: list[list[dict[str, Any]]] = []
        for idx, (variant_name, variant_bytes, sx, sy) in enumerate(variants):
            try:
                items = self._run_engine(variant_bytes)
            except Exception as exc:
                logger.warning("OCR pass '%s' (%s) failed: %s", variant_name, self.engine, exc)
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
            logger.info("OCR pass '%s' (%s) found %d text regions", variant_name, self.engine, len(items))
            all_groups.append(items)

            # Speed optimization: for PaddleOCR, stop after a good base result.
            if self.engine == "paddleocr" and idx == 0 and len(items) >= 8:
                logger.info(
                    "PaddleOCR base pass produced %d regions; skipping extra variants for speed.",
                    len(items),
                )
                break

        merged = _merge_ocr_items(all_groups)
        if not merged:
            return "", "en", [], []

        # Post-process text conservatively (fix missing ASCII spaces in menu/price lines).
        for it in merged:
            it["text"] = _postprocess_item_text(str(it.get("text", "")))

        boxes = [it["box"] for it in merged]
        # Join with newlines to preserve structure (menus, signs, multi-line).
        full_text = "\n".join(str(it.get("text", "")).strip() for it in merged if str(it.get("text", "")).strip()).strip()
        lang = detect_language(full_text)
        return full_text, lang, boxes, merged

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
            if self.engine == "paddleocr":
                raise RuntimeError(
                    "PaddleOCR engine is not available. Please verify paddlepaddle/paddleocr are installed."
                )
            raise RuntimeError(
                "RapidOCR engine is not available. Please verify rapidocr-onnxruntime is installed."
            )

        # Load bytes once for multi-pass preprocessing.
        if isinstance(image_input, (bytes, bytearray)):
            image_bytes = bytes(image_input)
        else:
            image_bytes = Path(image_input).read_bytes()

        primary_text, primary_lang, primary_boxes, primary_items = self._extract_with_current_engine(image_bytes)

        # Auto-fallback: if RapidOCR result is weak, try PaddleOCR once (if available).
        if self.auto_fallback and self.engine == "rapidocr" and self._is_weak_result(primary_items, primary_text):
            logger.info(
                "RapidOCR result looks weak (items=%d, chars=%d). Trying PaddleOCR fallback...",
                len(primary_items),
                len(_normalize_text_key(primary_text)),
            )
            fallback = OCRAdapter(
                engine="paddleocr",
                paddle_lang=self.paddle_lang,
                paddle_enable_mkldnn=self.paddle_enable_mkldnn,
                auto_fallback=False,
            )
            try:
                fallback.load()
                if fallback._engine is not None:
                    fb_text, fb_lang, fb_boxes, fb_items = fallback._extract_with_current_engine(image_bytes)
                    if self._score_result(fb_items, fb_text) > self._score_result(primary_items, primary_text):
                        logger.info(
                            "Using PaddleOCR fallback result (items=%d -> %d).",
                            len(primary_items),
                            len(fb_items),
                        )
                        return fb_text, fb_lang, fb_boxes, fb_items
            except Exception as exc:
                logger.warning("PaddleOCR fallback failed: %s", exc)

        return primary_text, primary_lang, primary_boxes, primary_items

_ocr_singleton: OCRAdapter | None = None


def get_ocr_adapter() -> OCRAdapter:
    global _ocr_singleton
    if _ocr_singleton is None:
        engine = os.getenv("OCR_ENGINE", _DEFAULT_OCR_ENGINE)
        paddle_lang = os.getenv("OCR_PADDLE_LANG", "en")
        paddle_enable_mkldnn = os.getenv("OCR_PADDLE_ENABLE_MKLDNN", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        auto_fallback = os.getenv("OCR_AUTO_FALLBACK", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        try:
            fallback_min_items = int(os.getenv("OCR_FALLBACK_MIN_ITEMS", "2"))
        except ValueError:
            fallback_min_items = 2
        try:
            fallback_min_chars = int(os.getenv("OCR_FALLBACK_MIN_CHARS", "12"))
        except ValueError:
            fallback_min_chars = 12
        _ocr_singleton = OCRAdapter(
            engine=engine,
            paddle_lang=paddle_lang,
            paddle_enable_mkldnn=paddle_enable_mkldnn,
            auto_fallback=auto_fallback,
            fallback_min_items=fallback_min_items,
            fallback_min_chars=fallback_min_chars,
        )
    return _ocr_singleton
