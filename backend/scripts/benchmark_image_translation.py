#!/usr/bin/env python3
"""Bilingual image OCR + translation benchmark for the en-vi and vi-en manifests."""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import httpx

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from benchmarks.dataset_loader import (  # noqa: E402
    DEFAULT_CACHE_DIR,
    IMAGE_PAIR_DATASETS,
    get_image_pair_samples,
)
from benchmarks.metrics import (  # noqa: E402
    bootstrap_ci,
    calculate_cer,
    calculate_cer_counts,
    calculate_corpus_bleu,
    calculate_sentence_bleu,
    calculate_sentence_chrf,
    calculate_wer,
    diacritic_only_difference,
    normalize_text_for_eval,
    normalized_exact_match,
    strip_diacritics,
)
from scripts.benchmark_extended import (  # noqa: E402
    _image_mime,
    _is_degenerate_output,
    _is_description_like_output,
    _ocr_slice,
    _summary,
)

REPORT_DIR = ROOT_DIR / "backend" / "benchmarks" / "reports" / "image_translation"
DEFAULT_JSON_OUTPUT = REPORT_DIR / "report.json"
DEFAULT_MARKDOWN_OUTPUT = REPORT_DIR / "report.md"
HTTP_TIMEOUT_S = 180.0
MAX_ATTEMPTS = 2


def _display_path(path: Any) -> Any:
    if not path:
        return path
    try:
        return str(Path(str(path)).resolve().relative_to(ROOT_DIR.resolve()))
    except ValueError:
        return str(path)


def _translation_scores(reference: str, hypothesis: str) -> dict[str, float]:
    return {
        "sentence_bleu": round(calculate_sentence_bleu(reference, hypothesis), 2),
        "chrf": round(calculate_sentence_chrf(reference, hypothesis), 2),
        "em": round(normalized_exact_match(reference, hypothesis), 4),
    }


def _translation_entry(
    status: int,
    text: str,
    elapsed_ms: float,
    reference: str,
    error: str | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "status": status,
        "text": text,
        "elapsed_ms": round(elapsed_ms, 2),
        "error": error,
    }
    if status == 200:
        entry.update(_translation_scores(reference, text))
    else:
        entry.update({"sentence_bleu": 0.0, "chrf": 0.0, "em": 0.0})
    return entry


def _score_ocr_fields(
    sample: dict[str, Any],
    status: int,
    extracted_text: str,
) -> dict[str, Any]:
    language = sample["source_language"]
    expected_text = sample["expected_ocr"]
    expected_eval = normalize_text_for_eval(expected_text)
    extracted_eval = normalize_text_for_eval(extracted_text)
    edits, ref_chars = calculate_cer_counts(expected_eval, extracted_eval)
    expected_without_diacritics = strip_diacritics(expected_eval)
    extracted_without_diacritics = strip_diacritics(extracted_eval)
    em = 1.0 if status == 200 and expected_eval == extracted_eval else 0.0
    em_without_diacritics = (
        1.0
        if status == 200 and expected_without_diacritics == extracted_without_diacritics
        else 0.0
    )
    coverage = (
        round(len(extracted_eval) / len(expected_eval), 2) if expected_eval else None
    )
    return {
        "expected_text": expected_text,
        "ref_eval": expected_eval,
        "ref_chars": ref_chars,
        "edits": edits,
        "coverage": coverage,
        "empty_text": status == 200 and not extracted_text.strip(),
        "degenerate": status == 200 and _is_degenerate_output(extracted_text),
        "description_like": status == 200
        and _is_description_like_output(extracted_text, expected_text),
        "overlong": (
            status == 200
            and bool(extracted_eval)
            and len(extracted_eval) > max(20, 5 * len(expected_eval))
        ),
        "diacritic_only_error": (
            status == 200
            and language == "vi"
            and diacritic_only_difference(expected_eval, extracted_eval)
        ),
        "cer": round(calculate_cer(expected_eval, extracted_eval) * 100.0, 2)
        if status == 200
        else 100.0,
        "em": round(em, 4),
        "em_without_diacritics": round(em_without_diacritics, 4),
        "wer": round(calculate_wer(expected_eval, extracted_eval) * 100.0, 2)
        if status == 200
        else None,
    }


async def _call_ocr(
    client: httpx.AsyncClient,
    base_url: str,
    sample: dict[str, Any],
) -> tuple[int, dict[str, Any], float, str | None]:
    image_path = Path(sample["image_path"])
    started = time.perf_counter()
    status = 0
    payload: dict[str, Any] = {}
    error: str | None = None
    try:
        response = await client.post(
            f"{base_url}/api/ocr",
            files={
                "image": (
                    image_path.name,
                    image_path.read_bytes(),
                    _image_mime(image_path),
                )
            },
            data={
                "source_language": sample["source_language"],
                "target_language": sample["target_language"],
                "include_translation": "true",
            },
        )
        status = response.status_code
        if status == 200:
            payload = response.json()
        else:
            error = response.text[:300]
    except Exception as exc:  # noqa: BLE001 - per-sample failures are recorded
        error = str(exc)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return status, payload, elapsed_ms, error


async def _call_translate(
    client: httpx.AsyncClient,
    base_url: str,
    sample: dict[str, Any],
) -> tuple[int, dict[str, Any], float, str | None]:
    started = time.perf_counter()
    status = 0
    payload: dict[str, Any] = {}
    error: str | None = None
    try:
        response = await client.post(
            f"{base_url}/api/translate",
            json={
                "text": sample["expected_ocr"],
                "source_language": sample["source_language"],
                "target_language": sample["target_language"],
            },
        )
        status = response.status_code
        if status == 200:
            payload = response.json()
        else:
            error = response.text[:300]
    except Exception as exc:  # noqa: BLE001
        error = str(exc)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return status, payload, elapsed_ms, error


def _retry_reasons(
    ocr_status: int,
    ocr_fields: dict[str, Any],
    translation_e2e: dict[str, Any],
    translation_mt: dict[str, Any],
) -> list[str]:
    reasons: list[str] = []
    if ocr_status != 200:
        reasons.append(f"ocr_http_{ocr_status}")
    elif ocr_fields.get("empty_text"):
        reasons.append("ocr_empty_text")
    elif ocr_fields.get("degenerate"):
        reasons.append("ocr_degenerate")

    if translation_e2e["status"] != 200:
        reasons.append(f"e2e_http_{translation_e2e['status']}")
    elif not str(translation_e2e["text"]).strip() and not ocr_fields.get("empty_text"):
        reasons.append("e2e_empty_translation")

    if translation_mt["status"] != 200:
        reasons.append(f"mt_http_{translation_mt['status']}")
    elif not str(translation_mt["text"]).strip():
        reasons.append("mt_empty_translation")
    return reasons


async def _run_attempt(
    client: httpx.AsyncClient,
    base_url: str,
    sample: dict[str, Any],
    attempt_number: int,
) -> dict[str, Any]:
    ocr_status, ocr_payload, ocr_elapsed_ms, ocr_error = await _call_ocr(
        client,
        base_url,
        sample,
    )
    extracted_text = str(ocr_payload.get("extracted_text") or "")
    translated_e2e = str(ocr_payload.get("translated_text") or "")

    if ocr_status == 200:
        response_elapsed = ocr_payload.get("elapsed_ms")
        translation_e2e = _translation_entry(
            status=200,
            text=translated_e2e,
            elapsed_ms=float(response_elapsed)
            if isinstance(response_elapsed, (int, float))
            else ocr_elapsed_ms,
            reference=sample["expected_translation"],
        )
    else:
        translation_e2e = _translation_entry(
            status=ocr_status,
            text="",
            elapsed_ms=0.0,
            reference=sample["expected_translation"],
            error=ocr_error,
        )

    mt_status, mt_payload, mt_elapsed_ms, mt_error = await _call_translate(
        client,
        base_url,
        sample,
    )
    mt_text = str(mt_payload.get("translated_text") or "")
    translation_mt = _translation_entry(
        status=mt_status,
        text=mt_text,
        elapsed_ms=mt_elapsed_ms,
        reference=sample["expected_translation"],
        error=mt_error,
    )

    ocr_fields = _score_ocr_fields(sample, ocr_status, extracted_text)
    reasons = _retry_reasons(
        ocr_status,
        ocr_fields,
        translation_e2e,
        translation_mt,
    )
    attempt: dict[str, Any] = {
        "attempt": attempt_number,
        "status": ocr_status,
        "elapsed_ms": round(ocr_elapsed_ms, 2),
        "extracted_text": extracted_text,
        "translation_e2e": translation_e2e,
        "translation_mt": translation_mt,
        **ocr_fields,
        "retry_reasons": reasons,
    }
    if ocr_error:
        attempt["error"] = ocr_error
    return attempt


def _attempt_summary(attempt: dict[str, Any]) -> dict[str, Any]:
    summary = {
        "attempt": attempt["attempt"],
        "status": attempt["status"],
        "elapsed_ms": attempt["elapsed_ms"],
        "extracted_text": attempt["extracted_text"],
        "translation_e2e": attempt["translation_e2e"],
        "translation_mt": attempt["translation_mt"],
        "cer": attempt["cer"],
        "em": attempt["em"],
        "em_without_diacritics": attempt["em_without_diacritics"],
        "empty_text": attempt["empty_text"],
        "degenerate": attempt["degenerate"],
        "description_like": attempt["description_like"],
        "diacritic_only_error": attempt["diacritic_only_error"],
        "retry_reasons": attempt["retry_reasons"],
    }
    if "error" in attempt:
        summary["error"] = attempt["error"]
    return summary


async def run_dataset(
    name: str,
    base_url: str,
    limit: int | None,
    cache_dir: Path,
) -> dict[str, Any]:
    samples, metadata = get_image_pair_samples(
        name=name,
        limit=limit,
        cache_dir=cache_dir,
    )
    metadata = dict(metadata)
    metadata["manifest_path"] = _display_path(metadata.get("manifest_path"))
    records: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as client:
        for index, sample in enumerate(samples, 1):
            attempts: list[dict[str, Any]] = []
            attempt = await _run_attempt(client, base_url, sample, 1)
            attempts.append(attempt)
            if attempt["retry_reasons"]:
                retry_attempt = await _run_attempt(client, base_url, sample, 2)
                attempts.append(retry_attempt)

            final = attempts[-1]
            attempt_fields = {
                key: value
                for key, value in final.items()
                if key != "attempt"
            }
            record: dict[str, Any] = {
                "id": sample["id"],
                "dataset": name,
                "image_path": _display_path(sample["image_path"]),
                "source_language": sample["source_language"],
                "target_language": sample["target_language"],
                "review_status": sample["review_status"],
                "expected_ocr": sample["expected_ocr"],
                "expected_translation": sample["expected_translation"],
                **attempt_fields,
                "final_attempt": final["attempt"],
                "attempts": [_attempt_summary(item) for item in attempts],
            }
            records.append(record)
            print(
                f"  [{name}] {index}/{len(samples)} {sample['id']} "
                f"ocr={final['status']} cer={final['cer']:.1f}% "
                f"attempts={len(attempts)} final={final['attempt']} "
                f"mt_e2e={final['translation_e2e']['status']} "
                f"mt_sep={final['translation_mt']['status']}",
                flush=True,
            )

    status_counts: dict[str, int] = {}
    for record in records:
        key = str(record["status"])
        status_counts[key] = status_counts.get(key, 0) + 1

    retried = [record for record in records if len(record["attempts"]) > 1]
    recovered = [record for record in retried if not record["retry_reasons"]]
    still_failed = [record for record in retried if record["retry_reasons"]]

    return {
        "metadata": metadata,
        "ocr": {
            "cases": len(records),
            "successful_cases": sum(1 for record in records if record["status"] == 200),
            "http_status_counts": status_counts,
            "overall": _ocr_slice(records),
        },
        "translation": {
            "end_to_end": _translation_slice(records, "translation_e2e"),
            "mt_separate": _translation_slice(records, "translation_mt"),
            "delta_e2e_minus_mt_separate": _translation_delta(records),
        },
        "retry": {
            "max_attempts": MAX_ATTEMPTS,
            "retried_cases": len(retried),
            "recovered_cases": len(recovered),
            "still_failed_cases": len(still_failed),
            "recovered_ids": [record["id"] for record in recovered],
            "still_failed_ids": [record["id"] for record in still_failed],
            "items": [
                {
                    "id": record["id"],
                    "first_attempt_reasons": record["attempts"][0]["retry_reasons"],
                    "retry_attempt_reasons": record["attempts"][-1]["retry_reasons"],
                    "final_attempt": record["final_attempt"],
                }
                for record in retried
            ],
        },
        "items": records,
    }


def _translation_slice(records: list[dict[str, Any]], key: str) -> dict[str, Any]:
    entries = [record[key] for record in records]
    successful = [entry for entry in entries if entry["status"] == 200]
    references = [
        record["expected_translation"]
        for record in records
        if record[key]["status"] == 200
    ]
    hypotheses = [entry["text"] for entry in successful]
    status_counts: dict[str, int] = {}
    for entry in entries:
        status = str(entry["status"])
        status_counts[status] = status_counts.get(status, 0) + 1
    cases = len(entries)
    return {
        "cases": cases,
        "successful_cases": len(successful),
        "error_cases": cases - len(successful),
        "http_status_counts": status_counts,
        "empty_translation_cases": sum(
            1 for entry in successful if not str(entry["text"]).strip()
        ),
        "corpus_bleu": round(calculate_corpus_bleu(references, hypotheses), 2)
        if successful
        else 0.0,
        "avg_sentence_bleu": round(
            statistics.fmean([entry["sentence_bleu"] for entry in successful]), 2
        )
        if successful
        else 0.0,
        "avg_chrf": round(
            statistics.fmean([entry["chrf"] for entry in successful]), 2
        )
        if successful
        else 0.0,
        "em_percent": bootstrap_ci(
            [entry["em"] * 100.0 for entry in successful]
        ),
        "latency_ms": _summary(
            [entry["elapsed_ms"] for entry in successful]
        ),
    }


def _translation_delta(records: list[dict[str, Any]]) -> dict[str, float]:
    e2e = _translation_slice(records, "translation_e2e")
    mt = _translation_slice(records, "translation_mt")
    e2e_em = e2e["em_percent"].get("mean")
    mt_em = mt["em_percent"].get("mean")
    e2e_p50 = e2e["latency_ms"].get("p50")
    mt_p50 = mt["latency_ms"].get("p50")
    return {
        "corpus_bleu": round(e2e["corpus_bleu"] - mt["corpus_bleu"], 2),
        "avg_sentence_bleu": round(e2e["avg_sentence_bleu"] - mt["avg_sentence_bleu"], 2),
        "avg_chrf": round(e2e["avg_chrf"] - mt["avg_chrf"], 2),
        "em_percent": round((e2e_em or 0.0) - (mt_em or 0.0), 2),
        "latency_p50_ms": round((e2e_p50 or 0.0) - (mt_p50 or 0.0), 2),
    }


def _fmt_ci(metric: dict[str, Any] | None, suffix: str = "%") -> str:
    if not metric or metric.get("mean") is None:
        return "n/a"
    if metric.get("count", 0) < 2:
        return f"{metric['mean']}{suffix} (n={metric['count']})"
    return (
        f"{metric['mean']}{suffix} "
        f"[{metric['ci_low']}-{metric['ci_high']}{suffix}, "
        f"n={metric['count']}]"
    )


def _fmt_value(value: Any, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value}{suffix}"


def _fmt_reasons(reasons: list[str]) -> str:
    return ", ".join(reasons) if reasons else "clean"


def _render_retry_section(data: dict[str, Any]) -> list[str]:
    retry = data.get("retry") or {}
    retried = retry.get("items") or []
    lines = [
        "### Retry log",
        "",
        f"- Max attempts per sample: {retry.get('max_attempts', MAX_ATTEMPTS)}",
        f"- Retried samples: {retry.get('retried_cases', 0)}",
        f"- Recovered after retry: {retry.get('recovered_cases', 0)}",
        f"- Still failing after retry: {retry.get('still_failed_cases', 0)}",
        "",
    ]
    if not retried:
        lines.extend(
            [
                "No sample required a retry.",
                "",
            ]
        )
        return lines

    lines.extend(
        [
            "| Sample | First attempt issue | Retry issue | Final used |",
            "| :--- | :--- | :--- | ---: |",
        ]
    )
    for item in retried:
        lines.append(
            f"| `{item['id']}` | "
            f"{_fmt_reasons(item.get('first_attempt_reasons', []))} | "
            f"{_fmt_reasons(item.get('retry_attempt_reasons', []))} | "
            f"{item.get('final_attempt')} |"
        )
    lines.append("")
    return lines


def _render_dataset_section(name: str, data: dict[str, Any]) -> list[str]:
    metadata = data["metadata"]
    ocr = data["ocr"]
    overall = ocr["overall"]
    translation = data["translation"]
    e2e = translation["end_to_end"]
    mt = translation["mt_separate"]
    delta = translation["delta_e2e_minus_mt_separate"]
    lines = [
        f"## Dataset `{name}`",
        "",
        f"- Name: `{metadata.get('name')}`",
        f"- Dataset: `{metadata.get('dataset')}`",
        f"- Source: `{metadata.get('source')}`",
        f"- Manifest: `{metadata.get('manifest_path')}`",
        f"- License: `{metadata.get('license')}`",
        f"- Language pair: `{metadata.get('source_language')}` -> "
        f"`{metadata.get('target_language')}`",
        f"- Samples: {metadata.get('returned_samples')} "
        f"(available {metadata.get('available_samples')})",
        f"- Review statuses: `{metadata.get('review_statuses')}`",
    ]
    for warning in metadata.get("warnings") or []:
        lines.append(f"- **Warning**: {warning}")
    fallbacks = metadata.get("extension_fallbacks") or []
    if fallbacks:
        lines.append(
            f"- Extension fallbacks ({len(fallbacks)}): `{', '.join(fallbacks)}`"
        )
    lines.extend(
        [
            "",
            "### OCR",
            "",
            "| Metric | Result |",
            "| :--- | ---: |",
            f"| Cases | {ocr['cases']} |",
            f"| Successful (HTTP 200) | {ocr['successful_cases']} |",
            f"| HTTP status counts | {ocr['http_status_counts']} |",
            f"| **Micro-CER** | {_fmt_ci(overall.get('cer_micro_percent'))} |",
            f"| CER median | {_fmt_value(overall.get('cer_median_percent'), '%')} |",
            f"| CER macro mean | {_fmt_ci(overall.get('cer_percent'))} |",
            f"| Exact match | {_fmt_ci(overall.get('em_percent'))} |",
            f"| Exact match without diacritics | "
            f"{_fmt_ci(overall.get('em_without_diacritics_percent'))} |",
            f"| Diacritic-only errors (vi) | "
            f"{overall.get('diacritic_only_error_cases', 0)} |",
            f"| Description-like output | "
            f"{overall.get('description_like_cases', 0)} |",
            f"| Degenerate output | {overall.get('degenerate_cases', 0)} |",
            f"| Empty extracted text | {overall.get('empty_text_cases', 0)} |",
            f"| WER | {_fmt_ci(overall.get('wer_percent'))} |",
            f"| Latency p50 / p95 | "
            f"{overall.get('latency_ms', {}).get('p50')} / "
            f"{overall.get('latency_ms', {}).get('p95')} ms |",
            "",
            *_render_retry_section(data),
            "### Translation",
            "",
            "`End-to-end` reads the image and translates in one `/api/ocr` call; "
            "`MT separate` translates the manifest `expected_ocr` text with `/api/translate` "
            "so OCR errors are excluded from the translation score.",
            "",
            "| Metric | End-to-end | MT separate | Delta (E2E - MT) |",
            "| :--- | ---: | ---: | ---: |",
            f"| Cases | {e2e['cases']} | {mt['cases']} | - |",
            f"| Successful | {e2e['successful_cases']} | {mt['successful_cases']} | - |",
            f"| Error cases | {e2e['error_cases']} | {mt['error_cases']} | - |",
            f"| Corpus BLEU | {e2e['corpus_bleu']} | {mt['corpus_bleu']} | "
            f"{delta['corpus_bleu']} |",
            f"| Avg sentence BLEU | {e2e['avg_sentence_bleu']} | "
            f"{mt['avg_sentence_bleu']} | {delta['avg_sentence_bleu']} |",
            f"| Avg chrF++ | {e2e['avg_chrf']} | {mt['avg_chrf']} | "
            f"{delta['avg_chrf']} |",
            f"| Normalized EM | {_fmt_ci(e2e['em_percent'])} | "
            f"{_fmt_ci(mt['em_percent'])} | {delta['em_percent']}% |",
            f"| Empty translations | {e2e['empty_translation_cases']} | "
            f"{mt['empty_translation_cases']} | - |",
            f"| Latency p50 / p95 | "
            f"{e2e['latency_ms'].get('p50')} / {e2e['latency_ms'].get('p95')} ms | "
            f"{mt['latency_ms'].get('p50')} / {mt['latency_ms'].get('p95')} ms | "
            f"{delta['latency_p50_ms']} ms (p50) |",
            "",
            f"> References for `{name}` carry `review_status` values "
            f"`{metadata.get('review_statuses')}`; `draft` entries are not "
            "human-reviewed gold references.",
            "",
        ]
    )
    return lines


def _render_markdown(results: dict[str, Any]) -> str:
    lines = [
        "# Image OCR + Translation Benchmark",
        "",
        f"- Timestamp: `{results['timestamp']}`",
        f"- Base URL: `{results['base_url']}`",
        f"- Datasets: `{', '.join(results['datasets'])}`",
        "",
        "Metrics: OCR uses Micro-CER (`sum(edits)/sum(ref_chars)`), CER median, "
        "exact match with and without diacritics, WER, and latency. Translation "
        "uses corpus BLEU, average sentence BLEU, average chrF++, normalized EM, "
        "and latency. Measured only; no pass/fail threshold is defined.",
        "",
    ]
    for name, data in results["datasets"].items():
        lines.extend(_render_dataset_section(name, data))
    lines.extend(
        [
            "## Notes",
            "",
            "- Only the dataset manifests (`en-vi.json`, `vi-en.json`) are used; "
            "no labels or references from other datasets are merged.",
            "- End-to-end translation quality is measured on `/api/ocr` output with "
            "`include_translation=true`; separate MT translates `expected_ocr` "
            "directly through `/api/translate`.",
            "- Each sample gets at most one retry when a request fails or returns "
            "empty/degenerate text; aggregate metrics use the post-retry result.",
            "- Description-like output is reported but not retried.",
            "- Draft references are reported as-is and labelled as not human-reviewed.",
            "- Requests are sent sequentially to avoid inference contention.",
            "",
        ]
    )
    return "\n".join(lines)


def _write_reports(
    results: dict[str, Any],
    json_path: Path,
    markdown_path: Path,
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    markdown_path.write_text(_render_markdown(results), encoding="utf-8")


async def run_benchmark(
    base_url: str,
    datasets: list[str],
    limit: int | None,
    cache_dir: Path,
) -> dict[str, Any]:
    results: dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "base_url": base_url,
        "datasets": {},
    }
    for name in datasets:
        print(f"\n--- Dataset {name} ---")
        results["datasets"][name] = await run_dataset(
            name=name,
            base_url=base_url,
            limit=limit,
            cache_dir=cache_dir,
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the bilingual image OCR + translation benchmark."
    )
    parser.add_argument(
        "--datasets",
        default=",".join(IMAGE_PAIR_DATASETS),
        help="Comma-separated dataset names (en-vi, vi-en).",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional per-dataset sample limit for smoke tests.",
    )
    parser.add_argument(
        "--cache-dir",
        default=str(DEFAULT_CACHE_DIR),
        help="Benchmark cache directory containing the pair datasets.",
    )
    parser.add_argument("--json-output", default=str(DEFAULT_JSON_OUTPUT))
    parser.add_argument("--markdown-output", default=str(DEFAULT_MARKDOWN_OUTPUT))
    args = parser.parse_args()

    datasets = [
        name.strip().lower()
        for name in str(args.datasets).split(",")
        if name.strip()
    ]
    unknown = [name for name in datasets if name not in IMAGE_PAIR_DATASETS]
    if unknown:
        raise SystemExit(
            f"Unknown dataset(s): {unknown}. Valid: {sorted(IMAGE_PAIR_DATASETS)}"
        )
    if args.limit is not None and args.limit <= 0:
        raise SystemExit("--limit must be a positive integer")

    try:
        health = httpx.get(f"{args.base_url}/health", timeout=5.0)
        health.raise_for_status()
    except Exception as exc:
        raise SystemExit(
            f"Backend is not reachable at {args.base_url}: {exc}"
        ) from exc

    results = asyncio.run(
        run_benchmark(
            base_url=args.base_url,
            datasets=datasets,
            limit=args.limit,
            cache_dir=Path(args.cache_dir),
        )
    )
    _write_reports(
        results,
        Path(args.json_output),
        Path(args.markdown_output),
    )
    print(f"\n[OK] JSON: {args.json_output}")
    print(f"[OK] Markdown: {args.markdown_output}")


if __name__ == "__main__":
    main()
