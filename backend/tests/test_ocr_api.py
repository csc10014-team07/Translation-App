"""Integration tests for POST /api/ocr with the TranslateGemma vision encoder."""
from __future__ import annotations

import io

import pytest
from app.api.deps import dep_model_manager
from app.main import app
from PIL import Image, ImageDraw
from starlette.testclient import TestClient

client = TestClient(app)


class _VisionTranslation:
    vision_available = True

    def __init__(self, text: str = "QUAN CA PHE SAI GON", translated: str = "Saigon Coffee Shop") -> None:
        self.text = text
        self.translated = translated

    def extract_text_from_image(self, image_bytes: bytes, source_language: str) -> str:
        return self.text

    def translate(self, text: str, **kwargs) -> str:
        return self.translated


class _FakeManager:
    _is_started = True

    def __init__(self, translation: _VisionTranslation) -> None:
        self.translation = translation

    async def get_translation(self) -> _VisionTranslation:
        return self.translation


@pytest.fixture()
def override_manager():
    def _install(translation: _VisionTranslation) -> None:
        app.dependency_overrides[dep_model_manager] = lambda: _FakeManager(translation)

    try:
        yield _install
    finally:
        app.dependency_overrides.pop(dep_model_manager, None)


def _post(files, data):
    return client.post("/api/ocr", files=files, data=data)


def test_ocr_two_stage_vietnamese_menu(override_manager):
    """Vision reads a Vietnamese menu, then TranslateGemma translates it."""
    img = Image.new("RGB", (600, 200), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((30, 30), "QUAN CA PHE SAI GON", fill=(0, 0, 0))
    draw.text((30, 80), "Ca phe sua da dac biet: 35.000 VND", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    override_manager(
        _VisionTranslation(
            text="QUAN CA PHE SAI GON\nCa phe sua da dac biet: 35.000 VND",
            translated="Coffee with milk and ice",
        )
    )

    resp = _post(
        {"image": ("menu.png", buf.getvalue(), "image/png")},
        {"source_language": "vi", "target_language": "en", "context_preset": "Travel", "include_translation": "true"},
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extracted_text"].startswith("QUAN CA PHE")
    assert body["detected_language"] == "vi"
    assert body["target_language"] == "en"
    assert body["translated_text"] == "Coffee with milk and ice"
    assert body["boxes"] == []
    assert body["elapsed_ms"] >= 0
    assert body["vietnamese_text"] == body["extracted_text"]


def test_ocr_two_stage_english_notice(override_manager):
    """Vision reads an English notice, then translates it into Vietnamese."""
    img = Image.new("RGB", (600, 150), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((30, 30), "WARNING: SERVER MAINTENANCE", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    override_manager(
        _VisionTranslation(
            text="WARNING: SERVER MAINTENANCE",
            translated="Cảnh báo: Bảo trì máy chủ",
        )
    )

    resp = _post(
        {"image": ("notice.png", buf.getvalue(), "image/png")},
        {"source_language": "en", "target_language": "vi", "context_preset": "Technical", "include_translation": "true"},
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extracted_text"] == "WARNING: SERVER MAINTENANCE"
    assert body["detected_language"] == "en"
    assert body["target_language"] == "vi"
    assert body["translated_text"] == "Cảnh báo: Bảo trì máy chủ"
    assert body["vietnamese_text"] == "Cảnh báo: Bảo trì máy chủ"


def test_ocr_blank_image(override_manager):
    """A photo with no readable text is a successful read with empty output."""
    img = Image.new("RGB", (200, 200), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    override_manager(_VisionTranslation(text="", translated=""))
    resp = _post(
        {"image": ("blank.png", buf.getvalue(), "image/png")},
        {"source_language": "vi", "target_language": "en"},
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extracted_text"] == ""
    assert body["translated_text"] == ""
    assert body["boxes"] == []


def test_ocr_requires_source_language(override_manager):
    img = Image.new("RGB", (200, 200), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    override_manager(_VisionTranslation())
    resp = _post(
        {"image": ("blank.png", buf.getvalue(), "image/png")},
        {"target_language": "en"},
    )

    assert resp.status_code == 422, resp.text
    assert "source_language" in resp.json()["detail"]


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
