"""Route tests for paragraph blocks in POST /api/ocr.

These tests drive the route with fakes: no OCR weights and no translation
model are loaded, so they check the mapping from lines to translated blocks
(including the source-language hint that selects the recognizer).
"""
from __future__ import annotations

import io

from app.api.deps import dep_model_manager
from app.api.routes.ocr import router as ocr_router
from fastapi import FastAPI
from PIL import Image
from starlette.testclient import TestClient


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 120), color=(255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _region(text: str, left: float, top: float, right: float, bottom: float) -> dict:
    return {
        "text": text,
        "points": [[left, top], [right, top], [right, bottom], [left, bottom]],
        "left": left,
        "top": top,
        "right": right,
        "bottom": bottom,
    }


class _FakeOcr:
    """Returns fixed regions and records the language hint it received."""

    def __init__(self, regions: list[dict]) -> None:
        self.regions = regions
        self.language_hints: list[str | None] = []

    def extract_text_regions(
        self, image_input: bytes, language_hint: str | None = None
    ) -> tuple[str, str, list[dict]]:
        self.language_hints.append(language_hint)
        text = " ".join(region["text"] for region in self.regions)
        return text, "vi", self.regions


class _FakeTranslation:
    """Marks every unit it translates, so the mapping stays visible."""

    def translate_lines(self, lines, **_kwargs) -> list[str]:
        return [f"[{line}]" for line in lines]

    def translate(self, text: str, **_kwargs) -> str:
        return f"[{text}]"


class _FakeManager:
    _is_started = True

    def __init__(self, ocr: _FakeOcr, translation: _FakeTranslation | None = None) -> None:
        self.ocr = ocr
        self.translation = translation or _FakeTranslation()

    async def get_ocr(self):
        return self.ocr

    async def get_translation(self):
        return self.translation


def _client(manager: _FakeManager) -> TestClient:
    api = FastAPI()
    api.include_router(ocr_router, prefix="/api")
    api.dependency_overrides[dep_model_manager] = lambda: manager
    return TestClient(api)


def _post(manager: _FakeManager, data: dict | None = None):
    files = {"image": ("page.png", _png_bytes(), "image/png")}
    return _client(manager).post(
        "/api/ocr",
        files=files,
        data=data or {"target_language": "en", "source_language": "vi"},
    )


def test_wrapped_lines_become_one_block_with_one_translation():
    ocr = _FakeOcr(
        [
            _region("Hôm nay trời đẹp, chúng ta đi dạo", 20, 10, 580, 40),
            _region("công viên nhé.", 20, 45, 200, 75),
        ]
    )

    body = _post(_FakeManager(ocr)).json()

    assert len(body["blocks"]) == 1
    block = body["blocks"][0]
    assert block["text"] == "Hôm nay trời đẹp, chúng ta đi dạo công viên nhé."
    assert block["translated_text"] == (
        "[Hôm nay trời đẹp, chúng ta đi dạo công viên nhé.]"
    )
    assert block["line_indices"] == [0, 1]
    # Every line of the block still carries a piece of the translation, so
    # clients that only read ``lines`` keep showing a chip.
    assert all(line["translated_text"] for line in body["lines"])
    assert " ".join(line["translated_text"] for line in body["lines"]) == (
        block["translated_text"]
    )


def test_sentences_in_one_paragraph_share_a_block():
    ocr = _FakeOcr(
        [
            _region("Câu thứ nhất đã xong.", 20, 10, 400, 40),
            _region("Câu thứ hai bắt đầu ở đây.", 20, 45, 400, 75),
        ]
    )

    body = _post(_FakeManager(ocr)).json()

    assert [block["line_indices"] for block in body["blocks"]] == [[0, 1]]
    block = body["blocks"][0]
    assert block["text"] == "Câu thứ nhất đã xong. Câu thứ hai bắt đầu ở đây."
    assert block["translated_text"] == f"[{block['text']}]"
    # Older clients that only read ``lines`` still get every word.
    assert " ".join(line["translated_text"] for line in body["lines"]) == (
        block["translated_text"]
    )


def test_paragraph_break_keeps_blocks_apart():
    ocr = _FakeOcr(
        [
            _region("Đoạn thứ nhất.", 20, 10, 380, 35),
            _region("Đoạn thứ hai.", 20, 80, 380, 105),
        ]
    )

    body = _post(_FakeManager(ocr)).json()

    assert [block["line_indices"] for block in body["blocks"]] == [[0], [1]]


def test_source_language_is_forwarded_to_the_recognizer():
    ocr = _FakeOcr([_region("Xin chào", 20, 10, 200, 40)])

    _post(_FakeManager(ocr), {"target_language": "en", "source_language": "zh"})

    assert ocr.language_hints == ["zh"]


def test_adapter_without_language_hint_still_works():
    """Older adapters and doubles only accept the image bytes."""

    class _LegacyOcr:
        def extract_text_regions(self, image_input: bytes):
            return "Xin chào", "vi", [_region("Xin chào", 20, 10, 200, 40)]

    body = _post(_FakeManager(_LegacyOcr())).json()

    assert body["lines"][0]["text"] == "Xin chào"


def test_lines_still_match_boxes():
    ocr = _FakeOcr(
        [
            _region("Dòng một", 20, 10, 300, 40),
            _region("Dòng hai", 20, 45, 300, 75),
            _region("Dòng ba", 20, 80, 300, 110),
        ]
    )

    body = _post(_FakeManager(ocr)).json()

    assert len(body["lines"]) == len(body["boxes"]) == 3
    assert all(line["translated_text"] for line in body["lines"])
