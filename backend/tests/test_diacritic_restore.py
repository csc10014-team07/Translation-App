"""Tests for Vietnamese diacritic restoration on top of PP-OCRv6 output.

The PP-OCRv6 multilingual recognizer cannot emit 44 of the 67 Vietnamese
letters, so its raw output loses marks and sometimes the accented letter
itself. These tests pin the guard that decides whether an LLM answer may
replace the OCR line.
"""
from __future__ import annotations

import pytest
from app.models.translation_adapter import TranslationAdapter


class _StubAdapter(TranslationAdapter):
    """TranslationAdapter with a scripted LLM answer and no model loading."""

    def __init__(self, answer: str) -> None:
        super().__init__()
        self.answer = answer
        self.prompts: list[str] = []
        self._llm = object()

    def load(self) -> None:  # pragma: no cover - nothing to load
        return None

    def _generate(self, prompt: str, *, stream: bool = False):
        self.prompts.append(prompt)
        return {"choices": [{"text": self.answer}]}


@pytest.mark.parametrize(
    ("ocr_line", "restored"),
    [
        ("sa ngưi đưng", "sữa người đường"),
        ("Trưng khe đp", "Trường khỏe đẹp"),
        ("Hà Ni Vit Nam", "Hà Nội Việt Nam"),
        ("ph bánh mì", "phở bánh mì"),
        ("Ting Vit có du", "Tiếng Việt có dấu"),
        ("Giá 35.000 VND", "Giá 35.000 VND"),
    ],
)
def test_restore_only_accepts_mangled_vietnamese(ocr_line, restored):
    assert TranslationAdapter._is_restore_only(ocr_line, restored) is True


@pytest.mark.parametrize(
    ("ocr_line", "candidate"),
    [
        ("Xin chao ban", "Hello friend"),
        ("Giá 35.000 VND", "Price 35,000 VND"),
        ("ph bánh mì", "bread and noodles"),
        ("Quán cà phê", ""),
        ("Hà Ni", "Hanoi travel guide"),
        ("Giá 35.000 VND", "35.000 VND"),
    ],
)
def test_restore_only_rejects_translations_and_rewrites(ocr_line, candidate):
    assert TranslationAdapter._is_restore_only(ocr_line, candidate) is False


@pytest.mark.parametrize(
    ("ocr_line", "restored"),
    [
        ("Quán cà phê s sũa đá", "Quán cà phê sữa đá"),
        ("Trưng đi hc Bách k khoa Hà Ni", "Trường đại học Bách khoa Hà Nội"),
        ("Ph bò tái r nm gu", "Phở bò tái nạm gầu"),
        ("Khuyn mãi gim giá 20%", "Khuyến mãi giảm giá 20%"),
        ("Bánh n mì thit nưng", "Bánh mì thịt nướng"),
        ("Đưòng Nguyn Huê, Qun", "Đường Nguyễn Huệ, Quận 1"),
        ("Ting Vit có du", "Tiếng Việt có dấu"),
        ("Không hút thuc lá", "Không hút thuốc lá"),
        ("Đưng Nguyn Hu, Q Qun 1", "Đường Nguyễn Huệ, Quận 1"),
        ("Ph bò tái nm 1 gu", "Phở bò tái nạm gầu"),
    ],
)
def test_restore_only_accepts_real_ppocrv6_output(ocr_line, restored):
    """Lines captured from the real PP-OCRv6 medium model, not hand-written."""
    assert TranslationAdapter._is_restore_only(ocr_line, restored) is True


@pytest.mark.parametrize(
    ("ocr_line", "restored"),
    [
        ("M a 8:00 -22:00", "Mở cửa 8:00 - 22:00"),
        ("M ca 8:00 22:00", "Mở cửa 8:00 - 22:00"),
    ],
)
def test_restore_only_rejects_lines_the_reader_destroyed(ocr_line, restored):
    """Two vowels collapsed into one letter: too little is left to trust a fix."""
    assert TranslationAdapter._is_restore_only(ocr_line, restored) is False


def test_restore_replaces_lines_with_restored_spelling():
    adapter = _StubAdapter("[1] sữa người đường\n[2] Giá 35.000 VND")

    result = adapter.restore_vietnamese_diacritics(["sa ngưi đưng", "Giá 35.000 VND"])

    assert result == ["sữa người đường", "Giá 35.000 VND"]


def test_restore_keeps_ocr_text_when_model_translates():
    adapter = _StubAdapter("[1] Milk with sugar\n[2] Price 35,000 VND")

    result = adapter.restore_vietnamese_diacritics(["sa ngưi đưng", "Giá 35.000 VND"])

    assert result == ["sa ngưi đưng", "Giá 35.000 VND"]


def test_restore_keeps_ocr_text_on_line_count_mismatch():
    adapter = _StubAdapter("[1] sữa người đường")

    result = adapter.restore_vietnamese_diacritics(["sa ngưi đưng", "Giá 35.000 VND"])

    assert result == ["sa ngưi đưng", "Giá 35.000 VND"]


def test_restore_skips_blank_lines_without_calling_the_model():
    adapter = _StubAdapter("[1] bất ngờ")

    result = adapter.restore_vietnamese_diacritics(["", "   ", ""])

    assert result == ["", "", ""]
    assert adapter.prompts == []


def test_restore_prompt_asks_for_exact_line_count():
    adapter = _StubAdapter("")
    prompt = adapter.build_diacritic_restore_prompt(["sa ngưi đưng", "Hà Ni"])

    assert "Xuất đúng 2 dòng" in prompt
    assert "[1] sa ngưi đưng" in prompt
    assert "[2] Hà Ni" in prompt
    assert "không phải trình dịch" in prompt
