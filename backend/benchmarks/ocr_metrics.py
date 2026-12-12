"""Deterministic metrics for the photo-capture (image OCR) feature.

The camera flow is a two-stage pipeline:

1. ``POST /api/ocr`` reads the text in the photo with the TranslateGemma
   vision encoder. It returns plain text only (no bounding boxes).
2. The mobile client translates that text once, with the user's context.

Because vision OCR does not emit boxes, the feature is scored on:

- recognition quality: CER, WER, character/word accuracy, exact match,
  empty-output rate;
- request outcomes: success rate plus a bucket per HTTP failure class;
- latency: server-side and round-trip, reported as mean/p50/p95;
- optional one-shot translation (``include_translation=true``): corpus BLEU,
  sentence BLEU and chrF++.

Everything in this module is local and deterministic; no model is loaded, so
the functions can be unit-tested without weights or a running server.
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

from benchmarks.metrics import (
    calculate_cer,
    calculate_corpus_bleu,
    calculate_sentence_bleu,
    calculate_sentence_chrf,
    calculate_wer,
    normalize_text_for_eval,
)

PERCENT = 100.0
P50 = 50.0
P95 = 95.0

# Languages written without spaces between words: WER has no word boundaries
# to count, so it is reported as None instead of a misleading number.
CJK_LANGUAGES = frozenset({"zh", "ja", "ko", "chinese", "japanese", "korean"})

OUTCOME_OK = "ok"
OUTCOME_BAD_RESPONSE = "bad_response"
OUTCOME_IMAGE_TOO_LARGE = "image_too_large"
OUTCOME_UNSUPPORTED_FORMAT = "unsupported_format"
OUTCOME_INVALID_INPUT = "invalid_input"
OUTCOME_TRANSLATION_FAILED = "translation_failed"
OUTCOME_VISION_UNAVAILABLE = "vision_unavailable"
OUTCOME_SERVER_ERROR = "server_error"
OUTCOME_CLIENT_ERROR = "client_error"
OUTCOME_NETWORK_ERROR = "network_error"
OUTCOME_UNKNOWN = "unknown"

OUTCOME_BUCKETS = (
    OUTCOME_OK,
    OUTCOME_BAD_RESPONSE,
    OUTCOME_IMAGE_TOO_LARGE,
    OUTCOME_UNSUPPORTED_FORMAT,
    OUTCOME_INVALID_INPUT,
    OUTCOME_TRANSLATION_FAILED,
    OUTCOME_VISION_UNAVAILABLE,
    OUTCOME_SERVER_ERROR,
    OUTCOME_CLIENT_ERROR,
    OUTCOME_NETWORK_ERROR,
    OUTCOME_UNKNOWN,
)


def _normalize_language(language: str | None) -> str:
    """Return the lowercase base code for ``vi``, ``vi-VN`` or ``Vietnamese``."""
    raw = (language or "").strip().lower().replace("_", "-")
    return raw.split("-")[0]


def _is_cjk(language: str | None) -> bool:
    return _normalize_language(language) in CJK_LANGUAGES


def normalize_ocr_text(text: str | None, language: str | None = None) -> str:
    """Normalize OCR text for exact-match comparison.

    NFC keeps Vietnamese diacritics comparable, case is folded, and runs of
    whitespace collapse to one space. CJK text drops spaces entirely because
    the vision encoder may or may not insert them between characters.
    Punctuation is kept: an OCR read that drops a comma is not an exact match.
    """
    normalized = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "")).strip()
    if _is_cjk(language):
        normalized = "".join(normalized.split())
    return normalized.casefold()


def _recognition_text(text: str | None, language: str | None) -> str:
    """Shared CER/WER normalization, with CJK spaces removed."""
    normalized = normalize_text_for_eval(text or "")
    if _is_cjk(language):
        normalized = "".join(normalized.split())
    return normalized


def _edit_distance(reference: str, hypothesis: str, *, words: bool) -> int:
    """Edit distance between already-normalized strings."""
    ref = reference.split() if words else list(reference)
    hyp = hypothesis.split() if words else list(hypothesis)
    if not ref:
        return 0 if not hyp else len(hyp)

    previous = list(range(len(hyp) + 1))
    for i, ref_item in enumerate(ref, start=1):
        current = [i] + [0] * len(hyp)
        for j, hyp_item in enumerate(hyp, start=1):
            cost = 0 if ref_item == hyp_item else 1
            current[j] = min(
                current[j - 1] + 1,
                previous[j] + 1,
                previous[j - 1] + cost,
            )
        previous = current
    return previous[len(hyp)]


def evaluate_ocr_text(
    reference: str,
    hypothesis: str,
    language: str = "en",
) -> dict[str, Any]:
    """Score one OCR output against its ground-truth text.

    CER/WER use the shared evaluation normalizer (NFC, lowercase, punctuation
    folded to spaces) so they stay consistent with the ASR/MT metrics. CJK
    whitespace is removed because the vision encoder may add or omit spaces
    between characters. ``exact_match`` uses :func:`normalize_ocr_text`, which
    keeps punctuation.
    """
    ref_text = reference or ""
    hyp_text = hypothesis or ""
    ref_normalized = _recognition_text(ref_text, language)
    hyp_normalized = _recognition_text(hyp_text, language)

    cer = calculate_cer(ref_normalized, hyp_normalized, normalize=False)
    wer = (
        None
        if _is_cjk(language)
        else calculate_wer(ref_normalized, hyp_normalized, normalize=False)
    )

    reference_chars = len(ref_normalized)
    hypothesis_chars = len(hyp_normalized)
    reference_words = len(ref_normalized.split())
    hypothesis_words = len(hyp_normalized.split())

    return {
        "language": _normalize_language(language),
        "cer": cer,
        "wer": wer,
        "character_accuracy": max(0.0, 1.0 - cer),
        "word_accuracy": None if wer is None else max(0.0, 1.0 - wer),
        "exact_match": normalize_ocr_text(ref_text, language)
        == normalize_ocr_text(hyp_text, language),
        "hypothesis_empty": not hyp_text.strip(),
        "reference_chars": reference_chars,
        "hypothesis_chars": hypothesis_chars,
        "reference_words": reference_words,
        "hypothesis_words": hypothesis_words,
        "cer_errors": _edit_distance(ref_normalized, hyp_normalized, words=False),
        "wer_errors": None
        if wer is None
        else _edit_distance(ref_normalized, hyp_normalized, words=True),
    }


def _rate(numerator: int | float, denominator: int | float) -> float:
    return round(numerator / denominator * PERCENT, 2) if denominator else 0.0


def _aggregate_recognition(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-sample recognition results (mean and corpus level)."""
    if not items:
        return {
            "samples": 0,
            "scored_samples": 0,
            "mean_cer_percent": None,
            "corpus_cer_percent": None,
            "mean_wer_percent": None,
            "corpus_wer_percent": None,
            "mean_character_accuracy_percent": None,
            "mean_word_accuracy_percent": None,
            "exact_match_percent": 0.0,
            "empty_hypothesis_percent": 0.0,
        }

    scored = [item for item in items if item["reference_chars"] > 0]
    scored_words = [
        item
        for item in scored
        if item["wer"] is not None and item["reference_words"] > 0
    ]

    total_chars = sum(item["reference_chars"] for item in scored)
    total_words = sum(item["reference_words"] for item in scored_words)

    return {
        "samples": len(items),
        "scored_samples": len(scored),
        "mean_cer_percent": round(
            statistics.fmean(item["cer"] for item in scored) * PERCENT, 2
        )
        if scored
        else None,
        "corpus_cer_percent": round(
            sum(item["cer_errors"] for item in scored) / total_chars * PERCENT, 2
        )
        if total_chars
        else None,
        "mean_wer_percent": round(
            statistics.fmean(item["wer"] for item in scored_words) * PERCENT, 2
        )
        if scored_words
        else None,
        "corpus_wer_percent": round(
            sum(item["wer_errors"] for item in scored_words) / total_words * PERCENT, 2
        )
        if total_words
        else None,
        "mean_character_accuracy_percent": round(
            statistics.fmean(item["character_accuracy"] for item in scored) * PERCENT, 2
        )
        if scored
        else None,
        "mean_word_accuracy_percent": round(
            statistics.fmean(item["word_accuracy"] for item in scored_words) * PERCENT, 2
        )
        if scored_words
        else None,
        "exact_match_percent": _rate(sum(1 for item in items if item["exact_match"]), len(items)),
        "empty_hypothesis_percent": _rate(
            sum(1 for item in items if item["hypothesis_empty"]), len(items)
        ),
    }


def summarize_recognition(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate :func:`evaluate_ocr_text` results overall and per language."""
    summary = _aggregate_recognition(items)
    by_language: dict[str, dict[str, Any]] = {}
    for language in sorted({item["language"] for item in items}):
        by_language[language] = _aggregate_recognition(
            [item for item in items if item["language"] == language]
        )
    summary["by_language"] = by_language
    return summary


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * percentile / PERCENT
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def summarize_latency(values: Iterable[float | None]) -> dict[str, Any]:
    """Summarize latency values in milliseconds as count/mean/p50/p95."""
    clean = [
        float(value)
        for value in values
        if value is not None and math.isfinite(float(value)) and float(value) >= 0.0
    ]
    if not clean:
        return {
            "count": 0,
            "mean_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
        }
    return {
        "count": len(clean),
        "mean_ms": round(statistics.fmean(clean), 2),
        "p50_ms": round(_percentile(clean, P50), 2),
        "p95_ms": round(_percentile(clean, P95), 2),
        "min_ms": round(min(clean), 2),
        "max_ms": round(max(clean), 2),
    }


def classify_ocr_outcome(status: int | None, error: str | None = None) -> str:
    """Map an ``/api/ocr`` response to one stable failure bucket."""
    if status is None or status == 0:
        return OUTCOME_NETWORK_ERROR
    if status == 200:
        return OUTCOME_BAD_RESPONSE if error else OUTCOME_OK
    if status == 413:
        return OUTCOME_IMAGE_TOO_LARGE
    if status == 415:
        return OUTCOME_UNSUPPORTED_FORMAT
    if status == 422:
        return OUTCOME_INVALID_INPUT
    if status == 502:
        return OUTCOME_TRANSLATION_FAILED
    if status == 503:
        return OUTCOME_VISION_UNAVAILABLE
    if 500 <= status <= 599:
        return OUTCOME_SERVER_ERROR
    if 400 <= status <= 499:
        return OUTCOME_CLIENT_ERROR
    return OUTCOME_UNKNOWN


def summarize_outcomes(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Count successes and failure buckets across OCR requests."""
    buckets = Counter(
        classify_ocr_outcome(record.get("status"), record.get("error"))
        for record in records
    )
    total = len(records)
    return {
        "requests": total,
        "successful": buckets.get(OUTCOME_OK, 0),
        "success_rate_percent": _rate(buckets.get(OUTCOME_OK, 0), total),
        "buckets": {
            bucket: {
                "count": buckets.get(bucket, 0),
                "percent": _rate(buckets.get(bucket, 0), total),
            }
            for bucket in OUTCOME_BUCKETS
        },
    }


def summarize_translation(
    references: Sequence[str],
    hypotheses: Sequence[str],
) -> dict[str, Any]:
    """Aggregate optional Stage-2 translation quality (BLEU, chrF++)."""
    pairs = [
        (reference, hypothesis)
        for reference, hypothesis in zip(references, hypotheses, strict=False)
        if reference.strip()
    ]
    if not pairs:
        return {
            "pairs": 0,
            "corpus_bleu": None,
            "mean_sentence_bleu": None,
            "mean_chrf_plus_plus": None,
            "empty_hypothesis_percent": 0.0,
        }

    refs = [reference for reference, _ in pairs]
    hyps = [hypothesis for _, hypothesis in pairs]
    return {
        "pairs": len(pairs),
        "corpus_bleu": round(calculate_corpus_bleu(refs, hyps), 2),
        "mean_sentence_bleu": round(
            statistics.fmean(calculate_sentence_bleu(ref, hyp) for ref, hyp in pairs), 2
        ),
        "mean_chrf_plus_plus": round(
            statistics.fmean(calculate_sentence_chrf(ref, hyp) for ref, hyp in pairs), 2
        ),
        "empty_hypothesis_percent": _rate(
            sum(1 for hyp in hyps if not hyp.strip()), len(hyps)
        ),
    }


def build_ocr_report(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Build the full photo-capture report from raw per-image records.

    Each record must provide:

    - ``id``, ``language``, ``status``
    - ``reference_text`` (ground truth from the photo)
    - ``extracted_text`` (``extracted_text`` from the API response)
    - ``latency_ms`` (server-reported ``elapsed_ms``, or round-trip fallback)

    Optional keys: ``client_latency_ms``, ``translation_reference``,
    ``translated_text`` and ``error``. Failed calls are counted in outcomes
    but excluded from recognition scores instead of being scored as 0%.
    """
    outcomes = summarize_outcomes(records)
    successful = [
        record
        for record in records
        if classify_ocr_outcome(record.get("status"), record.get("error")) == OUTCOME_OK
    ]

    evaluated = [
        evaluate_ocr_text(
            reference=record.get("reference_text", ""),
            hypothesis=record.get("extracted_text", ""),
            language=record.get("language", "en"),
        )
        for record in successful
    ]

    items: list[dict[str, Any]] = []
    for record in records:
        outcome = classify_ocr_outcome(record.get("status"), record.get("error"))
        item = {
            "id": record.get("id"),
            "language": _normalize_language(record.get("language")),
            "status": record.get("status"),
            "outcome": outcome,
            "latency_ms": record.get("latency_ms"),
            "client_latency_ms": record.get("client_latency_ms"),
            "reference_text": record.get("reference_text", ""),
            "extracted_text": record.get("extracted_text", ""),
            "translated_text": record.get("translated_text"),
        }
        if outcome == OUTCOME_OK:
            item.update(evaluate_ocr_text(
                reference=record.get("reference_text", ""),
                hypothesis=record.get("extracted_text", ""),
                language=record.get("language", "en"),
            ))
        if record.get("error"):
            item["error"] = record["error"]
        items.append(item)

    translation = summarize_translation(
        [record.get("translation_reference") or "" for record in successful],
        [record.get("translated_text") or "" for record in successful],
    )

    return {
        "requests": outcomes["requests"],
        "successful": outcomes["successful"],
        "success_rate_percent": outcomes["success_rate_percent"],
        "outcomes": outcomes,
        "recognition": summarize_recognition(evaluated),
        "translation": translation,
        "latency": {
            "server_ms": summarize_latency(record.get("latency_ms") for record in successful),
            "client_ms": summarize_latency(
                record.get("client_latency_ms") for record in successful
            ),
        },
        "items": items,
    }
