"""Group recognized text lines into paragraph blocks.

One sentence often wraps across two or more detected lines. Translating each
line on its own cuts the sentence in half, so the OCR route first merges lines
that belong to the same paragraph and translates the merged text as one unit.

The grouping is purely geometric: two lines join when they overlap horizontally
(the same column) and the vertical gap is small compared with the text height.
A line that already ends with sentence punctuation closes the block, so two
separate short paragraphs are not glued together.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

# A wrapped line sits right under the previous one: the gap is a fraction of the
# text height, not a blank paragraph break.
MAX_LINE_GAP_RATIO = 0.8
# Lines must share this share of their horizontal extent to belong together.
MIN_HORIZONTAL_OVERLAP = 0.3
# Only a line that runs to the right margin of the column was wrapped; a short
# line is a list item or heading even when the next line sits close below it.
MARGIN_TOLERANCE_RATIO = 0.1
_SENTENCE_ENDINGS = (".", "!", "?", ":", ";", "。", "！", "？", "：", "…")


def _height(region: dict[str, Any]) -> float:
    return float(region.get("bottom", 0.0)) - float(region.get("top", 0.0))


def _horizontal_overlap(left_a: float, right_a: float, left_b: float, right_b: float) -> float:
    overlap = min(right_a, right_b) - max(left_a, left_b)
    narrowest = min(right_a - left_a, right_b - left_b)
    if narrowest <= 0:
        return 0.0
    return max(0.0, overlap) / narrowest


def _closes_sentence(text: str) -> bool:
    return text.strip().endswith(_SENTENCE_ENDINGS)


def _starts_lowercase(text: str) -> bool:
    """True when the line looks like the continuation of a sentence.

    A wrapped continuation starts mid-sentence, i.e. with a lowercase letter in
    Vietnamese/English, or with a character that has no case at all (CJK,
    digits, punctuation). A capitalised line is a new sentence, a heading or a
    list item.
    """
    stripped = text.strip()
    if not stripped:
        return False
    return not stripped[0].isupper()


def _reaches_right_margin(previous: dict[str, Any], regions: Sequence[dict[str, Any]]) -> bool:
    """True when ``previous`` runs (almost) as far right as the widest line.

    A paragraph continuation exists only when the line above was full: text
    wraps because it hit the right margin. A short line followed by another
    line is a heading or a list item, not a wrapped sentence.
    """
    right_edges = [float(region.get("right", 0.0)) for region in regions]
    left_edges = [float(region.get("left", 0.0)) for region in regions]
    column_right = max(right_edges, default=0.0)
    column_width = column_right - min(left_edges, default=0.0)
    tolerance = max(
        column_width * MARGIN_TOLERANCE_RATIO,
        _height(previous) / 2,
    )
    return float(previous.get("right", 0.0)) >= column_right - tolerance


def _block_from(members: Sequence[dict[str, Any]], indices: Sequence[int]) -> dict[str, Any]:
    left = min(float(member.get("left", 0.0)) for member in members)
    top = min(float(member.get("top", 0.0)) for member in members)
    right = max(float(member.get("right", 0.0)) for member in members)
    bottom = max(float(member.get("bottom", 0.0)) for member in members)
    text = " ".join(str(member.get("text", "")).strip() for member in members).strip()
    text = " ".join(text.split())
    return {
        "text": text,
        "translated_text": "",
        "points": [[left, top], [right, top], [right, bottom], [left, bottom]],
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
        "line_indices": list(indices),
    }


def group_regions_into_blocks(
    regions: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge line regions that form one paragraph into a single block.

    ``regions`` must already be ordered top-to-bottom (the OCR engine returns
    them that way). Every block keeps the union box of its lines plus the index
    of each line it covers, so the caller can still fill per-line translations
    for single-line blocks.
    """
    blocks: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_indices: list[int] = []

    for index, region in enumerate(regions):
        if not current:
            current = [region]
            current_indices = [index]
            continue

        previous = current[-1]
        gap = float(region.get("top", 0.0)) - float(previous.get("bottom", 0.0))
        allowed_gap = MAX_LINE_GAP_RATIO * max(_height(previous), _height(region), 1.0)
        same_column = (
            _horizontal_overlap(
                float(previous.get("left", 0.0)),
                float(previous.get("right", 0.0)),
                float(region.get("left", 0.0)),
                float(region.get("right", 0.0)),
            )
            >= MIN_HORIZONTAL_OVERLAP
        )
        continues = (
            same_column
            and gap <= allowed_gap
            and not _closes_sentence(str(previous.get("text", "")))
            and _reaches_right_margin(previous, regions)
            and _starts_lowercase(str(region.get("text", "")))
        )

        if continues:
            current.append(region)
            current_indices.append(index)
            continue

        blocks.append(_block_from(current, current_indices))
        current = [region]
        current_indices = [index]

    if current:
        blocks.append(_block_from(current, current_indices))
    return blocks


def split_block_translation(
    translation: str, line_texts: Sequence[str]
) -> list[str]:
    """Cut one block translation back over the lines it was translated from.

    Clients that render per-line chips still need a non-empty translation for
    every line of a merged block. Each line receives the share of the sentence
    that matches its share of the source characters, cut on word boundaries.
    Each line keeps at least one word, so a short line never ends up with an
    empty chip even when the line above it is long.
    """
    pieces = [str(text).strip() for text in line_texts]
    if len(pieces) <= 1:
        return [translation.strip()] if pieces else []

    words = translation.split()
    total_source = sum(len(piece) for piece in pieces)
    if not words or total_source <= 0:
        return [""] * len(pieces)

    total_translation = len(" ".join(words))
    result: list[str] = []
    word_index = 0
    consumed_source = 0
    consumed_translation = 0
    for position, piece in enumerate(pieces):
        consumed_source += len(piece)
        is_last = position == len(pieces) - 1
        target_chars = (
            total_translation
            if is_last
            else total_translation * consumed_source / total_source
        )
        # Never eat the words the remaining lines still need.
        limit = len(words) - (len(pieces) - position - 1)
        picked: list[str] = []
        while word_index < limit:
            word = words[word_index]
            added = len(word) + (1 if consumed_translation else 0)
            if picked and consumed_translation + added > target_chars:
                break
            picked.append(word)
            consumed_translation += added
            word_index += 1
        result.append(" ".join(picked))
    return result
