"""Tests for the bilingual image OCR + translation benchmark."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.dataset_loader import (
    _safe_extract_zip,
    get_image_pair_samples,
)


def _write_png(path: Path) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (255, 255, 255)).save(path)


def _manifest_entry(sample_id: str, image: str) -> dict[str, str]:
    return {
        "id": sample_id,
        "image": image,
        "source_language": "en",
        "target_language": "vi",
        "expected_ocr": "WET FLOOR",
        "expected_translation": "Sàn ướt.",
        "review_status": "draft",
    }


def test_get_image_pair_samples_reads_extracted_manifest(tmp_path) -> None:
    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "abc.png")
    manifest = [_manifest_entry("abc", "en-vi/abc.png")]
    (dataset_dir / "en-vi.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )

    samples, metadata = get_image_pair_samples("en-vi", cache_dir=tmp_path)

    assert len(samples) == 1
    assert samples[0]["id"] == "abc"
    assert Path(samples[0]["image_path"]).is_file()
    assert samples[0]["expected_ocr"] == "WET FLOOR"
    assert samples[0]["expected_translation"] == "Sàn ướt."
    assert metadata["source"] == "cache"
    assert metadata["available_samples"] == 1
    assert metadata["returned_samples"] == 1
    assert metadata["draft_samples"] == 1
    assert any("draft" in warning for warning in metadata["warnings"])


def test_get_image_pair_samples_resolves_extension_fallback(tmp_path) -> None:
    dataset_dir = tmp_path / "vi-en-20260101T000000Z-1-001" / "vi-en"
    _write_png(dataset_dir / "img1.jpg")
    manifest = [
        {
            "id": "img1",
            "image": "vi-en/img1.webp",
            "source_language": "vi",
            "target_language": "en",
            "expected_ocr": "XIN CHÀO",
            "expected_translation": "Hello.",
            "review_status": "draft",
        }
    ]
    (dataset_dir / "vi-en.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )

    samples, metadata = get_image_pair_samples("vi-en", cache_dir=tmp_path)

    assert len(samples) == 1
    assert Path(samples[0]["image_path"]).name == "img1.jpg"
    assert metadata["extension_fallbacks"] == ["img1"]


def test_get_image_pair_samples_resolves_relative_to_manifest_dir(tmp_path) -> None:
    dataset_dir = tmp_path / "vi-en-20260101T000000Z-1-001" / "vi-en"
    _write_png(dataset_dir / "img2.jpg")
    manifest = [
        {
            "id": "img2",
            "image": "img2.jpg",
            "source_language": "vi",
            "target_language": "en",
            "expected_ocr": "XIN CHÀO",
            "expected_translation": "Hello.",
            "review_status": "draft",
        }
    ]
    (dataset_dir / "vi-en.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )

    samples, _ = get_image_pair_samples("vi-en", cache_dir=tmp_path)

    assert len(samples) == 1
    assert Path(samples[0]["image_path"]).name == "img2.jpg"


def test_get_image_pair_samples_extracts_manifest_from_zip(tmp_path) -> None:
    import zipfile

    archive_path = tmp_path / "en-vi-20260101T000000Z-1-001.zip"
    manifest = [_manifest_entry("abc", "en-vi/abc.png")]
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("en-vi/en-vi.json", json.dumps(manifest))
        archive.writestr("en-vi/abc.png", b"not-a-real-png")

    samples, metadata = get_image_pair_samples("en-vi", cache_dir=tmp_path)

    assert len(samples) == 1
    assert metadata["source"] == "cache_zip_extracted"
    assert Path(samples[0]["image_path"]).is_file()


def test_get_image_pair_samples_rejects_unknown_dataset(tmp_path) -> None:
    with pytest.raises(ValueError, match="Unknown image pair dataset"):
        get_image_pair_samples("xx-yy", cache_dir=tmp_path)


def test_get_image_pair_samples_missing_manifest(tmp_path) -> None:
    with pytest.raises(ValueError, match="not found"):
        get_image_pair_samples("en-vi", cache_dir=tmp_path)


def test_get_image_pair_samples_validates_schema(tmp_path) -> None:
    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "abc.png")
    manifest = [{"id": "abc", "image": "en-vi/abc.png"}]
    (dataset_dir / "en-vi.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="missing fields"):
        get_image_pair_samples("en-vi", cache_dir=tmp_path)


def test_get_image_pair_samples_rejects_missing_image(tmp_path) -> None:
    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    dataset_dir.mkdir(parents=True)
    manifest = [_manifest_entry("abc", "en-vi/abc.png")]
    (dataset_dir / "en-vi.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="not found"):
        get_image_pair_samples("en-vi", cache_dir=tmp_path)


def test_get_image_pair_samples_rejects_duplicate_ids(tmp_path) -> None:
    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "abc.png")
    manifest = [
        _manifest_entry("abc", "en-vi/abc.png"),
        _manifest_entry("abc", "en-vi/abc.png"),
    ]
    (dataset_dir / "en-vi.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate sample id"):
        get_image_pair_samples("en-vi", cache_dir=tmp_path)


def test_get_image_pair_samples_applies_limit(tmp_path) -> None:
    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "a.png")
    _write_png(dataset_dir / "b.png")
    manifest = [
        _manifest_entry("a", "en-vi/a.png"),
        _manifest_entry("b", "en-vi/b.png"),
    ]
    (dataset_dir / "en-vi.json").write_text(json.dumps(manifest), encoding="utf-8")

    samples, metadata = get_image_pair_samples("en-vi", limit=1, cache_dir=tmp_path)

    assert len(samples) == 1
    assert metadata["returned_samples"] == 1
    assert metadata["available_samples"] == 2


def test_safe_extract_zip_rejects_path_traversal(tmp_path) -> None:
    import zipfile

    archive_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../escape.txt", "nope")

    with pytest.raises(ValueError, match="Refusing to extract"):
        _safe_extract_zip(archive_path, tmp_path / "extract")


def test_benchmark_script_scores_ocr_and_translation(monkeypatch, tmp_path) -> None:
    from scripts import benchmark_image_translation as bench

    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "abc.png")
    manifest = [_manifest_entry("abc", "en-vi/abc.png")]
    (dataset_dir / "en-vi.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )

    class FakeResponse:
        def __init__(self, status_code: int, payload: dict[str, object]):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, **kwargs):
            if url.endswith("/api/ocr"):
                return FakeResponse(
                    200,
                    {
                        "extracted_text": "WET FLOOR",
                        "translated_text": "Sàn ướt.",
                        "elapsed_ms": 123.4,
                    },
                )
            return FakeResponse(200, {"translated_text": "Sàn ướt."})

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: FakeClient())

    result = bench.asyncio.run(
        bench.run_dataset(
            name="en-vi",
            base_url="http://test",
            limit=None,
            cache_dir=tmp_path,
        )
    )

    assert result["ocr"]["cases"] == 1
    assert result["ocr"]["overall"]["cer_micro_percent"]["mean"] == 0.0
    assert result["ocr"]["overall"]["em_percent"]["mean"] == 100.0
    assert result["translation"]["end_to_end"]["corpus_bleu"] == 100.0
    assert result["translation"]["mt_separate"]["corpus_bleu"] == 100.0
    item = result["items"][0]
    assert item["translation_e2e"]["status"] == 200
    assert item["translation_mt"]["status"] == 200


def test_benchmark_markdown_reports_draft_warning(tmp_path) -> None:
    from scripts import benchmark_image_translation as bench

    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "abc.png")
    manifest = [_manifest_entry("abc", "en-vi/abc.png")]
    (dataset_dir / "en-vi.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )
    samples, metadata = get_image_pair_samples("en-vi", cache_dir=tmp_path)
    record = {
        "id": "abc",
        "status": 200,
        "elapsed_ms": 10.0,
        "expected_ocr": "WET FLOOR",
        "expected_translation": "Sàn ướt.",
        "translation_e2e": {"status": 200, "text": "Sàn ướt.", "elapsed_ms": 5.0,
                            "sentence_bleu": 100.0, "chrf": 100.0, "em": 1.0},
        "translation_mt": {"status": 200, "text": "Sàn ướt.", "elapsed_ms": 4.0,
                           "sentence_bleu": 100.0, "chrf": 100.0, "em": 1.0},
        **bench._score_ocr_fields(samples[0], 200, "WET FLOOR"),
    }
    data = {
        "metadata": metadata,
        "ocr": {
            "cases": 1,
            "successful_cases": 1,
            "http_status_counts": {"200": 1},
            "overall": bench._ocr_slice([record]),
        },
        "translation": {
            "end_to_end": bench._translation_slice([record], "translation_e2e"),
            "mt_separate": bench._translation_slice([record], "translation_mt"),
            "delta_e2e_minus_mt_separate": bench._translation_delta([record]),
        },
        "items": [record],
    }
    results = {
        "timestamp": "2026-01-01T00:00:00+0000",
        "base_url": "http://test",
        "datasets": {"en-vi": data},
    }

    markdown = bench._render_markdown(results)

    assert "review_status" in markdown
    assert "draft" in markdown
    assert "MT separate" in markdown


def _setup_retry_dataset(tmp_path):
    dataset_dir = tmp_path / "en-vi-20260101T000000Z-1-001" / "en-vi"
    _write_png(dataset_dir / "abc.png")
    manifest = [_manifest_entry("abc", "en-vi/abc.png")]
    (dataset_dir / "en-vi.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, object]):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def _install_fake_client(monkeypatch, ocr_responses, translate_responses=None):
    import httpx

    ocr_queue = list(ocr_responses)
    translate_queue = list(translate_responses or [])
    calls = {"ocr": 0, "translate": 0}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, **kwargs):
            if url.endswith("/api/ocr"):
                calls["ocr"] += 1
                return ocr_queue.pop(0)
            calls["translate"] += 1
            if translate_queue:
                return translate_queue.pop(0)
            return _FakeResponse(200, {"translated_text": "Sàn ướt."})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: FakeClient())
    return calls


def test_benchmark_retries_once_and_uses_retry_result(monkeypatch, tmp_path) -> None:
    from scripts import benchmark_image_translation as bench

    _setup_retry_dataset(tmp_path)
    calls = _install_fake_client(
        monkeypatch,
        ocr_responses=[
            _FakeResponse(502, {"detail": "empty response"}),
            _FakeResponse(
                200,
                {
                    "extracted_text": "WET FLOOR",
                    "translated_text": "Sàn ướt.",
                    "elapsed_ms": 50.0,
                },
            ),
        ],
    )

    result = bench.asyncio.run(
        bench.run_dataset(
            name="en-vi",
            base_url="http://test",
            limit=None,
            cache_dir=tmp_path,
        )
    )

    assert calls["ocr"] == 2
    assert result["ocr"]["successful_cases"] == 1
    assert result["ocr"]["overall"]["cer_micro_percent"]["mean"] == 0.0
    assert result["retry"]["retried_cases"] == 1
    assert result["retry"]["recovered_cases"] == 1
    assert result["retry"]["still_failed_cases"] == 0
    item = result["items"][0]
    assert item["final_attempt"] == 2
    assert len(item["attempts"]) == 2
    assert item["attempts"][0]["status"] == 502
    assert item["attempts"][0]["retry_reasons"] == ["ocr_http_502", "e2e_http_502"]
    assert item["attempts"][1]["retry_reasons"] == []
    assert item["status"] == 200


def test_benchmark_does_not_retry_clean_sample(monkeypatch, tmp_path) -> None:
    from scripts import benchmark_image_translation as bench

    _setup_retry_dataset(tmp_path)
    calls = _install_fake_client(
        monkeypatch,
        ocr_responses=[
            _FakeResponse(
                200,
                {
                    "extracted_text": "WET FLOOR",
                    "translated_text": "Sàn ướt.",
                    "elapsed_ms": 50.0,
                },
            )
        ],
    )

    result = bench.asyncio.run(
        bench.run_dataset(
            name="en-vi",
            base_url="http://test",
            limit=None,
            cache_dir=tmp_path,
        )
    )

    assert calls["ocr"] == 1
    assert calls["translate"] == 1
    assert result["retry"]["retried_cases"] == 0
    item = result["items"][0]
    assert item["final_attempt"] == 1
    assert len(item["attempts"]) == 1


def test_benchmark_retries_degenerate_and_records_still_failed(
    monkeypatch,
    tmp_path,
) -> None:
    from scripts import benchmark_image_translation as bench

    _setup_retry_dataset(tmp_path)
    _install_fake_client(
        monkeypatch,
        ocr_responses=[
            _FakeResponse(
                200,
                {
                    "extracted_text": "<start_of_image>",
                    "translated_text": "",
                    "elapsed_ms": 40.0,
                },
            ),
            _FakeResponse(
                200,
                {
                    "extracted_text": "<start_of_image>",
                    "translated_text": "",
                    "elapsed_ms": 45.0,
                },
            ),
        ],
    )

    result = bench.asyncio.run(
        bench.run_dataset(
            name="en-vi",
            base_url="http://test",
            limit=None,
            cache_dir=tmp_path,
        )
    )

    assert result["ocr"]["successful_cases"] == 1
    assert result["ocr"]["overall"]["degenerate_cases"] == 1
    assert result["retry"]["retried_cases"] == 1
    assert result["retry"]["recovered_cases"] == 0
    assert result["retry"]["still_failed_cases"] == 1
    assert result["retry"]["still_failed_ids"] == ["abc"]
    item = result["items"][0]
    assert item["final_attempt"] == 2
    assert "ocr_degenerate" in item["attempts"][0]["retry_reasons"]
    assert item["attempts"][1]["retry_reasons"] == item["attempts"][0]["retry_reasons"]


def test_display_path_is_relative_to_repo_root() -> None:
    from scripts import benchmark_image_translation as bench

    repo_file = bench.ROOT_DIR / "backend" / "benchmarks" / "cache" / "x.json"
    assert bench._display_path(str(repo_file)) == "backend/benchmarks/cache/x.json"
    assert bench._display_path("/outside/path/x.json") == "/outside/path/x.json"
    assert bench._display_path(None) is None


def test_benchmark_retry_markdown_section(tmp_path) -> None:
    from scripts import benchmark_image_translation as bench

    _setup_retry_dataset(tmp_path)
    samples, metadata = get_image_pair_samples("en-vi", cache_dir=tmp_path)
    record = {
        "id": "abc",
        "dataset": "en-vi",
        "status": 200,
        "elapsed_ms": 10.0,
        "expected_ocr": "WET FLOOR",
        "expected_translation": "Sàn ướt.",
        "translation_e2e": {"status": 200, "text": "Sàn ướt.", "elapsed_ms": 5.0,
                            "sentence_bleu": 100.0, "chrf": 100.0, "em": 1.0,
                            "error": None},
        "translation_mt": {"status": 200, "text": "Sàn ướt.", "elapsed_ms": 4.0,
                           "sentence_bleu": 100.0, "chrf": 100.0, "em": 1.0,
                           "error": None},
        "retry_reasons": [],
        "attempts": [
            {
                "attempt": 1,
                "status": 502,
                "elapsed_ms": 10.0,
                "extracted_text": "",
                "translation_e2e": {"status": 502, "text": "", "elapsed_ms": 0.0,
                                    "sentence_bleu": 0.0, "chrf": 0.0, "em": 0.0,
                                    "error": "boom"},
                "translation_mt": {"status": 200, "text": "Sàn ướt.", "elapsed_ms": 4.0,
                                   "sentence_bleu": 100.0, "chrf": 100.0, "em": 1.0,
                                   "error": None},
                "cer": 100.0,
                "em": 0.0,
                "em_without_diacritics": 0.0,
                "empty_text": False,
                "degenerate": False,
                "description_like": False,
                "diacritic_only_error": False,
                "retry_reasons": ["ocr_http_502", "e2e_http_502"],
            }
        ],
        **bench._score_ocr_fields(samples[0], 200, "WET FLOOR"),
    }
    data = {
        "metadata": metadata,
        "ocr": {
            "cases": 1,
            "successful_cases": 1,
            "http_status_counts": {"200": 1},
            "overall": bench._ocr_slice([record]),
        },
        "translation": {
            "end_to_end": bench._translation_slice([record], "translation_e2e"),
            "mt_separate": bench._translation_slice([record], "translation_mt"),
            "delta_e2e_minus_mt_separate": bench._translation_delta([record]),
        },
        "retry": {
            "max_attempts": 2,
            "retried_cases": 1,
            "recovered_cases": 1,
            "still_failed_cases": 0,
            "items": [
                {
                    "id": "abc",
                    "first_attempt_reasons": ["ocr_http_502"],
                    "retry_attempt_reasons": [],
                    "final_attempt": 2,
                }
            ],
        },
        "items": [record],
    }
    results = {
        "timestamp": "2026-01-01T00:00:00+0000",
        "base_url": "http://test",
        "datasets": {"en-vi": data},
    }

    markdown = bench._render_markdown(results)

    assert "### Retry log" in markdown
    assert "ocr_http_502" in markdown
    assert "recovered" in markdown.lower()
