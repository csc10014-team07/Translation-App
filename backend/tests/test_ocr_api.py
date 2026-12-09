"""Integration tests for Seam 1: POST /api/ocr (PP-OCRv6 image translation pipeline)."""
from __future__ import annotations

import io
from base64 import b64decode
from unittest.mock import patch

import pytest
from app.api.deps import dep_model_manager
from app.core.config import settings
from app.main import app
from app.models.vietnamese_ocr_adapter import resolve_vietocr_weights
from PIL import Image, ImageDraw, ImageFont
from starlette.testclient import TestClient

client = TestClient(app)


def test_ocr_two_stage_vietnamese_menu():
    """Test OCR extraction of Vietnamese menu and translation to English."""
    img = Image.new("RGB", (600, 200), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((30, 30), "QUAN CA PHE SAI GON", fill=(0, 0, 0))
    draw.text((30, 80), "Ca phe sua da dac biet: 35.000 VND", fill=(0, 0, 0))
    draw.text((30, 130), "Tra dao cam sa: 45.000 VND", fill=(0, 0, 0))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    files = {"image": ("menu.png", buf.getvalue(), "image/png")}
    data = {"target_language": "en", "context_preset": "Travel"}
    with patch("app.models.translation_adapter.TranslationAdapter.translate", return_value="Coffee with milk and ice"):
        resp = client.post("/api/ocr", files=files, data=data)

    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
    body = resp.json()

    assert "extracted_text" in body
    assert len(body["extracted_text"]) > 0
    assert "detected_language" in body
    assert "target_language" in body
    assert body["target_language"] == "en"
    assert "translated_text" in body
    assert len(body["translated_text"]) > 0
    assert "boxes" in body
    assert isinstance(body["boxes"], list)
    assert len(body["boxes"]) > 0
    assert "lines" in body
    assert len(body["lines"]) == len(body["boxes"])
    assert all(line["text"] for line in body["lines"])
    assert all(line["translated_text"] for line in body["lines"])
    assert "elapsed_ms" in body
    assert body["elapsed_ms"] >= 0
    # Backward compatibility with mobile app
    assert "vietnamese_text" in body
    assert len(body["vietnamese_text"]) > 0
    # Stage 3: the source text is inpainted out and the translation rendered in.
    assert body["translated_image_format"] == "png"
    rendered = b64decode(body["translated_image_base64"])
    with Image.open(io.BytesIO(rendered)) as translated:
        assert translated.format == "PNG"
        assert translated.size == (body["image_width"], body["image_height"])


def _vietnamese_font(size: int) -> ImageFont.FreeTypeFont:
    """Return a font that can draw Vietnamese text, or skip the test."""
    for name in ("arial.ttf", "DejaVuSans.ttf", "segoeui.ttf", "times.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    pytest.skip("no Unicode font available for Vietnamese text")


@pytest.mark.skipif(
    not resolve_vietocr_weights(settings.VIETOCR_MODEL_DIR).is_file(),
    reason="VietOCR weights not downloaded (run backend/scripts/download_models.py)",
)
def test_ocr_vietnamese_source_is_read_with_diacritics():
    """source_language=vi must reach VietOCR: PP-OCRv6 alone loses the marks."""
    image = Image.new("RGB", (2000, 900), color=(255, 255, 255))
    ImageDraw.Draw(image).text(
        (80, 380), "Trường đại học Bách khoa Hà Nội", fill=(0, 0, 0), font=_vietnamese_font(90)
    )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    files = {"image": ("sign.png", buffer.getvalue(), "image/png")}
    data = {"source_language": "vi", "target_language": "en"}
    resp = client.post("/api/ocr", files=files, data=data)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # VietOCR returns the marks; the one thing PP-OCRv6 cannot do. Case is not
    # asserted: the released weights sometimes lowercase the middle of a line
    # ("bách khoa hà nội"), which the diacritic-restore stage is left to fix.
    extracted = body["extracted_text"].lower()
    assert "trường" in extracted
    assert "hà nội" in extracted
    assert "bách khoa" in extracted
    assert body["detected_language"] == "vi"


def test_ocr_two_stage_english_notice():
    """Test OCR extraction of English notice and translation to Vietnamese."""
    img = Image.new("RGB", (600, 150), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((30, 30), "WARNING: SERVER MAINTENANCE", fill=(0, 0, 0))
    draw.text((30, 80), "Do not disconnect the power supply.", fill=(0, 0, 0))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    files = {"image": ("notice.png", buf.getvalue(), "image/png")}
    data = {"target_language": "vi", "context_preset": "Technical"}
    with patch("app.models.translation_adapter.TranslationAdapter.translate", return_value="Cảnh báo: Bảo trì máy chủ"):
        resp = client.post("/api/ocr", files=files, data=data)

    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
    body = resp.json()

    assert "extracted_text" in body
    assert len(body["extracted_text"]) > 0
    assert body["detected_language"] == "en"
    assert body["target_language"] == "vi"
    assert len(body["translated_text"]) > 0
    assert len(body["boxes"]) > 0
    assert "vietnamese_text" in body
    assert len(body["vietnamese_text"]) > 0


def test_ocr_blank_image():
    """Test OCR on a blank image with no text."""
    img = Image.new("RGB", (200, 200), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    files = {"image": ("blank.png", buf.getvalue(), "image/png")}
    resp = client.post("/api/ocr", files=files)

    assert resp.status_code == 200
    body = resp.json()
    assert body["extracted_text"] == ""
    assert body["translated_text"] == ""
    assert body["boxes"] == []
    assert body["lines"] == []


def test_ocr_unsupported_format():
    """Test uploading an unsupported file format."""
    files = {"image": ("document.pdf", b"%PDF-1.4 dummy content", "application/pdf")}
    resp = client.post("/api/ocr", files=files)
    assert resp.status_code == 415


def test_ocr_corrupted_image():
    """Test uploading a corrupted or empty image file."""
    files = {"image": ("corrupted.png", b"not an actual image content", "image/png")}
    resp = client.post("/api/ocr", files=files)
    assert resp.status_code == 422


def test_ocr_applies_exif_rotation_before_recognition():
    """OCR must receive the photo in the same orientation the phone displays it."""
    image = Image.new("RGB", (40, 20), color=(200, 30, 30))
    exif = image.getexif()
    exif[0x0112] = 6  # rotate 90° clockwise before display
    buf = io.BytesIO()
    image.save(buf, format="JPEG", exif=exif)

    seen_sizes: list[tuple[int, int]] = []

    class _FakeOcr:
        def extract_text_regions(self, image_bytes: bytes):
            with Image.open(io.BytesIO(image_bytes)) as received:
                seen_sizes.append(received.size)
            return "Hello", "en", [
                {
                    "text": "Hello",
                    "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
                    "left": 0.0,
                    "top": 0.0,
                    "right": 10.0,
                    "bottom": 10.0,
                }
            ]

    class _FakeTranslation:
        def translate_lines(self, lines, **kwargs):
            return [f"translated:{line}" for line in lines]

        def translate(self, **kwargs):
            return "translated"

    class _FakeManager:
        async def get_ocr(self):
            return _FakeOcr()

        async def get_translation(self):
            return _FakeTranslation()

    app.dependency_overrides[dep_model_manager] = lambda: _FakeManager()
    try:
        files = {"image": ("rotated.jpg", buf.getvalue(), "image/jpeg")}
        resp = client.post("/api/ocr", files=files)
    finally:
        app.dependency_overrides.pop(dep_model_manager, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert seen_sizes == [(20, 40)]
    assert body["image_width"] == 20
    assert body["image_height"] == 40
