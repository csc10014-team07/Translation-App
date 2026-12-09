"""Tests for Seam 2: OCRAdapter and Auto-Language Detection."""
from __future__ import annotations

import io

import pytest
from app.models.ocr_adapter import (
    _DETECTION_BOX_THRESHOLD,
    _DETECTION_THRESHOLD,
    _easyocr_crop_boxes,
    _prefers_easyocr_recognition,
    _resolve_model_root_dir,
    build_text_boxes,
    build_text_regions,
    detect_language,
    get_ocr_adapter,
)
from PIL import Image, ImageDraw


def test_resolve_model_root_dir_keeps_absolute_path(tmp_path):
    absolute = tmp_path / "ocr-models"
    assert _resolve_model_root_dir(
        str(absolute), cwd=tmp_path, project_root=tmp_path
    ) == absolute


def test_resolve_model_root_dir_keeps_existing_cwd_path(tmp_path):
    cwd = tmp_path / "workspace"
    (cwd / "models" / "rapidocr").mkdir(parents=True)
    resolved = _resolve_model_root_dir(
        "./models/rapidocr", cwd=cwd, project_root=tmp_path / "project"
    )
    assert resolved == (cwd / "models" / "rapidocr").resolve()


def test_prefers_easyocr_recognition_for_latin_languages():
    assert _prefers_easyocr_recognition("vi") is True
    assert _prefers_easyocr_recognition("en") is True
    assert _prefers_easyocr_recognition(None) is True
    assert _prefers_easyocr_recognition("") is True


def test_prefers_easyocr_recognition_keeps_rapidocr_for_cjk():
    assert _prefers_easyocr_recognition("zh") is False
    assert _prefers_easyocr_recognition("JA") is False


def test_resolve_model_root_dir_falls_back_to_project_root(tmp_path):
    project = tmp_path / "project"
    (project / "backend" / "app").mkdir(parents=True)
    cwd = project / "backend"
    resolved = _resolve_model_root_dir(
        "./models/rapidocr", cwd=cwd, project_root=project
    )
    assert resolved == (project / "models" / "rapidocr").resolve()


def test_detect_language_vietnamese():
    assert detect_language("Quán cà phê sữa đá Sài Gòn") == "vi"
    assert detect_language("Thông báo quan trọng về việc bảo trì") == "vi"


def test_detect_language_english():
    assert detect_language("Special iced milk coffee: 35,000 VND") == "en"
    assert detect_language("System maintenance in progress. Do not unplug power.") == "en"


def test_detect_language_japanese():
    assert detect_language("いらっしゃいませ。コーヒーをお楽しみください。") == "ja"
    assert detect_language("カフェ・オ・レ") == "ja"


def test_detect_language_chinese():
    assert detect_language("欢迎光临咖啡店") == "zh"
    assert detect_language("请在柜台结账") == "zh"


def test_detect_language_empty():
    assert detect_language("") == "en"
    assert detect_language("   ") == "en"


def test_detect_language_ignores_sparse_vietnamese_fragments():
    mixed = (
        "We Care About Your Privacy. We and our 663 partner(s) store and access "
        "personal data. OpenCode - lệnh push - M đánh"
    )
    assert detect_language(mixed) == "en"
    assert detect_language("Please meet me at the café tomorrow") == "en"


def test_build_text_boxes_returns_four_corners_rect():
    raw = [[[10, 20], [110, 22], [108, 60], [12, 58]]]
    boxes = build_text_boxes(raw, image_width=200, image_height=100)

    assert len(boxes) == 1
    box = boxes[0]
    assert box["rect"] == [[10.0, 20.0], [110.0, 20.0], [110.0, 60.0], [10.0, 60.0]]
    assert box["left"] == 10.0
    assert box["top"] == 20.0
    assert box["right"] == 110.0
    assert box["bottom"] == 60.0


def test_build_text_boxes_keeps_multiple_regions_and_clamps():
    raw = [
        [[-5, -5], [60, 5], [58, 40], [-3, 38]],
        [[80, 50], [250, 52], [248, 90], [82, 88]],
    ]
    boxes = build_text_boxes(raw, image_width=200, image_height=100)

    assert len(boxes) == 2
    assert boxes[0]["left"] == 0.0
    assert boxes[0]["top"] == 0.0
    assert boxes[1]["right"] == 200.0


def test_build_text_boxes_drops_invalid_shapes():
    raw = [[[10, 20], [30, 40]], [[-1, -1], [0, 0], [0, 0], [-1, -1]]]
    assert build_text_boxes(raw, image_width=100, image_height=100) == []
    assert build_text_boxes([], image_width=100, image_height=100) == []


def test_easyocr_crop_boxes_pad_and_clamp_to_the_image():
    raw = [
        [[10, 20], [110, 22], [108, 60], [12, 58]],
        [[-40, -40], [60, -36], [58, 40], [-38, 36]],
    ]

    crops = _easyocr_crop_boxes(raw, image_width=120, image_height=100)

    assert len(crops) == 2
    left, right, top, bottom = crops[0]
    assert (left, right) == (10, 110)
    # The crop grows past the glyph box so accents are not clipped.
    assert top < 20 and bottom > 60
    # The second box is clamped into the image instead of becoming negative.
    assert crops[1][0] == 0 and crops[1][2] == 0
    assert crops[1][1] <= 120 and crops[1][3] <= 100


def test_easyocr_crop_boxes_keep_alignment_for_invalid_box():
    raw = [
        [[10, 20], [30, 40]],  # not a quadrilateral
        [[10, 10], [50, 10], [50, 40], [10, 40]],
    ]

    crops = _easyocr_crop_boxes(raw, image_width=100, image_height=100)

    assert len(crops) == 2
    assert crops[0] == [0, 1, 0, 1]
    assert crops[1][0] == 10


def test_easyocr_crop_boxes_keep_one_pixel_minimum():
    raw = [[[5, 5], [5, 5], [5, 5], [5, 5]]]

    crops = _easyocr_crop_boxes(raw, image_width=10, image_height=10)

    left, right, top, bottom = crops[0]
    assert right > left and bottom > top


def test_build_text_regions_pairs_text_and_boxes():
    raw = [
        [[10, 20], [110, 22], [108, 60], [12, 58]],
        [[20, 70], [120, 72], [118, 100], [22, 98]],
    ]
    regions = build_text_regions(raw, ["Xin chào", "Giá 35.000"], image_width=200, image_height=120)

    assert [region["text"] for region in regions] == ["Xin chào", "Giá 35.000"]
    assert [region["top"] for region in regions] == [20.0, 70.0]


def test_build_text_regions_keeps_alignment_when_box_is_invalid():
    raw = [
        [[10, 20], [30, 40]],  # only two points: invalid, must be skipped
        [[10, 10], [50, 10], [50, 40], [10, 40]],
    ]
    regions = build_text_regions(raw, ["dropped", "kept"], image_width=100, image_height=100)

    assert len(regions) == 1
    assert regions[0]["text"] == "kept"


def test_image_size_uses_original_photo_dimensions_when_rapidocr_downscales():
    """A phone photo larger than max_side_len must keep its real pixel size.

    RapidOCR downscales the frame it detects on (max side 2000 px by default)
    and maps the boxes back to the original pixels. ``result.img`` holds the
    downscaled frame, so returning its shape clamped and dropped regions in the
    right/bottom half of the photo — the camera path returned no text at all.
    """
    img = Image.new("RGB", (3024, 4032), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    class _DownscaledResult:
        img = type("Img", (), {"shape": (1984, 1504, 3)})()

    assert get_ocr_adapter()._image_size(
        _DownscaledResult(), buf.getvalue()
    ) == (3024, 4032)


def test_create_engine_keeps_small_text_above_the_detection_threshold(monkeypatch):
    """The engine must not fall back to the 0.5/0.3 defaults that drop print.

    A phone photo of a page carries small or low-contrast text: with the
    defaults a 12 px page produced no box at all and only 1 of 8 lines at
    14 px, so lines silently disappeared from the result.
    """
    rapidocr = pytest.importorskip("rapidocr")
    captured: dict[str, object] = {}

    class _RecordingRapidOCR:
        def __init__(self, params=None):
            captured.update(params or {})

    monkeypatch.setattr(rapidocr, "RapidOCR", _RecordingRapidOCR)

    get_ocr_adapter()._create_engine()

    assert captured["Det.box_thresh"] == _DETECTION_BOX_THRESHOLD
    assert captured["Det.thresh"] == _DETECTION_THRESHOLD


def test_ocr_adapter_extract_sample_menu():
    adapter = get_ocr_adapter()
    adapter.load()

    # Create a synthetic Vietnamese menu image
    img = Image.new("RGB", (500, 150), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((30, 40), "QUAN CA PHE SAI GON", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    img_bytes = buf.getvalue()

    text, _lang, boxes = adapter.extract_text(img_bytes)
    assert isinstance(text, str)
    assert len(text) > 0
    assert "QUAN" in text.upper() or "PHE" in text.upper() or "CA" in text.upper()
    assert isinstance(boxes, list)
    assert len(boxes) > 0


def test_ocr_adapter_extract_empty_blank_image():
    adapter = get_ocr_adapter()
    # Blank white image with no text
    img = Image.new("RGB", (200, 200), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    text, _lang, boxes = adapter.extract_text(buf.getvalue())
    assert text == ""
    assert boxes == []
