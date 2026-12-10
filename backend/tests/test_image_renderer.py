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


def _two_line_source() -> bytes:
    image = Image.new("RGB", (420, 200), color=(255, 255, 255))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except OSError:  # pragma: no cover - headless CI without Arial
        font = ImageFont.load_default()
    draw.text((20, 35), "Xin chao ban", fill=(0, 0, 0), font=font)
    draw.text((20, 105), "Hen gap lai", fill=(0, 0, 0), font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _block(
    left: int,
    top: int,
    right: int,
    bottom: int,
    line_indices: list[int],
    translated_text: str,
) -> dict:
    return {
        "text": "Xin chao ban Hen gap lai",
        "translated_text": translated_text,
        "points": [[left, top], [right, top], [right, bottom], [left, bottom]],
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
        "line_indices": line_indices,
    }


def test_block_render_erases_only_the_lines_of_that_block():
    source = _two_line_source()
    first = _region()
    second = _region()
    second["points"] = [[16, 110], [330, 110], [330, 170], [16, 170]]
    second["left"], second["top"], second["right"], second["bottom"] = 16, 110, 330, 170

    rendered = image_renderer.render_translated_blocks(
        source, [first, second], [_block(16, 44, 330, 104, [0], "Hello friend")], "en"
    )

    assert rendered is not None
    with Image.open(io.BytesIO(source)) as before, Image.open(io.BytesIO(rendered)) as after:
        assert before.crop((16, 44, 330, 104)).tobytes() != (
            after.crop((16, 44, 330, 104)).tobytes()
        )
        # The second line was not part of the block, so it keeps its pixels.
        assert before.crop((16, 110, 330, 170)).tobytes() == (
            after.crop((16, 110, 330, 170)).tobytes()
        )


def test_block_without_translation_keeps_the_source_text():
    source = _two_line_source()

    rendered = image_renderer.render_translated_blocks(
        source, [_region()], [_block(16, 44, 330, 104, [0], "")], "en"
    )

    assert rendered is not None
    with Image.open(io.BytesIO(source)) as before, Image.open(io.BytesIO(rendered)) as after:
        assert before.tobytes() == after.tobytes()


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


def test_translation_never_covers_the_block_below():
    """A translation longer than its box must stop at the box edge.

    The page is too short to grow the box, so the text has to be cut instead
    of running below the paragraph.
    """
    import numpy as np

    source = _source_image()
    block = _block(16, 44, 330, 104, [0], "A much longer translation " * 20)
    # A second block right below leaves no free space to grow into.
    neighbour = _block(16, 108, 330, 156, [], "")
    neighbour_region = {
        "text": "",
        "points": [[16, 108], [330, 108], [330, 156], [16, 156]],
        "left": 16.0,
        "top": 108.0,
        "right": 330.0,
        "bottom": 156.0,
    }

    rendered = image_renderer.render_translated_blocks(
        source, [_region(), neighbour_region], [block, neighbour], "en"
    )

    assert rendered is not None
    with Image.open(io.BytesIO(rendered)) as after:
        dark = np.asarray(after.convert("L")) < 128
    assert not dark[108:, 16:330].any()


def _tall_source() -> bytes:
    """A 420x400 page with one source line near the top."""
    image = Image.new("RGB", (420, 400), color=(255, 255, 255))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except OSError:  # pragma: no cover - headless CI without Arial
        font = ImageFont.load_default()
    draw.text((20, 50), "Xin chao ban", fill=(0, 0, 0), font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_block_box_grows_when_the_translation_needs_more_lines():
    """A longer translation takes the free space below instead of shrinking."""
    import numpy as np

    block = _block(16, 44, 330, 104, [0], "A much longer translation " * 3)

    rendered = image_renderer.render_translated_blocks(
        _tall_source(), [_region()], [block], "en"
    )

    assert rendered is not None
    with Image.open(io.BytesIO(rendered)) as after:
        dark = np.asarray(after.convert("L")) < 128
    # The original box ends at y=104; the grown box draws below it.
    assert dark[110:, :].any()


def test_expand_block_quad_stops_before_the_neighbour_below():
    quad = [[16, 44], [330, 44], [330, 104], [16, 104]]
    blockers = [(16, 200, 330, 240)]

    grown = image_renderer._expand_block_quad(
        quad, "mot ban dich rat dai " * 40, None, 30, blockers, 420, 400
    )

    left, top, right, bottom = image_renderer._bounds(grown)
    assert left == 16 and right == 330
    assert top <= 44
    assert bottom < 200


def test_expand_block_quad_keeps_a_box_that_already_fits():
    quad = [[16, 44], [330, 44], [330, 104], [16, 104]]

    grown = image_renderer._expand_block_quad(quad, "Hello friend", None, 30, [], 420, 400)

    assert grown == quad


def test_expand_block_quad_uses_the_space_above_when_the_below_is_taken():
    """Growth is vertical only and never crosses a neighbouring block."""
    quad = [[16, 260], [330, 260], [330, 320], [16, 320]]
    blockers = [(16, 340, 330, 400)]

    grown = image_renderer._expand_block_quad(
        quad, "mot ban dich rat dai " * 40, None, 60, blockers, 420, 420
    )

    left, top, right, bottom = image_renderer._bounds(grown)
    assert left == 16 and right == 330
    assert top < 260
    assert bottom <= 320


def test_fit_text_marks_the_cut_when_the_minimum_font_still_overflows():
    """The last visible line ends with an ellipsis instead of running over."""
    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    font, lines, line_height, text_height = image_renderer._fit_text(
        draw,
        "Dich mot doan rat dai vao mot hop nho " * 12,
        150,
        24,
        None,
    )

    assert font.size == image_renderer._MIN_FONT_SIZE
    assert text_height <= 24
    assert len(lines) == max(1, 24 // line_height)
    assert lines[-1].endswith("\u2026")
