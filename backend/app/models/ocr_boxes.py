"""Detection-box geometry shared by every recognition path.

PP-OCRv6 returns boxes as four-corner quads in pixel coordinates. These helpers
turn a quad into an upright line crop and repair the one artefact the detector
produces: when an image is small enough for the detector to upscale it (short
side under ~736 px), a single line can come back as several overlapping chunks.
Reading each chunk repeats the words they share ("Quán cà p" + "phê s" +
"sữa đá"), so overlapping chunks on one line are merged into one line box.

The same helpers serve Vietnamese (VietOCR crops one box at a time) and every
other language (PP-OCRv6 re-reads the merged crop), so the repair behaves the
same whichever recognizer reads the line.
"""
from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations
from typing import Any

# Detection boxes hug the glyphs; a small margin keeps accents from being cut.
CROP_PADDING_RATIO = 0.06
_MIN_CROP_SIDE = 4
# Two boxes belong to the same line when their vertical overlap covers at least
# this share of the shorter box. Splits caused by detector upscaling overlap far
# more than half; separate lines sitting close together overlap far less.
_SAME_LINE_OVERLAP_RATIO = 0.5


def box_rect(points: Any) -> tuple[float, float, float, float] | None:
    """Return the axis-aligned bounds of one four-corner box."""
    try:
        quad = [(float(point[0]), float(point[1])) for point in points]
    except (TypeError, ValueError):
        return None
    if len(quad) != 4:
        return None
    xs = [point[0] for point in quad]
    ys = [point[1] for point in quad]
    return min(xs), min(ys), max(xs), max(ys)


def same_line(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    """True when the boxes sit on one text line, judged by vertical overlap."""
    overlap = min(first[3], second[3]) - max(first[1], second[1])
    if overlap <= 0:
        return False
    shortest = min(first[3] - first[1], second[3] - second[1])
    return shortest > 0 and overlap / shortest >= _SAME_LINE_OVERLAP_RATIO


def boxes_join(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    """True when two boxes are one line split apart, i.e. they share pixels in x."""
    if not same_line(first, second):
        return False
    horizontal_overlap = min(first[2], second[2]) - max(first[0], second[0])
    return horizontal_overlap > 0


def group_same_line_boxes(boxes: Sequence[Any]) -> list[list[int]]:
    """Group box indices that belong to one line, in reading order.

    Boxes that cannot be parsed are left out of every group. A group with one
    index means that box was already a whole line.
    """
    rects = {}
    for index, box in enumerate(boxes or []):
        rect = box_rect(box)
        if rect is not None:
            rects[index] = rect

    parent = {index: index for index in rects}

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first, second in combinations(rects, 2):
        if boxes_join(rects[first], rects[second]):
            parent[find(second)] = find(first)

    merged: dict[int, list[int]] = {}
    for index in sorted(rects):
        merged.setdefault(find(index), []).append(index)
    # Sorting by the first index keeps the original top-to-bottom, left-to-right
    # order the detector produced.
    return [merged[root] for root in sorted(merged, key=lambda root: merged[root][0])]


def union_quad(boxes: Sequence[Any], group: Sequence[int]) -> list[list[float]] | None:
    """Axis-aligned quad covering every box of ``group``."""
    rects = [box_rect(boxes[index]) for index in group]
    usable = [rect for rect in rects if rect is not None]
    if not usable:
        return None
    left = min(rect[0] for rect in usable)
    top = min(rect[1] for rect in usable)
    right = max(rect[2] for rect in usable)
    bottom = max(rect[3] for rect in usable)
    return [[left, top], [right, top], [right, bottom], [left, bottom]]


def merge_same_line_boxes(boxes: Sequence[Any]) -> list[list[list[float]]]:
    """Replace boxes that share a line by one box covering all of them."""
    merged = []
    for group in group_same_line_boxes(boxes):
        quad = union_quad(boxes, group)
        if quad is not None:
            merged.append(quad)
    return merged


def crop_quad(
    rgb: Any, points: Sequence[Sequence[float]], padding_ratio: float = CROP_PADDING_RATIO
) -> Any:
    """Straighten one detected quadrilateral into an upright line crop.

    ``rgb`` is an RGB numpy array; the returned crop keeps that channel order.
    """
    import cv2
    import numpy as np

    try:
        quad = np.array(points, dtype=np.float32)
    except (TypeError, ValueError):
        return None
    if quad.shape != (4, 2):
        return None

    center = quad.mean(axis=0)
    quad = (quad - center) * (1 + padding_ratio) + center
    width = int(
        max(np.linalg.norm(quad[0] - quad[1]), np.linalg.norm(quad[2] - quad[3]))
    )
    height = int(
        max(np.linalg.norm(quad[0] - quad[3]), np.linalg.norm(quad[1] - quad[2]))
    )
    if width < _MIN_CROP_SIDE or height < _MIN_CROP_SIDE:
        return None

    target = np.float32(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]
    )
    matrix = cv2.getPerspectiveTransform(quad, target)
    return cv2.warpPerspective(
        rgb, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE
    )
