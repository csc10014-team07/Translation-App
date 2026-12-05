"""Tests for the post-ASR Whisper hallucination filter."""
from __future__ import annotations

from pathlib import Path

import pytest
from app.models.asr_adapter import ASRAdapter, looks_like_hallucination

_FIXTURE = Path(__file__).parent / "fixtures" / "speech_vi.flac"


@pytest.mark.parametrize(
    "text",
    [
        "Hãy subscribe cho kênh của mình nhé.",
        "Cảm ơn các bạn đã xem video này.",
        "Đừng quên đăng ký kênh và bật chuông thông báo.",
        "Xin chào xin chào xin chào xin chào xin chào",
    ],
)
def test_known_hallucinations_are_detected(text: str) -> None:
    assert looks_like_hallucination(text)


@pytest.mark.parametrize(
    "text",
    [
        "Xin chào, hôm nay trời đẹp quá.",
        "Tôi muốn đặt một vé đi Hà Nội vào ngày mai.",
        "Cảm ơn bạn đã giúp mình hoàn thành bài tập.",
    ],
)
def test_normal_vietnamese_is_kept(text: str) -> None:
    assert not looks_like_hallucination(text)


def test_transcribe_array_drops_hallucinated_output(monkeypatch: pytest.MonkeyPatch) -> None:
    import soundfile as sf

    audio, sr = sf.read(_FIXTURE, dtype="float32")
    assert sr == 16000

    adapter = ASRAdapter(device="cpu")
    monkeypatch.setattr(adapter, "load", lambda: None)
    monkeypatch.setattr(
        adapter,
        "_pipe",
        lambda audio, **kwargs: {"text": "Hãy subscribe cho kênh của mình"},
    )

    result = adapter.transcribe_array(audio, len(audio) / sr)

    assert result["text"] == ""


def test_transcribe_array_keeps_normal_output(monkeypatch: pytest.MonkeyPatch) -> None:
    import soundfile as sf

    audio, sr = sf.read(_FIXTURE, dtype="float32")

    adapter = ASRAdapter(device="cpu")
    monkeypatch.setattr(adapter, "load", lambda: None)
    monkeypatch.setattr(
        adapter,
        "_pipe",
        lambda audio, **kwargs: {"text": "Xin chào, hôm nay trời đẹp quá."},
    )

    result = adapter.transcribe_array(audio, len(audio) / sr)

    assert result["text"] == "Xin chào, hôm nay trời đẹp quá."
