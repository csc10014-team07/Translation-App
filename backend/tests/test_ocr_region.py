"""Region selection: /api/ocr must crop the photo before the vision encoder reads it."""
from __future__ import annotations

import io

import pytest
from app.api.deps import dep_model_manager
from app.main import app
from PIL import Image
from starlette.testclient import TestClient

_IMAGE_SIZE = (400, 200)


def _png_bytes(size: tuple[int, int] = _IMAGE_SIZE) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


class _VisionTranslation:
    vision_available = True

    def __init__(self) -> None:
        self.sizes: list[tuple[int, int]] = []

    def extract_text_from_image(self, image_bytes: bytes, source_language: str) -> str:
        with Image.open(io.BytesIO(image_bytes)) as img:
            self.sizes.append(img.size)
        return "こんにちは"

    def translate(self, text: str, **kwargs) -> str:
        return "Xin chào"


class _FakeManager:
    _is_started = True

    def __init__(self) -> None:
        self.translation = _VisionTranslation()

    async def get_translation(self) -> _VisionTranslation:
        return self.translation


@pytest.fixture()
def client_and_manager():
    manager = _FakeManager()
    app.dependency_overrides[dep_model_manager] = lambda: manager
    client = TestClient(app)
    try:
        yield client, manager
    finally:
        app.dependency_overrides.pop(dep_model_manager, None)


def _jpeg_bytes_with_exif_rotation(size: tuple[int, int] = _IMAGE_SIZE) -> bytes:
    """JPEG stored landscape (400x200) whose EXIF tag says 'rotate 90°'."""
    img = Image.new("RGB", size, color=(255, 255, 255))
    exif = img.getexif()
    exif[274] = 6  # EXIF ImageOrientation: rotate 90° CW once upright
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_region_crops_the_image_before_vision(client_and_manager):
    client, manager = client_and_manager

    response = client.post(
        "/api/ocr",
        files={"image": ("photo.png", _png_bytes(), "image/png")},
        data={
            "source_language": "ja",
            "target_language": "vi",
            "region": "0.25,0.25,0.75,0.75",
            "include_translation": "true",
        },
    )

    assert response.status_code == 200, response.text
    assert manager.translation.sizes == [(200, 100)]
    assert response.json()["translated_text"] == "Xin chào"


def test_full_region_keeps_the_original_size(client_and_manager):
    client, manager = client_and_manager

    response = client.post(
        "/api/ocr",
        files={"image": ("photo.png", _png_bytes(), "image/png")},
        data={"source_language": "ja", "target_language": "vi", "region": "0,0,1,1"},
    )

    assert response.status_code == 200, response.text
    assert manager.translation.sizes == [_IMAGE_SIZE]


def test_without_region_the_image_is_untouched(client_and_manager):
    client, manager = client_and_manager

    response = client.post(
        "/api/ocr",
        files={"image": ("photo.png", _png_bytes(), "image/png")},
        data={"source_language": "ja", "target_language": "vi"},
    )

    assert response.status_code == 200, response.text
    assert manager.translation.sizes == [_IMAGE_SIZE]


def test_whole_image_is_rotated_to_exif_orientation_before_vision(client_and_manager):
    """Stored 400x200 + EXIF rotate tag must arrive at vision as 200x400."""
    client, manager = client_and_manager

    response = client.post(
        "/api/ocr",
        files={"image": ("photo.jpg", _jpeg_bytes_with_exif_rotation(), "image/jpeg")},
        data={"source_language": "ja"},
    )

    assert response.status_code == 200, response.text
    assert manager.translation.sizes == [(200, 400)]


def test_region_crop_uses_upright_dimensions_after_exif_rotation(client_and_manager):
    """Region fractions are against the upright photo, after rotation."""
    client, manager = client_and_manager

    response = client.post(
        "/api/ocr",
        files={"image": ("photo.jpg", _jpeg_bytes_with_exif_rotation(), "image/jpeg")},
        data={"source_language": "ja", "region": "0,0,0.5,1.0"},
    )

    assert response.status_code == 200, response.text
    assert manager.translation.sizes == [(100, 400)]


@pytest.mark.parametrize(
    "region",
    [
        "0.5,0.5",
        "abc,def,ghi,jkl",
        "0.6,0,0.2,1",  # x0 > x1
        "0,0,1,1.5",  # outside 0..1
        "0,0,0.001,1",  # too thin for OCR
    ],
)
def test_invalid_region_returns_422(client_and_manager, region):
    client, manager = client_and_manager

    response = client.post(
        "/api/ocr",
        files={"image": ("photo.png", _png_bytes(), "image/png")},
        data={"source_language": "ja", "target_language": "vi", "region": region},
    )

    assert response.status_code == 422, response.text
    assert manager.translation.sizes == []
