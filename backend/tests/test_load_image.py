"""Tests for EXIF-aware image loading used by the OCR route."""
from __future__ import annotations

import io

from app.utils.load_image import load_oriented_image
from PIL import Image

_EXIF_ORIENTATION_TAG = 0x0112


def _jpeg_bytes(size: tuple[int, int], orientation: int) -> bytes:
    image = Image.new("RGB", size, color=(200, 30, 30))
    exif = image.getexif()
    exif[_EXIF_ORIENTATION_TAG] = orientation
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def test_load_oriented_image_returns_original_when_upright():
    image_bytes = _jpeg_bytes((40, 20), orientation=1)

    oriented_bytes, width, height = load_oriented_image(image_bytes)

    assert oriented_bytes == image_bytes
    assert (width, height) == (40, 20)


def test_load_oriented_image_applies_exif_rotation():
    # Orientation 6 means the stored pixels must be rotated 90° clockwise
    # before display, which swaps the displayed width and height.
    image_bytes = _jpeg_bytes((40, 20), orientation=6)

    oriented_bytes, width, height = load_oriented_image(image_bytes)

    assert (width, height) == (20, 40)
    with Image.open(io.BytesIO(oriented_bytes)) as result:
        assert result.size == (20, 40)
