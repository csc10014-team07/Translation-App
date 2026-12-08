"""Image loading helpers shared by the OCR pipeline."""
from __future__ import annotations

import io

from PIL import Image, ImageOps

_EXIF_ORIENTATION_TAG = 0x0112
_TRANSPOSING_ORIENTATIONS = frozenset({2, 3, 4, 5, 6, 7, 8})


def load_oriented_image(image_bytes: bytes) -> tuple[bytes, int, int]:
    """Apply the EXIF rotation to uploaded image bytes.

    Phone cameras usually store the sensor frame plus an EXIF orientation tag.
    React Native's ``<Image>`` (and every gallery app) rotates the photo before
    displaying it, while RapidOCR decodes the raw pixels. Normalising the bytes
    before OCR keeps the returned boxes in the same coordinate space as the
    photo the user sees.

    Returns ``(oriented_bytes, width, height)``. Images without a rotating EXIF
    tag are returned unchanged so the common path stays cheap.
    """
    with Image.open(io.BytesIO(image_bytes)) as pil_img:
        width, height = pil_img.size
        try:
            orientation = int(pil_img.getexif().get(_EXIF_ORIENTATION_TAG, 1))
        except Exception:  # noqa: BLE001 — malformed EXIF must not reject the image
            orientation = 1

        if orientation not in _TRANSPOSING_ORIENTATIONS:
            return image_bytes, width, height

        oriented = ImageOps.exif_transpose(pil_img)
        if oriented.mode not in ("RGB", "L"):
            oriented = oriented.convert("RGB")

        buffer = io.BytesIO()
        oriented.save(buffer, format="PNG")
        return buffer.getvalue(), oriented.width, oriented.height
