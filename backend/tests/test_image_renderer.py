"""Tests for the inpainting + rendering stage of the image pipeline."""
from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw, ImageFont

pytest.importorskip("cv2")
pytest.importorskip("numpy")

from app.models import image_renderer  # noqa: E402


def _source_image() -> bytes:
    image = Image.new("RGB", (420, 160), color=(255, 255, 255))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except OSError:  # pragma: no cover - headless CI without Arial
        font = ImageFont.load_default()
    draw.text((20, 50), "Xin chao ban", fill=(0, 0, 0), font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _region() -> dict:
    return {
        "text": "Xin chao ban",
        "points": [[16, 44], [330, 44], [330, 104], [16, 104]],
        "left": 16.0,
        "top": 44.0,
        "right": 330.0,
        "bottom": 104.0,
    }


def test_render_returns_png_with_the_source_size():
    source = _source_image()

    rendered = image_renderer.render_translated_image(source, [_region()], ["Hello friend"], "en")

    assert rendered is not None
    with Image.open(io.BytesIO(rendered)) as output:
        assert output.format == "PNG"
        assert output.size == (420, 160)


def test_render_draws_inside_the_source_text_box():
    source = _source_image()

    rendered = image_renderer.render_translated_image(source, [_region()], ["Hello friend"], "en")

    assert rendered is not None
    with Image.open(io.BytesIO(source)) as before, Image.open(io.BytesIO(rendered)) as after:
        box = (16, 44, 330, 104)
        assert before.crop(box).tobytes() != after.crop(box).tobytes()
        # The translation must be visible: the box cannot become blank paper.
        assert after.crop(box).convert("L").getextrema()[0] < 128


def test_region_without_translation_is_left_untouched():
    source = _source_image()

    rendered = image_renderer.render_translated_image(source, [_region()], [""], "en")

    assert rendered is not None
    with Image.open(io.BytesIO(source)) as before, Image.open(io.BytesIO(rendered)) as after:
        assert before.tobytes() == after.tobytes()


def test_render_returns_input_pixels_when_there_are_no_regions():
    source = _source_image()

    rendered = image_renderer.render_translated_image(source, [], [], "en")

    assert rendered is not None
    with Image.open(io.BytesIO(source)) as before, Image.open(io.BytesIO(rendered)) as after:
        assert before.tobytes() == after.tobytes()


def test_region_quad_clamps_to_image_and_rejects_degenerate_boxes():
    inside = image_renderer._region_quad(
        {"points": [[-10, -10], [500, -10], [500, 300], [-10, 300]]}, 200, 100
    )
    assert inside == [[0, 0], [199, 0], [199, 99], [0, 99]]

    assert image_renderer._region_quad({"points": [[10, 10], [12, 10], [12, 12], [10, 12]]}, 200, 100) is None
    assert image_renderer._region_quad({}, 200, 100) is None


def test_text_colour_follows_background_brightness():
    import numpy as np

    quad = [[0, 0], [9, 0], [9, 9], [0, 9]]
    dark = np.zeros((10, 10, 3), dtype=np.uint8)
    light = np.full((10, 10, 3), 255, dtype=np.uint8)

    assert image_renderer._text_colour(dark, quad) == (255, 255, 255)
    assert image_renderer._text_colour(light, quad) == (0, 0, 0)
