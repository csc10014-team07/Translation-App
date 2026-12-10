"""Unit tests for paragraph grouping of OCR lines (no model required)."""
from __future__ import annotations

from app.models.ocr_blocks import group_regions_into_blocks, split_block_translation


def _region(text: str, left: float, top: float, right: float, bottom: float) -> dict:
    return {
        "text": text,
        "points": [[left, top], [right, top], [right, bottom], [left, bottom]],
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
    }


def test_wrapped_sentence_becomes_one_block():
    regions = [
        _region("Hôm nay trời đẹp, chúng ta đi dạo", 20, 10, 580, 40),
        _region("công viên nhé.", 20, 45, 200, 75),
    ]

    blocks = group_regions_into_blocks(regions)

    assert len(blocks) == 1
    assert blocks[0]["text"] == "Hôm nay trời đẹp, chúng ta đi dạo công viên nhé."
    assert blocks[0]["line_indices"] == [0, 1]
    # Union box covers both lines.
    assert (blocks[0]["left"], blocks[0]["top"]) == (20, 10)
    assert (blocks[0]["right"], blocks[0]["bottom"]) == (580, 75)


def test_sentence_boundary_inside_a_paragraph_stays_one_block():
    """A paragraph that runs past a full stop is still one paragraph."""
    regions = [
        _region("Câu thứ nhất đã xong.", 20, 10, 400, 40),
        _region("Câu thứ hai bắt đầu ở đây.", 20, 45, 400, 75),
    ]

    blocks = group_regions_into_blocks(regions)

    assert len(blocks) == 1
    assert blocks[0]["line_indices"] == [0, 1]
    assert blocks[0]["text"] == "Câu thứ nhất đã xong. Câu thứ hai bắt đầu ở đây."


def test_larger_heading_is_not_glued_to_the_paragraph():
    regions = [
        _region("Heading 1", 20, 10, 260, 55),
        _region("Lorem ipsum dolor sit amet", 20, 60, 380, 90),
    ]

    blocks = group_regions_into_blocks(regions)

    assert [block["line_indices"] for block in blocks] == [[0], [1]]


def test_large_vertical_gap_keeps_blocks_separate():
    regions = [
        _region("Dòng đầu của đoạn một", 20, 10, 400, 40),
        _region("Dòng của đoạn khác", 20, 200, 400, 230),
    ]

    blocks = group_regions_into_blocks(regions)

    assert len(blocks) == 2


def test_different_columns_are_not_merged():
    regions = [
        _region("Cột bên trái", 10, 10, 250, 40),
        _region("Cột bên phải", 400, 45, 700, 75),
    ]

    blocks = group_regions_into_blocks(regions)

    assert len(blocks) == 2


def test_single_line_block_keeps_its_index():
    regions = [_region("Chỉ một dòng", 30, 60, 300, 90)]

    blocks = group_regions_into_blocks(regions)

    assert len(blocks) == 1
    assert blocks[0]["line_indices"] == [0]
    assert blocks[0]["text"] == "Chỉ một dòng"


def test_empty_regions_return_no_blocks():
    assert group_regions_into_blocks([]) == []


def test_short_line_does_not_merge_with_the_line_below():
    """A list item or heading is short, so it never reached the right margin."""
    regions = [
        _region("QUAN CA PHE SAI GON", 20, 10, 210, 40),
        _region("Ca phe sua da dac biet: 35.000 VND", 20, 45, 400, 75),
        _region("Tra dao cam sa: 45.000 VND", 20, 80, 350, 110),
    ]

    blocks = group_regions_into_blocks(regions)

    assert [block["line_indices"] for block in blocks] == [[0], [1], [2]]


def test_split_block_translation_fills_every_line():
    pieces = split_block_translation(
        "Today the weather is beautiful, let us walk in the park.",
        ["Hôm nay trời đẹp, chúng ta đi dạo", "công viên nhé."],
    )

    assert len(pieces) == 2
    assert all(piece for piece in pieces)
    # Every word survives the split, in order.
    assert " ".join(pieces).split() == (
        "Today the weather is beautiful, let us walk in the park.".split()
    )


def test_split_block_translation_single_line_returns_full_sentence():
    assert split_block_translation("Xin chào", ["Xin chào"]) == ["Xin chào"]
    assert split_block_translation("Xin chào", []) == []


def test_split_block_translation_fills_every_line_of_a_four_line_block():
    translation = (
        "Today the weather is beautiful, let us walk in the park. "
        "The listed price already includes value added tax."
    )

    pieces = split_block_translation(
        translation,
        [
            "Hôm nay trời đẹp; chúng ta đi",
            "dạo công viên nhé. Giá niêm",
            "yết đã bao gồm thuế giá trị",
            "gia tăng.",
        ],
    )

    assert len(pieces) == 4
    assert all(piece for piece in pieces)
    assert " ".join(pieces).split() == translation.split()


def test_split_block_translation_handles_empty_translation():
    assert split_block_translation("", ["dòng một", "dòng hai"]) == ["", ""]
