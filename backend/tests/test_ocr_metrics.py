"""Unit tests for the photo-capture OCR metrics module."""
from __future__ import annotations

import unicodedata

import pytest
from benchmarks.ocr_metrics import (
    OUTCOME_BAD_RESPONSE,
    OUTCOME_INVALID_INPUT,
    OUTCOME_NETWORK_ERROR,
    OUTCOME_OK,
    OUTCOME_TRANSLATION_FAILED,
    OUTCOME_VISION_UNAVAILABLE,
    build_ocr_report,
    classify_ocr_outcome,
    evaluate_ocr_text,
    normalize_ocr_text,
    summarize_latency,
    summarize_outcomes,
    summarize_recognition,
    summarize_translation,
)


def test_perfect_vietnamese_read_ignores_unicode_composition() -> None:
    reference = unicodedata.normalize("NFC", "Tiếng Việt có dấu")
    hypothesis = unicodedata.normalize("NFD", "Tiếng Việt có dấu")

    result = evaluate_ocr_text(reference, hypothesis, "vi")

    assert result["cer"] == 0.0
    assert result["wer"] == 0.0
    assert result["character_accuracy"] == 1.0
    assert result["exact_match"] is True
    assert result["hypothesis_empty"] is False


def test_one_character_substitution_reduces_accuracy() -> None:
    result = evaluate_ocr_text("abc", "abd", "en")

    assert result["cer"] == pytest.approx(1 / 3)
    assert result["wer"] == 1.0
    assert result["character_accuracy"] == pytest.approx(2 / 3)
    assert result["exact_match"] is False
    assert result["cer_errors"] == 1
    assert result["wer_errors"] == 1


def test_empty_hypothesis_scores_zero_but_does_not_crash() -> None:
    result = evaluate_ocr_text("xin chào", "", "vi")

    assert result["cer"] == 1.0
    assert result["wer"] == 1.0
    assert result["character_accuracy"] == 0.0
    assert result["hypothesis_empty"] is True
    assert result["exact_match"] is False


def test_cjk_whitespace_is_ignored_and_wer_is_not_reported() -> None:
    result = evaluate_ocr_text("你好 世界", "你好世界", "zh")

    assert result["cer"] == 0.0
    assert result["wer"] is None
    assert result["word_accuracy"] is None
    assert result["exact_match"] is True


def test_normalize_ocr_text_keeps_punctuation_but_folds_case() -> None:
    assert normalize_ocr_text("  Hello,   World! ", "en") == "hello, world!"


def test_recognition_summary_reports_mean_and_corpus_rates() -> None:
    items = [
        evaluate_ocr_text("abcd", "abxd", "en"),  # 1 error / 4 chars
        evaluate_ocr_text("hello world", "hello world", "en"),
        evaluate_ocr_text("你好世界", "你好世", "zh"),  # 1 error / 4 chars
    ]

    summary = summarize_recognition(items)

    assert summary["samples"] == 3
    assert summary["scored_samples"] == 3
    assert summary["corpus_cer_percent"] == pytest.approx(10.53, abs=0.01)
    assert summary["exact_match_percent"] == pytest.approx(33.33, abs=0.01)
    assert summary["by_language"]["en"]["samples"] == 2
    assert summary["by_language"]["zh"]["mean_wer_percent"] is None
    assert summary["by_language"]["en"]["mean_wer_percent"] is not None


def test_recognition_summary_handles_no_samples() -> None:
    summary = summarize_recognition([])

    assert summary["samples"] == 0
    assert summary["mean_cer_percent"] is None
    assert summary["corpus_cer_percent"] is None
    assert summary["by_language"] == {}


def test_latency_summary_uses_p50_and_p95() -> None:
    summary = summarize_latency([10, 20, 30, 40, None, -1])

    assert summary["count"] == 4
    assert summary["mean_ms"] == 25.0
    assert summary["p50_ms"] == 25.0
    assert summary["p95_ms"] == pytest.approx(38.5)
    assert summary["min_ms"] == 10.0
    assert summary["max_ms"] == 40.0


def test_latency_summary_handles_no_values() -> None:
    assert summarize_latency([])["p50_ms"] is None


@pytest.mark.parametrize(
    ("status", "error", "expected"),
    [
        (200, None, OUTCOME_OK),
        (200, "invalid JSON", OUTCOME_BAD_RESPONSE),
        (413, None, "image_too_large"),
        (415, None, "unsupported_format"),
        (422, None, OUTCOME_INVALID_INPUT),
        (502, None, OUTCOME_TRANSLATION_FAILED),
        (503, None, OUTCOME_VISION_UNAVAILABLE),
        (500, None, "server_error"),
        (429, None, "client_error"),
        (None, None, OUTCOME_NETWORK_ERROR),
    ],
)
def test_classify_ocr_outcome(status, error, expected) -> None:
    assert classify_ocr_outcome(status, error) == expected


def test_outcome_summary_counts_every_request() -> None:
    summary = summarize_outcomes(
        [
            {"status": 200},
            {"status": 200},
            {"status": 503},
            {"status": 0, "error": "connection reset"},
        ]
    )

    assert summary["requests"] == 4
    assert summary["successful"] == 2
    assert summary["success_rate_percent"] == 50.0
    assert summary["buckets"][OUTCOME_VISION_UNAVAILABLE]["count"] == 1
    assert summary["buckets"][OUTCOME_NETWORK_ERROR]["percent"] == 25.0


def test_translation_summary_scores_identical_pairs() -> None:
    summary = summarize_translation(["xin chào", "tạm biệt"], ["xin chào", "tạm biệt"])

    assert summary["pairs"] == 2
    assert summary["corpus_bleu"] == pytest.approx(100.0)
    assert summary["mean_chrf_plus_plus"] == pytest.approx(100.0)


def test_translation_summary_is_empty_without_references() -> None:
    summary = summarize_translation([], [])

    assert summary["pairs"] == 0
    assert summary["corpus_bleu"] is None


def test_build_ocr_report_excludes_failed_calls_from_recognition() -> None:
    report = build_ocr_report(
        [
            {
                "id": "ok-1",
                "language": "en",
                "status": 200,
                "reference_text": "hello world",
                "extracted_text": "hello world",
                "translated_text": "xin chào thế giới",
                "translation_reference": "xin chào thế giới",
                "latency_ms": 800.0,
                "client_latency_ms": 900.0,
            },
            {
                "id": "mmproj-missing",
                "language": "en",
                "status": 503,
                "reference_text": "hello world",
                "extracted_text": "",
                "latency_ms": 30.0,
                "error": "vision encoder not loaded",
            },
        ]
    )

    assert report["requests"] == 2
    assert report["successful"] == 1
    assert report["recognition"]["samples"] == 1
    assert report["recognition"]["exact_match_percent"] == 100.0
    assert report["latency"]["server_ms"]["count"] == 1
    assert report["latency"]["client_ms"]["p50_ms"] == 900.0
    assert report["outcomes"]["buckets"][OUTCOME_VISION_UNAVAILABLE]["count"] == 1
    assert report["items"][1]["outcome"] == OUTCOME_VISION_UNAVAILABLE
