"""Render a translated image: erase the source text, draw the translation.

This is the last stage of the image pipeline. The boxes produced by the OCR
adapter mark every text line; the renderer fills those regions with the
surrounding background (OpenCV inpainting) and draws the translated text back
inside the same area with a colour and size that fit the original layout.

Paragraph blocks are rendered as one box: every line of the block is inpainted,
then the whole translated paragraph is drawn inside the block's union box. That
keeps a wrapped sentence together instead of cutting it into per-line fragments.
When the translation needs more lines than the source had, the block box grows
into the free space above or below it (stopping before the next block), and
only cuts the text with an ellipsis when the page has no room left.

All heavy imports (numpy, Pillow, OpenCV) happen inside the function so the
API module can be imported on machines without the OCR stack installed. A
failure here is never fatal: the caller keeps the OCR/translation result.
"""
from __future__ import annotations

import io
import logging
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_CJK_LANGUAGES = frozenset({"zh", "ja", "ko", "chinese", "japanese", "korean"})
_MIN_FONT_SIZE = 6
_MAX_FONT_SIZE = 96
_INPAINT_RADIUS_RATIO = 0.005
_MAX_INPAINT_RADIUS = 7
# A box this small cannot hold a readable translation, so it is left blank.
_MIN_BOX_SIDE = 4

_FONT_DIRS = (
    "C:/Windows/Fonts",
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    str(Path.home() / ".fonts"),
    "/System/Library/Fonts",
    "/Library/Fonts",
)

_LATIN_FONTS = (
    "arial.ttf",
    "segoeui.ttf",
    "tahoma.ttf",
    "DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "NotoSans-Regular.ttf",
    "NotoSansDisplay-Regular.ttf",
    "Helvetica.ttc",
)
_CJK_FONTS = (
    "msyh.ttc",
    "msyhl.ttc",
    "simhei.ttf",
    "simsun.ttc",
    "NotoSansCJK-Regular.ttc",
    "NotoSansSC-Regular.otf",
    "NotoSansJP-Regular.otf",
    "wqy-zenhei.ttc",
    "PingFang.ttc",
)


def _contains_cjk(text: str) -> bool:
    return any(
        0x3040 <= ord(char) <= 0x30FF or 0x4E00 <= ord(char) <= 0x9FFF
        for char in text
    )


@lru_cache(maxsize=1)
def _available_font_files() -> dict[str, str]:
    """Map lower-case font file names to full paths once per process."""
    found: dict[str, str] = {}
    for directory in _FONT_DIRS:
        root = Path(directory)
        if not root.is_dir():
            continue
        try:
            entries = root.rglob("*")
        except OSError:  # pragma: no cover - unreadable system font dirs
            continue
        for entry in entries:
            if entry.suffix.lower() not in {".ttf", ".otf", ".ttc"}:
                continue
            found.setdefault(entry.name.lower(), str(entry))
    return found


def _find_font_path(target_language: str, text: str = "") -> str | None:
    """Return a font file able to draw ``text`` in ``target_language``."""
    wants_cjk = target_language.strip().lower() in _CJK_LANGUAGES or _contains_cjk(text)
    candidates = _CJK_FONTS + _LATIN_FONTS if wants_cjk else _LATIN_FONTS + _CJK_FONTS
    available = _available_font_files()
    for name in candidates:
        path = available.get(name.lower())
        if path:
            return path
    return None


@lru_cache(maxsize=64)
def _load_font(font_path: str | None, size: int):
    from PIL import ImageFont

    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except Exception:  # noqa: BLE001 - a broken font file falls back to default
            logger.debug("Could not load font %s", font_path, exc_info=True)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1 has no size argument
        return ImageFont.load_default()


def _region_quad(
    region: Mapping[str, Any], width: int, height: int
) -> list[list[int]] | None:
    """Return the region polygon as integer points clamped to the image."""
    points = region.get("points") or []
    quad: list[list[float]] = []
    try:
        for point in points:
            quad.append([float(point[0]), float(point[1])])
    except (TypeError, ValueError, IndexError):
        quad = []
    if len(quad) != 4:
        left = float(region.get("left", 0.0))
        top = float(region.get("top", 0.0))
        right = float(region.get("right", 0.0))
        bottom = float(region.get("bottom", 0.0))
        quad = [[left, top], [right, top], [right, bottom], [left, bottom]]
    clamped = [
        [min(width - 1, max(0, int(x))), min(height - 1, max(0, int(y)))]
        for x, y in quad
    ]
    xs = [point[0] for point in clamped]
    ys = [point[1] for point in clamped]
    if max(xs) - min(xs) < _MIN_BOX_SIDE or max(ys) - min(ys) < _MIN_BOX_SIDE:
        return None
    return clamped


def _text_colour(pixels, quad: list[list[int]]) -> tuple[int, int, int]:
    """Pick black or white text by the median brightness inside the box."""
    import numpy as np

    try:
        ys = [point[1] for point in quad]
        xs = [point[0] for point in quad]
        crop = pixels[min(ys) : max(ys) + 1, min(xs) : max(xs) + 1]
        if crop.size == 0:
            return (0, 0, 0)
        luminance = crop[..., 0] * 0.299 + crop[..., 1] * 0.587 + crop[..., 2] * 0.114
        median = float(np.median(luminance))
    except Exception:  # noqa: BLE001 - colour choice must never fail the render
        return (0, 0, 0)
    # Dark background (median low) needs light text and the other way around.
    return (255, 255, 255) if median < 110 else (0, 0, 0)


def _wrap_text(draw, text: str, font, max_width: int) -> list[str]:
    """Greedy word wrap that also splits words wider than the box."""
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        lines.append(current)
        current = word
    lines.append(current)

    result: list[str] = []
    for line in lines:
        if draw.textlength(line, font=font) <= max_width:
            result.append(line)
            continue
        chunk = ""
        for char in line:
            if chunk and draw.textlength(chunk + char, font=font) > max_width:
                result.append(chunk)
                chunk = char
            else:
                chunk += char
        if chunk:
            result.append(chunk)
    return result


def _ellipsize(draw, text: str, font, max_width: int) -> str:
    """Shorten ``text`` so it fits ``max_width`` and ends with an ellipsis."""
    ellipsis = "\u2026"
    trimmed = text.rstrip()
    while trimmed and draw.textlength(f"{trimmed}{ellipsis}", font=font) > max_width:
        trimmed = trimmed[:-1].rstrip()
    return f"{trimmed}{ellipsis}" if trimmed else ""


def _fit_text(
    draw,
    text: str,
    box_width: int,
    box_height: int,
    font_path: str | None,
    max_size: int = _MAX_FONT_SIZE,
) -> tuple[Any, list[str], int, int]:
    """Shrink the font until the wrapped translation fits inside the box.

    A translation can be far longer than the source line (for example a short
    Chinese label rendered into Vietnamese). When even the smallest readable
    size needs more lines than the box holds, the extra lines are dropped and
    the last visible line ends with an ellipsis instead of running below the
    box.
    """
    size = max(_MIN_FONT_SIZE, min(max_size, int(box_height * 0.9)))
    font = _load_font(font_path, size)
    lines = _wrap_text(draw, text, font, box_width)
    line_height = max(1, int(size * 1.2))
    while size > _MIN_FONT_SIZE and (
        not lines or len(lines) * line_height > box_height
    ):
        size -= 1
        font = _load_font(font_path, size)
        lines = _wrap_text(draw, text, font, box_width)
        line_height = max(1, int(size * 1.2))
    visible = max(1, box_height // line_height)
    if len(lines) > visible:
        lines = lines[:visible]
        lines[-1] = _ellipsize(draw, lines[-1], font, box_width)
        lines = [line for line in lines if line]
    return font, lines, line_height, len(lines) * line_height


def _bounds(quad: list[list[int]]) -> tuple[int, int, int, int]:
    """Return the axis-aligned bounds (left, top, right, bottom) of a quad."""
    xs = [point[0] for point in quad]
    ys = [point[1] for point in quad]
    return min(xs), min(ys), max(xs), max(ys)


def _columns_overlap(
    left_a: int, right_a: int, left_b: int, right_b: int
) -> bool:
    return min(right_a, right_b) > max(left_a, left_b)


def _expand_block_quad(
    quad: list[list[int]],
    text: str,
    font_path: str | None,
    max_size: int,
    blockers: Sequence[tuple[int, int, int, int]],
    width: int,
    height: int,
) -> list[list[int]]:
    """Grow a block box when its translation needs more room than the lines had.

    A short source line translated into a longer language keeps the same font
    size but needs more lines. The box grows downward first, then upward, and
    stops at the nearest block in the same columns so the paragraphs never
    overlap. When the free space is still not enough the caller falls back to
    shrinking and cutting the text.

    Args:
        quad: The union box of the block's source lines.
        text: The translated paragraph, already whitespace-collapsed.
        font_path: Font used for the measurement.
        max_size: Font cap taken from the source line height.
        blockers: Bounds of every other block, including blocks that keep their
            source text.
        width: Image width.
        height: Image height.

    Returns:
        The box to draw in: the input quad when it already fits.
    """
    from PIL import Image, ImageDraw

    left, top, right, bottom = _bounds(quad)
    box_width = right - left
    if box_width < _MIN_BOX_SIDE or bottom - top < _MIN_BOX_SIDE:
        return quad
    size = max(_MIN_FONT_SIZE, min(max_size, int((bottom - top) * 0.9)))
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font = _load_font(font_path, size)
    line_height = max(1, int(size * 1.2))
    needed = len(_wrap_text(draw, text, font, box_width)) * line_height
    if needed <= bottom - top:
        return quad

    margin = max(2, line_height // 2)
    down_limit = height - 1
    up_limit = 0
    for other_left, other_top, other_right, other_bottom in blockers:
        if not _columns_overlap(left, right, other_left, other_right):
            continue
        if other_top >= bottom:
            down_limit = min(down_limit, other_top - margin)
        elif other_bottom <= top:
            up_limit = max(up_limit, other_bottom + margin)

    # Keep the original extent: a neighbour can sit closer than the margin.
    down_limit = max(bottom, min(down_limit, height - 1))
    up_limit = min(top, max(up_limit, 0))

    new_top = top
    new_bottom = min(down_limit, bottom + needed - (bottom - top))
    if new_bottom - new_top < needed:
        new_top = max(up_limit, top - (needed - (new_bottom - new_top)))
    if new_top == top and new_bottom == bottom:
        return quad
    return [[left, new_top], [right, new_top], [right, new_bottom], [left, new_bottom]]


def _draw_region(
    image,
    text: str,
    quad: list[list[int]],
    font_path: str | None,
    colour: tuple[int, int, int],
    max_size: int = _MAX_FONT_SIZE,
    *,
    anchor_quad: list[list[int]] | None = None,
) -> None:
    """Draw ``text`` wrapped inside ``quad``, clipped to the box edges.

    ``anchor_quad`` is the box the text was translated from. When the drawing
    box grew to hold a longer translation, the text stays lined up with the
    original lines instead of drifting to the middle of the free space.
    """
    from PIL import Image, ImageDraw

    xs = [point[0] for point in quad]
    ys = [point[1] for point in quad]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    box_width = right - left
    box_height = bottom - top
    if box_width < _MIN_BOX_SIDE or box_height < _MIN_BOX_SIDE:
        return
    draw = ImageDraw.Draw(image)
    font, lines, line_height, text_height = _fit_text(
        draw, text, box_width, box_height, font_path, max_size
    )
    if not lines:
        return
    y = max(0, (box_height - text_height) // 2)
    if anchor_quad is not None:
        anchor_top, anchor_bottom = _bounds(anchor_quad)[1], _bounds(anchor_quad)[3]
        anchored = (anchor_top - top) + max(0, (anchor_bottom - anchor_top - text_height) // 2)
        y = min(max(0, anchored), max(0, box_height - text_height))
    # Paint on a box-sized layer: glyph ascenders and descenders are cut at the
    # box edge instead of covering the lines below the paragraph.
    layer = Image.new("RGBA", (box_width, box_height), (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    spacing = max(0, line_height - getattr(font, "size", line_height))
    layer_draw.multiline_text(
        (0, y),
        "\n".join(lines),
        font=font,
        fill=(*colour, 255),
        spacing=spacing,
        align="left",
    )
    image.paste(layer, (left, top), layer)


def render_translated_image(
    image_bytes: bytes,
    regions: Sequence[Mapping[str, Any]],
    translations: Sequence[str],
    target_language: str = "en",
    *,
    font_path: str | None = None,
) -> bytes | None:
    """Erase every detected line and draw its translation in the same box.

    Args:
        image_bytes: Source image bytes (already EXIF-corrected by the route).
        regions: OCR regions with ``points`` and bounds, aligned with
            ``translations``.
        translations: One translated string per region. Empty strings skip a box.
        target_language: Target language code, used to pick a suitable font.
        font_path: Optional explicit TrueType/OpenType font path.

    Returns:
        PNG bytes, or ``None`` when the image cannot be rendered.
    """
    try:
        import cv2
        import numpy as np
        from PIL import Image
    except Exception as exc:  # noqa: BLE001 - renderer is a best-effort stage
        logger.warning("Image renderer dependencies unavailable: %s", exc)
        return None

    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            rgb = np.asarray(source.convert("RGB"))
        height, width = rgb.shape[:2]
        if width < _MIN_BOX_SIDE or height < _MIN_BOX_SIDE:
            return None

        quads = [_region_quad(region, width, height) for region in regions]
        mask = np.zeros((height, width), dtype=np.uint8)
        for quad, translation in zip(quads, translations, strict=False):
            # Keep the source text when a region has no translation.
            if quad is not None and str(translation).strip():
                cv2.fillPoly(mask, [np.array(quad, dtype=np.int32)], 255)

        canvas = rgb
        if mask.any():
            radius = max(2, min(_MAX_INPAINT_RADIUS, int(min(width, height) * _INPAINT_RADIUS_RATIO)))
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            inpainted = cv2.inpaint(bgr, mask, radius, cv2.INPAINT_TELEA)
            canvas = cv2.cvtColor(inpainted, cv2.COLOR_BGR2RGB)

        rendered = Image.fromarray(canvas)
        for quad, translation in zip(quads, translations, strict=False):
            text = " ".join(str(translation).split())
            if quad is None or not text:
                continue
            selected_font = font_path or _find_font_path(target_language, text)
            colour = _text_colour(rgb, quad)
            _draw_region(rendered, text, quad, selected_font, colour)

        output = io.BytesIO()
        rendered.save(output, format="PNG")
        return output.getvalue()
    except Exception as exc:  # noqa: BLE001 - never fail the request for a render
        logger.warning("Translated image rendering failed: %s", exc)
        return None


def render_translated_blocks(
    image_bytes: bytes,
    regions: Sequence[Mapping[str, Any]],
    blocks: Sequence[Mapping[str, Any]],
    target_language: str = "en",
    *,
    font_path: str | None = None,
) -> bytes | None:
    """Erase each paragraph and draw its translation inside one block box.

    A block whose translation needs more lines than its source box grows into
    the free space above or below it, but never over another block; the font
    stays capped at the source line height.

    Args:
        image_bytes: Source image bytes (already EXIF-corrected by the route).
        regions: The detected line regions, in the same order the blocks index.
        blocks: Paragraph blocks with ``translated_text``, union bounds and
            ``line_indices`` pointing at ``regions``. A block with an empty
            translation keeps its source text.
        target_language: Target language code, used to pick a suitable font.
        font_path: Optional explicit TrueType/OpenType font path.

    Returns:
        PNG bytes, or ``None`` when the image cannot be rendered.
    """
    try:
        import cv2
        import numpy as np
        from PIL import Image
    except Exception as exc:  # noqa: BLE001 - renderer is a best-effort stage
        logger.warning("Image renderer dependencies unavailable: %s", exc)
        return None

    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            rgb = np.asarray(source.convert("RGB"))
        height, width = rgb.shape[:2]
        if width < _MIN_BOX_SIDE or height < _MIN_BOX_SIDE:
            return None

        mask = np.zeros((height, width), dtype=np.uint8)
        prepared: list[tuple[int, list[list[int]], str, int]] = []
        occupied: list[tuple[int, int, int, int] | None] = []
        for block_index, block in enumerate(blocks):
            quad = _region_quad(block, width, height)
            occupied.append(_bounds(quad) if quad is not None else None)
            text = " ".join(str(block.get("translated_text", "")).split())
            if quad is None or not text:
                continue
            # Inpaint only the pixels that held source glyphs: the blank space
            # between the lines belongs to the background.
            members = []
            for index in block.get("line_indices") or []:
                if not isinstance(index, int) or not 0 <= index < len(regions):
                    continue
                member = _region_quad(regions[index], width, height)
                if member is not None:
                    members.append(member)
            if not members:
                continue
            for member in members:
                cv2.fillPoly(mask, [np.array(member, dtype=np.int32)], 255)
            prepared.append((block_index, quad, text, len(members)))

        canvas = rgb
        if mask.any():
            radius = max(2, min(_MAX_INPAINT_RADIUS, int(min(width, height) * _INPAINT_RADIUS_RATIO)))
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            inpainted = cv2.inpaint(bgr, mask, radius, cv2.INPAINT_TELEA)
            canvas = cv2.cvtColor(inpainted, cv2.COLOR_BGR2RGB)

        rendered = Image.fromarray(canvas)
        for block_index, quad, text, member_count in prepared:
            top = min(point[1] for point in quad)
            bottom = max(point[1] for point in quad)
            # Cap the font at the source line height, so a three-line paragraph
            # does not get text as tall as the whole block.
            max_size = max(_MIN_FONT_SIZE, (bottom - top) // max(1, member_count))
            selected_font = font_path or _find_font_path(target_language, text)
            # A longer translation gets more room when the page has free space,
            # instead of shrinking to the minimum size right away.
            blockers = [
                bounds
                for other, bounds in enumerate(occupied)
                if other != block_index and bounds is not None
            ]
            placed = _expand_block_quad(
                quad, text, selected_font, max_size, blockers, width, height
            )
            occupied[block_index] = _bounds(placed)
            colour = _text_colour(rgb, quad)
            _draw_region(
                rendered,
                text,
                placed,
                selected_font,
                colour,
                max_size=max_size,
                anchor_quad=quad,
            )

        output = io.BytesIO()
        rendered.save(output, format="PNG")
        return output.getvalue()
    except Exception as exc:  # noqa: BLE001 - never fail the request for a render
        logger.warning("Translated block rendering failed: %s", exc)
        return None
