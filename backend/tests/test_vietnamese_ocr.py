"""Vietnamese recognition path: PP-OCRv6 boxes read by VietOCR.

The PP-OCRv6 medium recognizer only knows 23 of the 67 Vietnamese letters, so
Vietnamese images keep PP-OCRv6 detection but are read by VietOCR. These tests
cover the routing and the fallbacks without running either real model.
"""
from __future__ import annotations

import io
from typing import Any

import numpy as np
from app.models.ocr_adapter import OCRAdapter
from app.models.ocr_boxes import crop_quad, merge_same_line_boxes
from PIL import Image, ImageDraw, ImageFont


def _png(width: int = 400, height: int = 120) -> bytes:
    image = Image.new("RGB", (width, height), color=(255, 255, 255))
    ImageDraw.Draw(image).text((10, 30), "Xin chào", fill=(0, 0, 0), font=ImageFont.load_default())
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _box(left: float, top: float, right: float, bottom: float) -> list[list[float]]:
    return [[left, top], [right, top], [right, bottom], [left, bottom]]


class FakeResult:
    """Mimics the rapidocr>=3 result object."""

    def __init__(self, boxes: list[Any], texts: list[str] | None) -> None:
        self.boxes = boxes
        self.txts = texts


class FakeEngine:
    """Records how it was called and replays a fixed detection/recognition pair."""

    def __init__(self, boxes: list[Any], texts: list[str]) -> None:
        self.boxes = boxes
        self.texts = texts
        self.calls: list[dict[str, Any]] = []

    def __call__(self, image_input: Any, **kwargs: Any) -> FakeResult:
        self.calls.append({"image_input": image_input, **kwargs})
        # Detection boxes are the same whether recognition runs or not.
        return FakeResult(self.boxes, self.texts if kwargs.get("use_rec", True) else None)


class FakeVietnameseRecognizer:
    """Stands in for ``VietnameseOCRAdapter``."""

    def __init__(self, texts: list[str] | None, available: bool = True) -> None:
        self._texts = texts
        self._available = available
        self.seen_boxes: list[Any] | None = None

    def load(self) -> Any:
        return object() if self._available else None

    def recognize(self, image: Any, boxes: Any) -> list[str] | None:
        self.seen_boxes = list(boxes)
        return self._texts


def _adapter(engine: FakeEngine, recognizer: FakeVietnameseRecognizer) -> OCRAdapter:
    adapter = OCRAdapter(vietnamese_recognizer=recognizer)
    adapter._engine = engine
    adapter._legacy_engine = False
    return adapter


class ReReadEngine(FakeEngine):
    """FakeEngine that can crop and read regions again, like RapidOCR can."""

    use_cls = False

    def __init__(
        self, boxes: list[Any], texts: list[str], reread: list[str] | str | None
    ) -> None:
        super().__init__(boxes, texts)
        self.reread = reread
        self.crop_boxes: Any = None

    def load_img(self, image_input: Any) -> str:
        return "image"

    def crop_text_regions(self, image: Any, det_boxes: Any) -> list[str]:
        self.crop_boxes = np.asarray(det_boxes)
        if self.reread == "raise":
            raise RuntimeError("crop failed")
        return ["crop"] * len(det_boxes)

    def recognize_txt(self, crops: list[str]) -> FakeResult:
        return FakeResult([], list(self.reread or []))


# ── box merging ────────────────────────────────────────────────────────────


def test_merge_joins_boxes_the_detector_split():
    # Real PP-OCRv6 medium output for one small line: three overlapping chunks.
    raw = [
        _box(14, 14, 197, 75),
        _box(170, 14, 275, 75),
        _box(245, 15, 396, 70),
    ]

    merged = merge_same_line_boxes(raw)

    assert merged == [_box(14, 14, 396, 75)]


def test_merge_keeps_separate_lines_apart():
    raw = [_box(10, 10, 300, 60), _box(10, 90, 320, 140)]

    assert merge_same_line_boxes(raw) == raw


def test_merge_keeps_side_by_side_boxes_apart():
    # Two columns on one row: same line, but they never share pixels in x.
    raw = [_box(10, 10, 200, 60), _box(260, 10, 420, 60)]

    assert merge_same_line_boxes(raw) == raw


def test_merge_is_noop_for_a_single_box():
    raw = [_box(10, 10, 200, 60)]

    assert merge_same_line_boxes(raw) == raw


def test_crop_quad_returns_the_detected_shape():
    pixels = np.full((100, 100, 3), 255, dtype=np.uint8)

    crop = crop_quad(pixels, _box(20, 20, 80, 50))

    assert crop is not None
    height, width = crop.shape[:2]
    assert width >= 60
    assert height >= 30


# ── routing ────────────────────────────────────────────────────────────────


def test_vietnamese_hint_reads_boxes_with_vietocr():
    raw = [_box(10, 10, 380, 70)]
    engine = FakeEngine(raw, ["Truong dai hoc Bach khoa"])
    recognizer = FakeVietnameseRecognizer(["Trường đại học Bách khoa"])
    adapter = _adapter(engine, recognizer)

    text, language, regions = adapter.extract_text_regions(_png(), language_hint="vi")

    assert text == "Trường đại học Bách khoa"
    assert language == "vi"
    assert [region["text"] for region in regions] == ["Trường đại học Bách khoa"]
    # Detection only: the PP-OCRv6 recognizer must not run for Vietnamese.
    assert engine.calls[0]["use_rec"] is False
    assert recognizer.seen_boxes == raw


def test_vietnamese_hint_regional_code_is_accepted():
    engine = FakeEngine([_box(10, 10, 380, 70)], ["xin chao"])
    recognizer = FakeVietnameseRecognizer(["Xin chào"])
    adapter = _adapter(engine, recognizer)

    _text, language, _regions = adapter.extract_text_regions(_png(), language_hint="vi-VN")

    assert language == "vi"
    assert engine.calls[0]["use_rec"] is False


def test_other_languages_stay_on_ppocrv6():
    engine = FakeEngine([_box(10, 10, 380, 70)], ["Hello world"])
    recognizer = FakeVietnameseRecognizer(["Xin chào"])
    adapter = _adapter(engine, recognizer)

    text, language, _regions = adapter.extract_text_regions(_png(), language_hint="en")

    assert text == "Hello world"
    assert language == "en"
    assert engine.calls[0]["use_rec"] is True
    assert recognizer.seen_boxes is None


def test_no_hint_keeps_ppocrv6_recognition():
    engine = FakeEngine([_box(10, 10, 380, 70)], ["Hello world"])
    recognizer = FakeVietnameseRecognizer(["Xin chào"])
    adapter = _adapter(engine, recognizer)

    text, _language, _regions = adapter.extract_text_regions(_png())

    assert text == "Hello world"
    assert recognizer.seen_boxes is None


def test_other_languages_re_read_lines_the_detector_split():
    # Real PP-OCRv6 medium output for one small English line: three chunks.
    raw = [
        _box(14, 14, 197, 75),
        _box(170, 14, 275, 75),
        _box(245, 15, 396, 70),
    ]
    engine = ReReadEngine(
        raw,
        ["No smoking i", "inside the", "building"],
        reread=["No smoking inside the building"],
    )
    recognizer = FakeVietnameseRecognizer(["không dùng"])
    adapter = _adapter(engine, recognizer)

    text, _language, regions = adapter.extract_text_regions(_png(), language_hint="en")

    assert text == "No smoking inside the building"
    assert len(regions) == 1
    # One crop covering every chunk, not one crop per chunk.
    assert engine.crop_boxes.shape == (1, 4, 2)
    assert recognizer.seen_boxes is None


def test_merged_line_re_read_failure_keeps_the_raw_text():
    raw = [_box(14, 14, 197, 75), _box(170, 14, 275, 75)]
    engine = ReReadEngine(raw, ["Coffee with milk", "8:00"], reread="raise")
    adapter = _adapter(engine, FakeVietnameseRecognizer(["không dùng"]))

    text, _language, regions = adapter.extract_text_regions(_png(), language_hint="en")

    assert text == "Coffee with milk 8:00"
    assert len(regions) == 2


# ── fallbacks ──────────────────────────────────────────────────────────────


def test_missing_vietocr_weights_fall_back_to_ppocrv6_text():
    engine = FakeEngine([_box(10, 10, 380, 70)], ["Truong dai hoc Bach khoa"])
    recognizer = FakeVietnameseRecognizer(["Trường đại học Bách khoa"], available=False)
    adapter = _adapter(engine, recognizer)

    text, _language, _regions = adapter.extract_text_regions(_png(), language_hint="vi")

    assert text == "Truong dai hoc Bach khoa"
    assert engine.calls[0]["use_rec"] is True
    assert adapter._vietnamese_disabled is True


def test_vietocr_failure_mid_request_recovers_with_ppocrv6_text():
    engine = FakeEngine([_box(10, 10, 380, 70)], ["Truong dai hoc Bach khoa"])
    recognizer = FakeVietnameseRecognizer(None)
    adapter = _adapter(engine, recognizer)

    text, _language, regions = adapter.extract_text_regions(_png(), language_hint="vi")

    assert text == "Truong dai hoc Bach khoa"
    assert [region["text"] for region in regions] == ["Truong dai hoc Bach khoa"]
    # The failed attempt is recorded once, then recognition is retried in full.
    assert [call["use_rec"] for call in engine.calls] == [False, True]
    assert adapter._vietnamese_disabled is True


def test_blank_image_needs_no_recognizer():
    engine = FakeEngine([], [])
    recognizer = FakeVietnameseRecognizer(["không dùng"])
    adapter = _adapter(engine, recognizer)

    text, language, regions = adapter.extract_text_regions(_png(), language_hint="vi")

    assert (text, language, regions) == ("", "en", [])
    assert recognizer.seen_boxes is None


def test_vietnamese_text_is_normalized_to_nfc():
    import unicodedata

    composed = "Trường đại học"
    decomposed = unicodedata.normalize("NFD", composed)
    assert decomposed != composed  # sanity: the input really is decomposed

    engine = FakeEngine([_box(10, 10, 380, 70)], ["Truong"])
    recognizer = FakeVietnameseRecognizer([decomposed])
    adapter = _adapter(engine, recognizer)

    text, _language, _regions = adapter.extract_text_regions(_png(), language_hint="vi")

    assert text == composed
