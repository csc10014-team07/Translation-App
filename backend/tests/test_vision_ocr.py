"""Vision-OCR path: TranslateGemma vision is the only OCR engine."""
from __future__ import annotations

import io

import app.api.routes.ocr as ocr_route
import pytest
from app.api.deps import dep_model_manager
from app.core.config import settings
from app.main import app
from app.models.translation_adapter import TranslationAdapter
from PIL import Image
from starlette.testclient import TestClient


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 40), color=(255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


class _FakeVisionTranslation:
    """Stands in for TranslationAdapter with a loaded mmproj."""

    def __init__(
        self,
        *,
        text: str = "こんにちは世界",
        translated: str = "Xin chào thế giới",
        error: Exception | None = None,
        vision_available: bool = True,
    ) -> None:
        self.text = text
        self.translated = translated
        self.error = error
        self.vision_available = vision_available
        self.seen_images: list[tuple[bytes, str]] = []
        self.translate_calls: list[str] = []

    def extract_text_from_image(self, image_bytes: bytes, source_language: str) -> str:
        if self.error is not None:
            raise self.error
        self.seen_images.append((image_bytes, source_language))
        return self.text

    def translate(self, text: str, **kwargs) -> str:
        self.translate_calls.append(text)
        return self.translated


class _FakeManager:
    _is_started = True

    def __init__(self, translation: _FakeVisionTranslation) -> None:
        self.translation = translation

    async def get_translation(self) -> _FakeVisionTranslation:
        return self.translation


class _UnavailableManager:
    _is_started = True

    async def get_translation(self):
        raise RuntimeError("translation adapter not available")


def _client(manager) -> TestClient:
    app.dependency_overrides[dep_model_manager] = lambda: manager
    return TestClient(app)


def _post_ocr(client: TestClient, data: dict | None = None):
    return client.post(
        "/api/ocr",
        files={"image": ("photo.png", _png_bytes(), "image/png")},
        data=data or {},
    )


def _clear_override() -> None:
    app.dependency_overrides.pop(dep_model_manager, None)


def test_ocr_route_reads_image_with_vision(monkeypatch):
    recorded: dict[str, float] = {}
    monkeypatch.setattr(
        ocr_route.vram_tracker,
        "record_warm_inference",
        lambda name, latency: recorded.__setitem__(name, latency),
    )
    translation = _FakeVisionTranslation()
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(
            client,
            {
                "source_language": "ja",
                "target_language": "vi",
                "include_translation": "true",
            },
        )
    finally:
        _clear_override()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["extracted_text"] == "こんにちは世界"
    assert body["detected_language"] == "ja"
    assert body["target_language"] == "vi"
    assert body["translated_text"] == "Xin chào thế giới"
    assert translation.seen_images[0][1] == "ja"
    assert translation.translate_calls == ["こんにちは世界"]
    assert "gemma_vision" in recorded


def test_ocr_route_is_ocr_only_by_default():
    """Without include_translation the backend must not translate at all."""
    translation = _FakeVisionTranslation()
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(
            client, {"source_language": "ja", "target_language": "vi"}
        )
    finally:
        _clear_override()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["extracted_text"] == "こんにちは世界"
    assert body["translated_text"] == ""
    assert translation.translate_calls == []


def test_ocr_route_ocr_only_survives_translation_failure():
    """A broken translate() must not discard a successful OCR read."""

    class _BrokenTranslate(_FakeVisionTranslation):
        def translate(self, text: str, **kwargs) -> str:
            raise RuntimeError("translator down")

    translation = _BrokenTranslate()
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(client, {"source_language": "ja"})
    finally:
        _clear_override()

    assert response.status_code == 200, response.text
    assert response.json()["extracted_text"] == "こんにちは世界"


def test_ocr_route_include_translation_failure_returns_502():
    """Callers who explicitly opt into translation still get a clear 502."""

    class _BrokenTranslate(_FakeVisionTranslation):
        def translate(self, text: str, **kwargs) -> str:
            raise RuntimeError("translator down")

    translation = _BrokenTranslate()
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(
            client,
            {
                "source_language": "ja",
                "target_language": "vi",
                "include_translation": "true",
            },
        )
    finally:
        _clear_override()

    assert response.status_code == 502, response.text


@pytest.mark.parametrize("error", [RuntimeError("mmproj not loaded"), ValueError("bad bitmap")])
def test_ocr_route_returns_503_when_vision_fails(error):
    translation = _FakeVisionTranslation(error=error)
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(client, {"source_language": "ja", "target_language": "vi"})
    finally:
        _clear_override()

    assert response.status_code == 503, response.text
    assert "vision" in response.json()["detail"].lower()


def test_ocr_route_returns_503_when_mmproj_is_missing():
    translation = _FakeVisionTranslation(vision_available=False)
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(client, {"source_language": "ja"})
    finally:
        _clear_override()

    assert response.status_code == 503, response.text
    assert "mmproj" in response.json()["detail"].lower()
    assert translation.seen_images == []


def test_ocr_route_returns_503_when_translation_model_is_unavailable():
    client = _client(_UnavailableManager())
    try:
        response = _post_ocr(client, {"source_language": "ja"})
    finally:
        _clear_override()

    assert response.status_code == 503, response.text


def test_ocr_route_requires_source_language():
    translation = _FakeVisionTranslation()
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(client, {"target_language": "vi"})
    finally:
        _clear_override()

    assert response.status_code == 422, response.text
    assert "source_language" in response.json()["detail"]
    assert translation.seen_images == []


def test_ocr_route_returns_empty_text_for_blank_image():
    translation = _FakeVisionTranslation(text="")
    client = _client(_FakeManager(translation))
    try:
        response = _post_ocr(client, {"source_language": "ja", "target_language": "vi"})
    finally:
        _clear_override()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["extracted_text"] == ""
    assert body["translated_text"] == ""


class _FakeLlama:
    def __init__(self, content: str = " Xin chào ") -> None:
        self.content = content
        self.calls: list[dict] = []

    def create_chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        return {"choices": [{"message": {"content": self.content}}]}


def _adapter_with_fake_llm(content: str = " Xin chào ") -> TranslationAdapter:
    adapter = TranslationAdapter()
    adapter._llm = _FakeLlama(content)
    adapter._chat_handler = object()
    return adapter


def test_extract_text_from_image_sends_one_image_turn_with_language_codes():
    adapter = _adapter_with_fake_llm()

    assert adapter.vision_available is True
    text = adapter.extract_text_from_image(_png_bytes(), "Japanese")

    assert text == "Xin chào"
    (call,) = adapter._llm.calls
    assert call["temperature"] == 0.0
    part = call["messages"][0]["content"][0]
    assert part["type"] == "image_url"
    assert part["source_lang_code"] == "ja"
    assert part["target_lang_code"] == "ja"
    assert part["image_url"]["url"].startswith("data:image/png;base64,")


def test_extract_text_from_image_requires_mmproj():
    adapter = TranslationAdapter()
    adapter._llm = _FakeLlama()

    with pytest.raises(RuntimeError, match="mmproj"):
        adapter.extract_text_from_image(_png_bytes(), "ja")


def test_extract_text_from_image_returns_empty_for_blank_output():
    adapter = _adapter_with_fake_llm(content="   ")

    assert adapter.extract_text_from_image(_png_bytes(), "ja") == ""


def test_resolve_mmproj_path_finds_file_next_to_the_gguf(tmp_path, monkeypatch):
    model = tmp_path / "translategemma-4b-it.Q5_K_M.gguf"
    model.write_bytes(b"x")
    mmproj = tmp_path / "translategemma-4b-it.mmproj-f16.gguf"
    mmproj.write_bytes(b"x")
    monkeypatch.setattr(settings, "GEMMA_MMPROJ_PATH", str(tmp_path / "not-there.gguf"))

    adapter = TranslationAdapter(model_path=str(model))

    assert adapter._resolve_mmproj_path() == mmproj.resolve()


class _FakeMtmdCpp:
    def __init__(self) -> None:
        self.freed: list[object] = []

    def mtmd_free(self, ctx: object) -> None:
        self.freed.append(ctx)


class _FakeVisionHandler:
    def __init__(self) -> None:
        self.mtmd_ctx: object | None = object()
        self._mtmd_cpp = _FakeMtmdCpp()


def test_extract_text_from_image_releases_vision_encoder_after_ocr():
    """The GPU vision context must be freed after each OCR, not kept all session."""
    adapter = _adapter_with_fake_llm()
    handler = _FakeVisionHandler()
    ctx = handler.mtmd_ctx
    adapter._chat_handler = handler

    adapter.extract_text_from_image(_png_bytes(), "ja")

    assert handler._mtmd_cpp.freed == [ctx]
    assert handler.mtmd_ctx is None


def test_release_vision_encoder_is_noop_when_never_loaded():
    adapter = _adapter_with_fake_llm()
    handler = _FakeVisionHandler()
    handler.mtmd_ctx = None
    adapter._chat_handler = handler

    adapter._release_vision_encoder_locked()

    assert handler._mtmd_cpp.freed == []

