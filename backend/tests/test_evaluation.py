"""
Unit tests for the Evaluation Framework (metrics and dataset loading).
"""
from __future__ import annotations

import asyncio
import json
import unicodedata
from types import SimpleNamespace

import numpy as np
import pytest
from app.core.config import settings
from app.models.asr_adapter import ASRAdapter
from benchmarks import dataset_loader
from benchmarks.dataset_loader import (
    BUILTIN_FLORES_PAIRS,
    CONTEXT_PRESET_TARGETS,
    DEFAULT_CACHE_DIR,
    MIN_EVAL_SAMPLES,
    _parse_fleurs_tsv,
    get_asr_samples,
    get_context_dataset,
    get_fleurs_asr_dataset,
    get_flores_dataset,
    get_flores_samples,
    get_mdpbench_samples,
    get_tts_samples,
    load_context_dataset,
)
from benchmarks.metrics import (
    bootstrap_ci,
    bootstrap_ratio_ci,
    calculate_cer,
    calculate_cer_counts,
    calculate_corpus_bleu,
    calculate_sentence_bleu,
    calculate_sentence_chrf,
    calculate_wer,
    cjk_normalize,
    diacritic_only_difference,
    evaluate_context_preset_sample,
    normalized_exact_match,
    strip_diacritics,
)


def test_wer_exact_match() -> None:
    ref = "Xin chào tôi là trợ lý phiên dịch"
    hyp = "Xin chào tôi là trợ lý phiên dịch"
    assert calculate_wer(ref, hyp) == 0.0


def test_wer_difference() -> None:
    ref = "xin chào nam"
    hyp = "xin chào bắc"
    wer = calculate_wer(ref, hyp)
    # 1 substitution out of 3 words
    assert abs(wer - (1.0 / 3.0)) < 1e-4


def test_cer_exact_match() -> None:
    ref = "công nghệ thông tin"
    hyp = "công nghệ thông tin"
    assert calculate_cer(ref, hyp) == 0.0


def test_cer_difference() -> None:
    ref = "abc"
    hyp = "abd"
    cer = calculate_cer(ref, hyp)
    assert abs(cer - (1.0 / 3.0)) < 1e-4


def test_bleu_exact_match() -> None:
    ref = "The quick brown fox jumps over the lazy dog"
    hyp = "The quick brown fox jumps over the lazy dog"
    score = calculate_sentence_bleu(ref, hyp)
    assert score > 99.0


def test_chrf_exact_match() -> None:
    ref = "Xin chào các bạn đã đến với hệ thống dịch đa phương thức"
    hyp = "Xin chào các bạn đã đến với hệ thống dịch đa phương thức"
    score = calculate_sentence_chrf(ref, hyp)
    assert score > 95.0


def test_bleu_short_perfect_sentence() -> None:
    score = calculate_sentence_bleu("xin chào", "xin chào")
    assert score == 100.0


def test_corpus_bleu_perfect() -> None:
    references = ["xin chào", "tôi là trợ lý"]
    hypotheses = ["xin chào", "tôi là trợ lý"]
    assert calculate_corpus_bleu(references, hypotheses) == 100.0


def test_corpus_bleu_length_mismatch() -> None:
    assert calculate_corpus_bleu(["một"], []) == 0.0


def test_metrics_treat_nfc_and_nfd_as_identical() -> None:
    nfc = "Tiếng Việt có dấu"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd

    assert calculate_wer(nfc, nfd) == 0.0
    assert calculate_cer(nfc, nfd) == 0.0
    assert calculate_sentence_bleu(nfc, nfd) == 100.0
    assert calculate_sentence_chrf(nfc, nfd) == 100.0


def test_context_keyword_matches_decomposed_unicode() -> None:
    nfd_keyword = unicodedata.normalize("NFD", "quý khách")
    res = evaluate_context_preset_sample(
        preset="Formal",
        hypothesis=f"Kính gửi {nfd_keyword}, cảm ơn.",
        required_keywords=["quý khách"],
        forbidden_keywords=[],
    )
    assert res["passed"] is True
    assert res["found_required"] == ["quý khách"]


def test_builtin_flores_pairs_are_verified_when_cache_exists() -> None:
    cache_file = DEFAULT_CACHE_DIR / "flores200_en_vi.json"
    if not cache_file.exists():
        pytest.skip("FLORES cache not present; skipping offline provenance check")

    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    cached_pairs = {(item["source"], item["reference"]) for item in cached}
    missing = [
        pair
        for pair in BUILTIN_FLORES_PAIRS
        if (pair["source"], pair["reference"]) not in cached_pairs
    ]
    assert not missing


def test_cjk_normalize_drops_all_whitespace() -> None:
    assert cjk_normalize(" 欢迎 来到 城市 图书馆 ") == "欢迎来到城市图书馆"
    assert cjk_normalize("市立 図書館") == "市立図書館"


def test_normalized_exact_match_latin_is_case_and_punctuation_insensitive() -> None:
    assert normalized_exact_match("Hello, World!", "hello world") == 1.0
    assert normalized_exact_match("xin chào", "Xin chào.") == 1.0
    assert normalized_exact_match("xin chào", "xin chao") == 0.0


def test_normalized_exact_match_cjk_ignores_spacing() -> None:
    assert normalized_exact_match("欢迎来到城市图书馆", "欢迎 来到 城市 图书馆", cjk=True) == 1.0
    assert normalized_exact_match("欢迎", "欢迎光临", cjk=True) == 0.0


def test_normalized_exact_match_empty_reference() -> None:
    assert normalized_exact_match("", "") == 1.0
    assert normalized_exact_match("", "something") == 0.0


def test_bootstrap_ci_empty_and_single() -> None:
    empty = bootstrap_ci([])
    assert empty["count"] == 0 and empty["mean"] is None

    single = bootstrap_ci([12.5])
    assert single["count"] == 1
    assert single["ci_low"] == single["ci_high"] == single["mean"] == 12.5


def test_bootstrap_ci_is_deterministic_and_brackets_mean() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    first = bootstrap_ci(values, iterations=200, seed=7)
    second = bootstrap_ci(values, iterations=200, seed=7)
    assert first == second
    assert first["count"] == 5
    assert first["ci_low"] <= first["mean"] <= first["ci_high"]
    assert first["ci_level"] == 95.0


def test_get_mdpbench_samples_filters_cache_offline(tmp_path) -> None:
    image_dir = tmp_path / "mdpbench" / "MDPBench_img_public"
    image_dir.mkdir(parents=True)
    # MDPBench split rule: a stem with exactly 3 underscore-parts is a digital scan.
    (image_dir / "vi_doc_01.png").write_bytes(b"fake")
    (image_dir / "vi_newspaper_01_indoor_light_top_wrinkle.jpg").write_bytes(b"fake")
    (image_dir / "en_doc_02.png").write_bytes(b"fake")

    records = [
        {
            "layout_dets": [
                {"category_type": "text_block", "order": 2, "text": "thứ hai"},
                {"category_type": "title", "order": 1, "text": "Tiêu đề"},
                {"category_type": "figure", "order": 0, "text": None},
            ],
            "page_info": {
                "image_path": "vi_doc_01.png",
                "page_attribute": {"language": "Vietnamese"},
            },
        },
        {
            "layout_dets": [
                {"category_type": "text_block", "order": 0, "text": "ảnh chụp"},
            ],
            "page_info": {
                "image_path": "vi_newspaper_01_indoor_light_top_wrinkle.jpg",
                "page_attribute": {"language": "Vietnamese"},
            },
        },
        {
            "layout_dets": [
                {"category_type": "text_block", "order": 0, "text": "english"},
            ],
            "page_info": {
                "image_path": "en_doc_02.png",
                "page_attribute": {"language": "English"},
            },
        },
    ]
    (tmp_path / "mdpbench" / "MDPBench_public.json").write_text(
        json.dumps(records, ensure_ascii=False),
        encoding="utf-8",
    )

    samples, meta = get_mdpbench_samples(
        languages=["vi"],
        split="digital",
        limit=10,
        cache_dir=tmp_path / "mdpbench",
        allow_download=False,
    )
    assert [s["id"] for s in samples] == ["vi_doc_01"]
    assert samples[0]["source_language"] == "vi"
    assert samples[0]["ref_text"] == "Tiêu đề\nthứ hai"
    assert samples[0]["split"] == "digital"
    assert meta["returned_samples"] == 1
    assert meta["source"] == "cache"


def test_get_mdpbench_samples_offline_without_json(tmp_path) -> None:
    samples, meta = get_mdpbench_samples(
        languages=["vi"],
        cache_dir=tmp_path / "missing",
        allow_download=False,
    )
    assert samples == []
    assert meta["returned_samples"] == 0
    assert meta["error"] == "JSON not cached"


def test_get_vintext_samples_crops_instances_offline(tmp_path) -> None:
    import io
    import pathlib
    import zipfile

    from benchmarks.dataset_loader import get_vintext_samples
    from PIL import Image

    image = Image.new("RGB", (80, 40), color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    label = "5,5,60,5,60,30,5,30,WELCOME\n0,0,4,0,4,4,0,4,###\n10,10,50,10,50,20,10,20,XY\n"
    zip_path = tmp_path / "vintext" / "vintext_original.zip"
    zip_path.parent.mkdir(parents=True)
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("vietnamese/unseen_test_images/im0001.jpg", buffer.getvalue())
        archive.writestr("vietnamese/labels/gt_1.txt", label)

    samples, meta = get_vintext_samples(
        split="test",
        limit=10,
        cache_dir=tmp_path / "vintext",
        allow_download=False,
    )
    assert {sample["ref_text"] for sample in samples} == {"WELCOME", "XY"}
    assert all(sample["source_language"] == "vi" for sample in samples)
    assert all(sample["split"] == "test" for sample in samples)
    assert all(sample["image_path"].endswith(".png") for sample in samples)
    assert all(pathlib.Path(sample["image_path"]).exists() for sample in samples)
    assert meta["returned_samples"] == 2
    assert meta["available_samples"] == 2
    assert meta["source"] == "cache"


def test_get_vintext_samples_offline_without_zip(tmp_path) -> None:
    from benchmarks.dataset_loader import get_vintext_samples

    samples, meta = get_vintext_samples(
        split="test",
        cache_dir=tmp_path / "missing",
        allow_download=False,
    )
    assert samples == []
    assert meta["error"] == "zip not cached"


def test_get_icdar_mlt_samples_offline_without_cache(tmp_path) -> None:
    from benchmarks.dataset_loader import get_icdar_mlt_samples

    samples, meta = get_icdar_mlt_samples(
        languages=["en"],
        limit=5,
        cache_dir=tmp_path / "missing",
        allow_download=False,
    )
    assert samples == []
    assert "not cached" in meta["error"]


def test_parse_vintext_label_skips_malformed_lines() -> None:
    from benchmarks.dataset_loader import _parse_vintext_label

    records = _parse_vintext_label("1,2,3,4,5,6,7,8,hello\nbad,line\n1,2,3,4,5,6,7,8,with,comma\n")
    assert [record["text"] for record in records] == ["hello", "with,comma"]
    assert records[0]["bbox"] == (1.0, 2.0, 7.0, 8.0)


def test_calculate_cer_counts_returns_edits_and_ref_chars() -> None:
    assert calculate_cer_counts("abc", "abd") == (1, 3)
    assert calculate_cer_counts("abc", "abc") == (0, 3)
    assert calculate_cer_counts("abc", "abcdef") == (3, 3)
    assert calculate_cer_counts("", "") == (0, 0)


def test_bootstrap_ratio_ci_micro_rate_is_bounded_and_deterministic() -> None:
    edits = [0, 10, 1]
    ref_chars = [3, 3, 3]
    result = bootstrap_ratio_ci(edits, ref_chars, iterations=200, seed=7)
    # sum(edits)=11, sum(ref_chars)=9 -> 122.22% micro, not the 400% macro mean
    assert result["mean"] == round(11 / 9 * 100.0, 2)
    assert result["ci_low"] <= result["mean"] <= result["ci_high"]
    assert result == bootstrap_ratio_ci(edits, ref_chars, iterations=200, seed=7)


def test_strip_diacritics_and_diacritic_only_difference() -> None:
    assert strip_diacritics("CHỖ") == "CHO"
    assert strip_diacritics("ĐƯỜNG") == "DUONG"
    assert diacritic_only_difference("CHỖ", "CHO") is True
    assert diacritic_only_difference("CHỖ", "CHỌ") is True
    assert diacritic_only_difference("CHỖ", "CHÓ") is True
    assert diacritic_only_difference("CHỖ", "CHAY") is False
    assert diacritic_only_difference("CHỖ", "CHỖ") is False


def test_is_description_like_output_flags_descriptions_not_transcriptions() -> None:
    from scripts.benchmark_extended import _is_description_like_output

    assert _is_description_like_output(
        "A close-up image of a dark, textured surface with faint lines.",
        "01",
    ) is True
    assert _is_description_like_output(
        "Hình ảnh này hiển thị chữ PHỞ trên nền màu xanh đậm.",
        "PHỐ",
    ) is True
    assert _is_description_like_output("010-5251-6730", "010-5251-6730") is False
    assert _is_description_like_output("Welcome to the city library.", "Welcome to the city library.") is False
    assert _is_description_like_output("", "abc") is False


def test_ref_length_bucket_boundaries() -> None:
    from scripts.benchmark_extended import _ref_length_bucket

    assert _ref_length_bucket("ab") == "1-3 chars"
    assert _ref_length_bucket("abc") == "1-3 chars"
    assert _ref_length_bucket("abcd") == "4-6 chars"
    assert _ref_length_bucket("abcdef") == "4-6 chars"
    assert _ref_length_bucket("abcdefg") == "7+ chars"


def test_ocr_slice_reports_new_metrics() -> None:
    from scripts.benchmark_extended import _ocr_slice

    records = [
        {
            "status": 200,
            "elapsed_ms": 100.0,
            "empty_text": False,
            "degenerate": False,
            "description_like": False,
            "cer": 0.0,
            "edits": 0,
            "ref_chars": 3,
            "em": 1.0,
            "em_without_diacritics": 1.0,
            "wer": 0.0,
            "diacritic_only_error": False,
            "coverage": 1.0,
            "overlong": False,
        },
        {
            "status": 200,
            "elapsed_ms": 200.0,
            "empty_text": False,
            "degenerate": False,
            "description_like": True,
            "cer": 1000.0,
            "edits": 30,
            "ref_chars": 3,
            "em": 0.0,
            "em_without_diacritics": 0.0,
            "wer": None,
            "diacritic_only_error": False,
            "coverage": 10.0,
            "overlong": True,
        },
        {
            "status": 200,
            "elapsed_ms": 300.0,
            "empty_text": False,
            "degenerate": False,
            "description_like": False,
            "cer": 33.33,
            "edits": 1,
            "ref_chars": 3,
            "em": 0.0,
            "em_without_diacritics": 1.0,
            "wer": 50.0,
            "diacritic_only_error": True,
            "coverage": 1.0,
            "overlong": False,
        },
    ]
    bucket = _ocr_slice(records)
    assert bucket["description_like_cases"] == 1
    assert bucket["usable_cases"] == 2
    assert bucket["overlong_cases"] == 1
    assert bucket["diacritic_only_error_cases"] == 1
    assert bucket["cer_micro_percent"]["mean"] == round(31 / 9 * 100.0, 2)
    assert bucket["cer_micro_usable_percent"]["mean"] == round(1 / 6 * 100.0, 2)
    assert bucket["em_usable_percent"]["mean"] == 50.0
    assert bucket["cer_median_percent"] == 33.33
    assert bucket["coverage_median"] == 1.0
    assert bucket["em_without_diacritics_percent"]["mean"] == round(200 / 3, 2)


def test_is_degenerate_output_detects_control_tokens_only() -> None:
    from scripts.benchmark_extended import _is_degenerate_output

    assert _is_degenerate_output("<start_of_image>") is True
    assert _is_degenerate_output("  <start_of_image><end_of_turn> ") is True
    assert _is_degenerate_output("") is False
    assert _is_degenerate_output("   ") is False
    assert _is_degenerate_output("<start_of_image>Hello world") is False
    assert _is_degenerate_output("Welcome to the library.") is False


def test_context_preset_evaluation_pass() -> None:
    res = evaluate_context_preset_sample(
        preset="Formal",
        hypothesis="Kính gửi quý khách hợp đồng và báo giá.",
        required_keywords=["quý khách", "kính gửi"],
        forbidden_keywords=["mày", "tao"],
    )
    assert res["passed"] is True
    assert res["score"] == 1.0
    assert "quý khách" in res["found_required"]
    assert len(res["found_forbidden"]) == 0


def test_context_preset_evaluation_fail_on_forbidden() -> None:
    res = evaluate_context_preset_sample(
        preset="Formal",
        hypothesis="Ê mày ơi, hợp đồng gửi quý khách này.",
        required_keywords=["quý khách"],
        forbidden_keywords=["mày", "tao"],
    )
    assert res["passed"] is False
    assert res["score"] < 1.0
    assert "mày" in res["found_forbidden"]


def test_context_preset_empty_hypothesis_fails() -> None:
    res = evaluate_context_preset_sample(
        preset="Formal",
        hypothesis="   ",
        required_keywords=["quý khách"],
        forbidden_keywords=[],
    )
    assert res["passed"] is False
    assert res["score"] == 0.0


def test_context_preset_keyword_uses_word_boundary() -> None:
    res = evaluate_context_preset_sample(
        preset="Formal",
        hypothesis="màymày",
        required_keywords=[],
        forbidden_keywords=["mày"],
    )
    assert res["found_forbidden"] == []


def test_context_preset_reports_coverage() -> None:
    res = evaluate_context_preset_sample(
        preset="Medical",
        hypothesis="bệnh nhân",
        required_keywords=["bệnh nhân", "triệu chứng"],
        forbidden_keywords=[],
    )
    assert res["passed"] is True
    assert res["required_coverage"] == 0.5
    assert res["score"] == 0.5


def test_dataset_loader_context() -> None:
    data = load_context_dataset()
    assert isinstance(data, list)
    assert len(data) > 0
    first = data[0]
    assert "preset" in first
    assert "source" in first
    assert "reference" in first


def test_flores_samples_loading() -> None:
    pairs = get_flores_samples(limit=5, allow_download=False)
    assert len(pairs) == 5
    for item in pairs:
        assert "source" in item
        assert "reference" in item
        assert len(item["source"]) > 0
        assert len(item["reference"]) > 0


def test_flores_dataset_reports_builtin_source(tmp_path) -> None:
    pairs, meta = get_flores_dataset(limit=3, cache_dir=tmp_path, allow_download=False)
    assert len(pairs) == 3
    assert meta["source"] == "builtin"
    assert meta["returned_pairs"] == 3
    assert "10-pair fallback" in meta["dataset"]


def test_asr_samples_are_marked_unverified(tmp_path) -> None:
    for name in ("sample_16k.wav", "sample.wav"):
        (tmp_path / name).write_bytes(b"0" * 2048)
    samples = get_asr_samples(limit=10, workspace_root=tmp_path)
    assert len(samples) == 2
    for sample in samples:
        assert sample["reference_verified"] is False
        assert sample["reference"]


def test_flores_dataset_reports_cache_source(tmp_path) -> None:
    cached = [
        {"source": "hello", "reference": "xin chào"},
        {"source": "world", "reference": "thế giới"},
    ]
    (tmp_path / "flores200_en_vi.json").write_text(
        json.dumps(cached, ensure_ascii=False),
        encoding="utf-8",
    )
    pairs, meta = get_flores_dataset(limit=2, cache_dir=tmp_path, allow_download=False)
    assert pairs == cached
    assert meta["source"] == "cache"
    assert meta["available_pairs"] == 2


def test_asr_prefers_local_phoasr_snapshot(tmp_path, monkeypatch) -> None:
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "model.safetensors").write_bytes(b"weights")
    monkeypatch.setattr(settings, "PHOASR_LOCAL_DIR", str(tmp_path))
    assert ASRAdapter._resolve_model_source() == str(tmp_path.resolve())


def test_asr_falls_back_to_hub_id_without_local_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "PHOASR_LOCAL_DIR", str(tmp_path / "missing"))
    assert ASRAdapter._resolve_model_source() == settings.PHOASR_MODEL_ID


def test_asr_ignores_incomplete_local_snapshot(tmp_path, monkeypatch) -> None:
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(settings, "PHOASR_LOCAL_DIR", str(tmp_path))
    assert ASRAdapter._resolve_model_source() == settings.PHOASR_MODEL_ID


def test_context_preset_targets_cover_minimum() -> None:
    assert sum(CONTEXT_PRESET_TARGETS.values()) == MIN_EVAL_SAMPLES


def test_context_dataset_reports_offline_shortfall(tmp_path) -> None:
    samples, meta = get_context_dataset(limit=MIN_EVAL_SAMPLES, cache_dir=tmp_path, allow_download=False)
    assert len(samples) == len(load_context_dataset())
    assert meta["meets_requirement"] is False
    assert meta["returned_samples"] == len(samples)


def test_parse_fleurs_tsv() -> None:
    text = (
        "id-1\t10057024225045006889.wav\tXin chào Việt Nam\tXin chào Việt Nam\t\t16000\tFEMALE\n"
        "id-2\t12028399150700370972.wav\tHôm nay trời đẹp\tHôm nay trời đẹp\t\t32000\tMALE\n"
    )
    rows = _parse_fleurs_tsv(text)
    assert len(rows) == 2
    assert rows[0]["text"] == "Xin chào Việt Nam"
    assert rows[0]["duration_s"] == 1.0
    assert rows[1]["duration_s"] == 2.0


def test_tts_samples_use_fleurs_rows(monkeypatch, tmp_path) -> None:
    rows = [
        {
            "id": "1",
            "filename": "a.wav",
            "text": "Xin chào các bạn hôm nay",
            "duration_s": 2.0,
        },
        {
            "id": "2",
            "filename": "b.wav",
            "text": "Một hai",
            "duration_s": 1.0,
        },
        {
            "id": "3",
            "filename": "c.wav",
            "text": "Xin chào các bạn hôm nay",
            "duration_s": 2.0,
        },
    ]

    def fake_rows(limit=None, cache_dir=None, allow_download=True):
        return rows, {"source": "test", "available_rows": 2}

    monkeypatch.setattr(dataset_loader, "get_fleurs_test_rows", fake_rows)
    samples, meta = get_tts_samples(limit=10, cache_dir=tmp_path)
    assert len(samples) == 1
    assert samples[0]["text"] == "Xin chào các bạn hôm nay"
    assert meta["meets_requirement"] is False


def test_fleurs_asr_falls_back_without_download(monkeypatch, tmp_path) -> None:
    fallback = [
        {
            "id": "local",
            "audio_path": "/tmp/local.wav",
            "reference": "Xin chào",
            "reference_verified": False,
        }
    ]
    monkeypatch.setattr(dataset_loader, "get_asr_samples", lambda limit=10: fallback)
    samples, meta = get_fleurs_asr_dataset(limit=100, cache_dir=tmp_path, allow_download=False)
    assert samples == fallback
    assert meta["source"] == "local_fallback"
    assert meta["meets_requirement"] is False


def test_tts_round_trip_scoring() -> None:
    from scripts.evaluate import BenchmarkRunner

    class FakeTTS:
        async def synthesize(self, text: str, language: str = "vi"):
            return SimpleNamespace(
                audio=np.ones(16000, dtype=np.float32),
                sample_rate=16000,
                engine="fake",
                voice_note="",
            )

    class FakeASR:
        def transcribe_array(self, audio: np.ndarray, duration: float | None = None):
            return {"text": "Xin chào"}

    runner = BenchmarkRunner()
    result = asyncio.run(
        runner._evaluate_tts_async(
            FakeTTS(),
            [{"id": "tts-1", "text": "Xin chào", "language": "vi"}],
            FakeASR(),
        )
    )
    assert result["status"] == "success"
    assert result["success_count"] == 1
    assert result["round_trip_scored_count"] == 1
    assert result["avg_wer_percent"] == 0.0
    assert result["avg_cer_percent"] == 0.0


def test_report_records_translation_backend_device(tmp_path) -> None:
    from scripts.evaluate import BenchmarkRunner

    runner = BenchmarkRunner()
    runner.results["hardware"]["translation"] = {
        "device_requested": "cuda",
        "device_actual": "cpu",
        "gpu_offload": False,
        "gpu_offload_supported": False,
        "n_gpu_layers": 0,
        "fallback_reason": "llama_cpp_cpu_only",
    }
    md_path = tmp_path / "report.md"
    json_path = tmp_path / "results.json"

    runner.export_reports(md_path, json_path)

    report = md_path.read_text(encoding="utf-8")
    assert "TranslateGemma backend" in report
    assert "llama_cpp_cpu_only" in report
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["hardware"]["translation"]["device_actual"] == "cpu"
