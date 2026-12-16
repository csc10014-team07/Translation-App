"""
Dataset Loader & Downloader for Translation App Benchmarking.

Handles fetching, caching, and serving:
1. FLORES-200 En-Vi translation pairs (academic MT gold standard)
2. FLEURS Vietnamese speech samples (ASR/TTS gold standard)
3. Context presets: curated cases plus online En-Vi corpora
4. OCR datasets: VinText (Vietnamese scene text), ICDAR 2019 MLT
   (multilingual scene text) and MDPBench (document pages, stress-only)
5. Bilingual image OCR + translation datasets (en-vi and vi-en manifests)
"""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import logging
import random
import re
import tarfile
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)

DEFAULT_BENCHMARK_DIR = Path(__file__).resolve().parent
DEFAULT_CACHE_DIR = DEFAULT_BENCHMARK_DIR / "cache"
CONTEXT_DATA_PATH = DEFAULT_BENCHMARK_DIR / "data" / "context_test_set.json"

MIN_EVAL_SAMPLES = 100
USER_AGENT = "TranslationAppBenchmark/1.0 (+https://github.com/anomalyco/opencode)"

FLORES_TAR_URL = "https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz"
FLORES_LICENSE = "CC-BY-SA-4.0"
FLEURS_TSV_URL = "https://huggingface.co/datasets/google/fleurs/resolve/main/data/vi_vn/test.tsv"
FLEURS_AUDIO_TAR_URL = (
    "https://huggingface.co/datasets/google/fleurs/resolve/main/data/vi_vn/audio/test.tar.gz"
)
FLEURS_LICENSE = "CC-BY-4.0"
FLEURS_SAMPLE_RATE = 16000
TATOEBA_ZIP_URL = "https://object.pouta.csc.fi/OPUS-Tatoeba/v2021-07-22/moses/en-vi.txt.zip"
TATOEBA_LICENSE = "CC-BY-2.0"
QED_ZIP_URL = "https://object.pouta.csc.fi/OPUS-QED/v2.0a/moses/en-vi.txt.zip"
QED_LICENSE = "research-only"

CONTEXT_PRESET_TARGETS = {
    "Formal": 20,
    "Friendly": 20,
    "IT": 20,
    "Medical": 15,
    "Travel": 15,
    "General": 10,
}

CONTEXT_PRESET_RULES = {
    "Formal": {
        "required": [
            "quý khách",
            "quý vị",
            "vui lòng",
            "trân trọng",
            "anh/chị",
        ],
        "forbidden": ["mày", "tao", "cậu", "nhé", "nha", "oke"],
        "sources": ["Tatoeba", "FLORES-200"],
    },
    "Friendly": {
        "required": ["bạn", "mình", "cậu", "nhé", "nha", "cảm ơn", "vui"],
        "forbidden": ["quý khách", "quý vị", "kính"],
        "sources": ["Tatoeba"],
    },
    "IT": {
        "required": [
            "máy tính",
            "phần mềm",
            "dữ liệu",
            "lập trình",
            "mã",
            "hệ thống",
            "internet",
            "công nghệ",
            "điện thoại",
            "ứng dụng",
        ],
        "forbidden": [],
        "sources": ["QED", "FLORES-200"],
    },
    "Medical": {
        "required": [
            "bệnh",
            "sức khỏe",
            "bác sĩ",
            "thuốc",
            "điều trị",
            "y tế",
            "bệnh nhân",
            "ung thư",
            "nhiễm",
            "virus",
        ],
        "forbidden": [],
        "sources": ["FLORES-200", "QED"],
    },
    "Travel": {
        "required": [
            "du lịch",
            "khách sạn",
            "sân bay",
            "chuyến bay",
            "vé",
            "đặt phòng",
            "hành lý",
            "nhà ga",
            "bến tàu",
            "tham quan",
        ],
        "forbidden": [],
        "sources": ["Tatoeba", "FLORES-200"],
    },
    "General": {
        "required": [],
        "forbidden": [],
        "sources": ["FLORES-200", "Tatoeba"],
    },
}

VIETNAMESE_STOPWORDS = {
    "anh",
    "bao",
    "bạn",
    "bằng",
    "bị",
    "các",
    "cái",
    "cần",
    "cho",
    "chúng",
    "có",
    "cô",
    "cũng",
    "của",
    "đã",
    "đang",
    "để",
    "đến",
    "đi",
    "đó",
    "được",
    "em",
    "gì",
    "hai",
    "hay",
    "họ",
    "khi",
    "không",
    "là",
    "lại",
    "lên",
    "mà",
    "một",
    "này",
    "nên",
    "nếu",
    "người",
    "như",
    "những",
    "ở",
    "ông",
    "ra",
    "rồi",
    "sẽ",
    "sự",
    "tại",
    "thì",
    "trong",
    "từ",
    "và",
    "về",
    "vì",
    "với",
}

# First 10 pairs of FLORES-200 devtest (eng_Latn-vie_Latn), copied verbatim
# from the official tarball at FLORES_TAR_URL. License: CC-BY-SA-4.0.
# This is only an offline fallback: 10 pairs do not satisfy MIN_EVAL_SAMPLES,
# so it must never be presented as a full FLORES-200 benchmark result.
BUILTIN_FLORES_PAIRS = [
    {
        "source": "\"We now have 4-month-old mice that are non-diabetic that used to be diabetic,\" he added.",
        "reference": "“Chúng tôi hiện có đàn chuột 4 tháng tuổi đã hết bị tiểu đường,” ông nói thêm.",
    },
    {
        "source": "Dr. Ehud Ur, professor of medicine at Dalhousie University in Halifax, Nova Scotia and chair of the clinical and scientific division of the Canadian Diabetes Association cautioned that the research is still in its early days.",
        "reference": "Tiến sĩ Ehud Ur, giáo sư y khoa của Trường Đại học Dalhousie ở Halifax, Nova Scotia và là chủ tịch ban lâm sàng và khoa học của Hiệp hội Bệnh Tiểu đường Canada cảnh báo rằng nghiên cứu này chỉ mới là sự khởi đầu.",
    },
    {
        "source": "Like some other experts, he is skeptical about whether diabetes can be cured, noting that these findings have no relevance to people who already have Type 1 diabetes.",
        "reference": "Giống như một số chuyên gia khác, ông ấy hoài nghi về khả năng chữa bệnh tiểu đường, với lưu ý rằng các phát hiện này không liên quan tới người đã bị tiểu đường tuýp 1.",
    },
    {
        "source": "On Monday, Sara Danius, permanent secretary of the Nobel Committee for Literature at the Swedish Academy, publicly announced during a radio program on Sveriges Radio in Sweden the committee, unable to reach Bob Dylan directly about winning the 2016 Nobel Prize in Literature, had abandoned its efforts to reach him.",
        "reference": "Vào ngày thứ Hai, Sara Danius, thư ký thường trực của Ủy Ban Nobel Văn Học thuộc Viện Hàn Lâm Thụy Điển, trong một chương trình phát thanh của Đài Phát Thanh Sveriges ở Thụy Điển, đã công bố rằng, vì không thể liên lạc trực tiếp với Bob Dylan về việc trao Giải Nobel Văn Học năm 2016, ủy ban đã ngừng nỗ lực liên lạc với ông.",
    },
    {
        "source": "Danius said, \"Right now we are doing nothing. I have called and sent emails to his closest collaborator and received very friendly replies. For now, that is certainly enough.\"",
        "reference": "Danius đã nói, “Ngay lúc này chúng ta chẳng làm gì cả. Tôi đã gọi và gửi email cho đối tác thân cận nhất của anh ta và nhận được phản hồi rất thân thiện. Hiện tại, như vậy là đủ.”",
    },
    {
        "source": "Previously, Ring's CEO, Jamie Siminoff, remarked the company started when his doorbell wasn't audible from his shop in his garage.",
        "reference": "Trước đây, giám đốc điều hành của Ring, Jamie Siminoff, đã phát biểu rằng công ty ra đời khi ông không nghe tiếng chuông cửa khi đang khi ở trong gara.",
    },
    {
        "source": "He built a WiFi door bell, he said.",
        "reference": "Ông đã lắp môt chuông cửa WiFi, ông cho biết.",
    },
    {
        "source": "Siminoff said sales boosted after his 2013 appearance in a Shark Tank episode where the show panel declined funding the startup.",
        "reference": "Siminoff cho biết doanh số tăng sau sự xuất hiện của mình vào năm 2013 trong một tập Shark Tank khi hội đồng giám khảo chương trình đã từ chối tài trợ cho công ty khởi nghiệp.",
    },
    {
        "source": "In late 2017, Siminoff appeared on shopping television channel QVC.",
        "reference": "Vào cuối năm 2017, Siminoff xuất hiện trên kênh truyền hình mua sắm QVC.",
    },
    {
        "source": "Ring also settled a lawsuit with competing security company, the ADT Corporation.",
        "reference": "Ring cũng đã dàn xếp một vụ kiện với một công ty an ninh đối thủ là ADT Corporation.",
    },
]


def load_context_dataset() -> list[dict[str, Any]]:
    """Load curated context presets evaluation dataset."""
    if not CONTEXT_DATA_PATH.exists():
        logger.warning("Context test dataset not found at %s", CONTEXT_DATA_PATH)
        return []
    with open(CONTEXT_DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def _read_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _download_bytes(url: str, timeout: int = 120) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _contains_keyword(text: str, keyword: str) -> bool:
    needle = unicodedata.normalize("NFC", keyword)
    pattern = r"(?<!\w)" + re.escape(needle) + r"(?!\w)"
    return re.search(pattern, unicodedata.normalize("NFC", text), flags=re.IGNORECASE) is not None


def _extract_tar_member(tf: tarfile.TarFile, suffix: str) -> str:
    for member in tf.getmembers():
        if member.isfile() and member.name.endswith(suffix):
            extracted = tf.extractfile(member)
            if extracted is not None:
                return extracted.read().decode("utf-8")
    raise KeyError(f"Missing tar member ending with {suffix!r}")


def _extract_zip_pairs(data: bytes, prefix: str) -> list[tuple[str, str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        en_name = next((n for n in names if n.endswith(f"{prefix}.en-vi.en")), None)
        vi_name = next((n for n in names if n.endswith(f"{prefix}.en-vi.vi")), None)
        if en_name is None or vi_name is None:
            raise KeyError(f"Expected {prefix}.en-vi.en/.vi in {names[:5]}")
        en_lines = archive.read(en_name).decode("utf-8").splitlines()
        vi_lines = archive.read(vi_name).decode("utf-8").splitlines()
    return [
        (en.strip(), vi.strip())
        for en, vi in zip(en_lines, vi_lines, strict=False)
        if en.strip() and vi.strip()
    ]


def get_flores_dataset(
    limit: int = MIN_EVAL_SAMPLES,
    cache_dir: Path | None = None,
    allow_download: bool = True,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """
    Load FLORES-200 English -> Vietnamese translation pairs with provenance.

    Returns ``(pairs, metadata)`` where metadata records whether the pairs came
    from the local cache, a fresh download, or the small built-in fallback set.
    """
    cache_dir = cache_dir or DEFAULT_CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "flores200_en_vi.json"
    metadata: dict[str, Any] = {
        "source": "builtin",
        "cache_file": str(cache_file),
        "requested_limit": limit,
        "minimum_required": MIN_EVAL_SAMPLES,
        "dataset": "FLORES-200 devtest eng_Latn-vie_Latn",
        "license": FLORES_LICENSE,
        "url": FLORES_TAR_URL,
    }

    # 1. Check local cache
    if cache_file.exists():
        try:
            cached_data = _read_json(cache_file)
            if cached_data and isinstance(cached_data, list):
                pairs = cached_data[:limit]
                metadata.update(
                    {
                        "source": "cache",
                        "returned_pairs": len(pairs),
                        "available_pairs": len(cached_data),
                        "meets_requirement": len(pairs) >= MIN_EVAL_SAMPLES,
                    }
                )
                return pairs, metadata
        except Exception as e:
            logger.debug("Failed reading cache %s: %s", cache_file, e)

    # 2. Try downloading the official FLORES-200 tarball.
    if allow_download:
        try:
            payload = _download_bytes(FLORES_TAR_URL)
            with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as tf:
                en_text = _extract_tar_member(tf, "eng_Latn.devtest")
                vi_text = _extract_tar_member(tf, "vie_Latn.devtest")
            en_lines = en_text.strip().splitlines()
            vi_lines = vi_text.strip().splitlines()
            pairs = [
                {"source": en.strip(), "reference": vi.strip()}
                for en, vi in zip(en_lines, vi_lines, strict=False)
                if en.strip() and vi.strip()
            ]
            if pairs:
                _write_json(cache_file, pairs)
                logger.info("Cached %d FLORES-200 pairs to %s", len(pairs), cache_file)
                result = pairs[:limit]
                metadata.update(
                    {
                        "source": "download",
                        "returned_pairs": len(result),
                        "available_pairs": len(pairs),
                        "meets_requirement": len(result) >= MIN_EVAL_SAMPLES,
                    }
                )
                return result, metadata
        except Exception as exc:
            logger.debug("Online FLORES download skipped/failed (%s), using built-in gold set", exc)

    # 3. Fallback to the verified first 10 FLORES-200 devtest pairs
    pairs = BUILTIN_FLORES_PAIRS[:limit]
    metadata.update(
        {
            "source": "builtin",
            "dataset": "FLORES-200 devtest eng_Latn-vie_Latn (10-pair fallback)",
            "returned_pairs": len(pairs),
            "available_pairs": len(BUILTIN_FLORES_PAIRS),
            "meets_requirement": len(pairs) >= MIN_EVAL_SAMPLES,
        }
    )
    return pairs, metadata


def get_flores_samples(
    limit: int = MIN_EVAL_SAMPLES,
    cache_dir: Path | None = None,
    allow_download: bool = True,
) -> list[dict[str, str]]:
    """Backward-compatible wrapper around :func:`get_flores_dataset`."""
    return get_flores_dataset(
        limit=limit,
        cache_dir=cache_dir,
        allow_download=allow_download,
    )[0]


def _parse_fleurs_tsv(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    for raw_row in reader:
        if len(raw_row) < 7:
            continue
        row_id, filename, transcription, raw_transcription, _phonemes, num_samples, gender = raw_row[:7]
        filename = filename.strip()
        transcription = transcription.strip()
        if not filename or not transcription:
            continue
        try:
            duration_s = int(num_samples) / FLEURS_SAMPLE_RATE
        except ValueError:
            duration_s = 0.0
        rows.append(
            {
                "id": row_id.strip() or Path(filename).stem,
                "filename": filename,
                "text": transcription,
                "raw_text": raw_transcription.strip(),
                "duration_s": duration_s,
                "gender": gender.strip(),
            }
        )
    return rows


def get_fleurs_test_rows(
    limit: int | None = None,
    cache_dir: Path | None = None,
    allow_download: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load FLEURS vi_vn test metadata from cache or Hugging Face."""
    cache_dir = cache_dir or DEFAULT_CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "fleurs_vi_vn_test.json"
    metadata: dict[str, Any] = {
        "source": "missing",
        "cache_file": str(cache_file),
        "requested_limit": limit,
        "minimum_required": MIN_EVAL_SAMPLES,
        "dataset": "google/fleurs vi_vn test",
        "license": FLEURS_LICENSE,
        "url": FLEURS_TSV_URL,
    }

    rows: list[dict[str, Any]] = []
    if cache_file.exists():
        try:
            cached = _read_json(cache_file)
            if cached and isinstance(cached, list):
                rows = cached
                metadata["source"] = "cache"
        except Exception as e:
            logger.debug("Failed reading cache %s: %s", cache_file, e)

    if not rows and allow_download:
        try:
            text = _download_bytes(FLEURS_TSV_URL).decode("utf-8")
            rows = _parse_fleurs_tsv(text)
            if rows:
                _write_json(cache_file, rows)
                metadata["source"] = "download"
                logger.info("Cached %d FLEURS test rows to %s", len(rows), cache_file)
        except Exception as exc:
            logger.warning("FLEURS metadata download failed: %s", exc)
            metadata["error"] = str(exc)

    selected = rows[:limit] if limit is not None else rows
    metadata.update(
        {
            "returned_rows": len(selected),
            "available_rows": len(rows),
            "meets_requirement": len(selected) >= MIN_EVAL_SAMPLES,
        }
    )
    return selected, metadata


def get_fleurs_asr_dataset(
    limit: int = MIN_EVAL_SAMPLES,
    cache_dir: Path | None = None,
    allow_download: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Build a FLEURS ASR test set with verified references.

    The 544MB audio tarball is streamed and reading stops after ``limit`` files,
    so a 100-sample run only downloads the first matching audio members.
    """
    cache_dir = cache_dir or DEFAULT_CACHE_DIR
    dataset_dir = cache_dir / "fleurs_vi_vn_asr"
    audio_dir = dataset_dir / "audio"
    metadata_file = dataset_dir / "metadata.json"
    audio_dir.mkdir(parents=True, exist_ok=True)
    metadata: dict[str, Any] = {
        "source": "missing",
        "cache_dir": str(dataset_dir),
        "requested_limit": limit,
        "minimum_required": MIN_EVAL_SAMPLES,
        "dataset": "google/fleurs vi_vn test",
        "license": FLEURS_LICENSE,
        "url": FLEURS_AUDIO_TAR_URL,
        "reference_verified": True,
    }

    samples: list[dict[str, Any]] = []
    if metadata_file.exists():
        try:
            cached = _read_json(metadata_file)
            if cached and isinstance(cached, list):
                samples = cached
                metadata["source"] = "cache"
        except Exception as e:
            logger.debug("Failed reading cache %s: %s", metadata_file, e)

    if len(samples) < limit and allow_download:
        rows, rows_meta = get_fleurs_test_rows(limit=None, cache_dir=cache_dir, allow_download=True)
        metadata["metadata_source"] = rows_meta.get("source")
        by_filename = {
            row["filename"]: row for row in rows if row.get("filename") and row["duration_s"] <= 30.0
        }
        existing = {Path(sample["audio_path"]).name for sample in samples}
        needed = limit - len(samples)
        downloaded = 0

        if by_filename and needed > 0:
            try:
                request = urllib.request.Request(FLEURS_AUDIO_TAR_URL, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=120) as response:
                    with tarfile.open(fileobj=response, mode="r|gz") as tf:
                        for member in tf:
                            if not member.isfile():
                                continue
                            name = Path(member.name).name
                            if name in existing or name not in by_filename:
                                continue
                            extracted = tf.extractfile(member)
                            if extracted is None:
                                continue
                            payload = extracted.read()
                            if len(payload) < 100:
                                continue
                            audio_path = audio_dir / name
                            audio_path.write_bytes(payload)
                            row = by_filename[name]
                            samples.append(
                                {
                                    "id": Path(name).stem,
                                    "audio_path": str(audio_path.resolve()),
                                    "reference": row["text"],
                                    "reference_verified": True,
                                    "duration_s": round(row["duration_s"], 3),
                                    "source": "google/fleurs",
                                    "license": FLEURS_LICENSE,
                                }
                            )
                            existing.add(name)
                            downloaded += 1
                            if len(samples) >= limit:
                                break
                metadata["source"] = "cache+download" if downloaded else metadata["source"]
                logger.info("Cached %d FLEURS ASR samples to %s", len(samples), dataset_dir)
            except Exception as exc:
                logger.warning("FLEURS audio streaming failed: %s", exc)
                metadata["error"] = str(exc)
                if downloaded:
                    metadata["source"] = "partial-download"

        if samples:
            _write_json(metadata_file, samples)

    if not samples:
        fallback = get_asr_samples(limit=limit)
        metadata.update(
            {
                "source": "local_fallback",
                "returned_samples": len(fallback),
                "available_samples": len(fallback),
                "meets_requirement": False,
                "reference_verified": False,
            }
        )
        return fallback, metadata

    selected = samples[:limit]
    metadata.update(
        {
            "returned_samples": len(selected),
            "available_samples": len(samples),
            "meets_requirement": len(selected) >= MIN_EVAL_SAMPLES,
        }
    )
    return selected, metadata


def get_tts_samples(
    limit: int = MIN_EVAL_SAMPLES,
    cache_dir: Path | None = None,
    allow_download: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select Vietnamese sentences from FLEURS for TTS synthesis."""
    if limit <= 0:
        return [], {
            "source": "disabled",
            "dataset": "google/fleurs vi_vn test",
            "license": FLEURS_LICENSE,
            "url": FLEURS_TSV_URL,
            "requested_limit": limit,
            "returned_samples": 0,
            "available_rows": 0,
            "minimum_required": MIN_EVAL_SAMPLES,
            "meets_requirement": False,
        }
    rows, rows_meta = get_fleurs_test_rows(limit=None, cache_dir=cache_dir, allow_download=allow_download)
    samples: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    for row in rows:
        text = row.get("text", "").strip()
        word_count = len(text.split())
        if not text or word_count < 3 or word_count > 25:
            continue
        if row.get("duration_s", 0.0) > 30.0:
            continue
        normalized = re.sub(r"\s+", " ", text.lower()).strip()
        if normalized in seen_texts:
            continue
        seen_texts.add(normalized)
        samples.append(
            {
                "id": Path(row["filename"]).stem,
                "text": text,
                "language": "vi",
                "source": "google/fleurs",
                "license": FLEURS_LICENSE,
                "reference_duration_s": round(row.get("duration_s", 0.0), 3),
            }
        )
        if len(samples) >= limit:
            break

    metadata = {
        "source": rows_meta.get("source", "missing"),
        "dataset": "google/fleurs vi_vn test",
        "license": FLEURS_LICENSE,
        "url": FLEURS_TSV_URL,
        "requested_limit": limit,
        "returned_samples": len(samples),
        "available_rows": rows_meta.get("available_rows", 0),
        "minimum_required": MIN_EVAL_SAMPLES,
        "meets_requirement": len(samples) >= MIN_EVAL_SAMPLES,
    }
    if rows_meta.get("error"):
        metadata["error"] = rows_meta["error"]
    return samples, metadata


def _context_keywords(reference: str) -> list[str]:
    normalized = unicodedata.normalize("NFC", reference).lower()
    words = [
        word
        for word in re.findall(r"\w+", normalized)
        if len(word) >= 3 and not word.isdigit() and word not in VIETNAMESE_STOPWORDS
    ]
    unique = sorted(set(words), key=lambda word: (-len(word), word))
    return unique[:3]


def _build_context_sample(
    preset: str,
    source_text: str,
    reference: str,
    source_name: str,
    source_url: str,
    license_name: str,
    index: int,
) -> dict[str, Any] | None:
    rules = CONTEXT_PRESET_RULES[preset]
    if not (4 <= len(reference.split()) <= 60):
        return None
    if preset == "General":
        required = _context_keywords(reference)
        if len(required) < 2:
            return None
    else:
        required = [cue for cue in rules["required"] if _contains_keyword(reference, cue)][:4]
        if not required:
            return None
    return {
        "id": f"ctx_online_{preset.lower()}_{index:03d}",
        "preset": preset,
        "source_lang": "en",
        "target_lang": "vi",
        "source": source_text,
        "reference": reference,
        "required_keywords": required,
        "forbidden_keywords": rules["forbidden"],
        "source_dataset": source_name,
        "license": license_name,
        "source_url": source_url,
    }


def _load_online_context_pairs(cache_dir: Path) -> dict[str, list[tuple[str, str]]]:
    pairs: dict[str, list[tuple[str, str]]] = {}
    sources = [
        ("Tatoeba", TATOEBA_ZIP_URL, "Tatoeba"),
        ("QED", QED_ZIP_URL, "QED"),
    ]
    for source_name, url, prefix in sources:
        try:
            payload = _download_bytes(url)
            pairs[source_name] = _extract_zip_pairs(payload, prefix)
            logger.info("Loaded %d %s pairs", len(pairs[source_name]), source_name)
        except Exception as exc:
            logger.warning("Context source %s failed: %s", source_name, exc)
            pairs[source_name] = []

    try:
        flores_pairs, _ = get_flores_dataset(limit=2000, cache_dir=cache_dir, allow_download=True)
        pairs["FLORES-200"] = [(pair["source"], pair["reference"]) for pair in flores_pairs]
    except Exception as exc:
        logger.warning("Context source FLORES-200 failed: %s", exc)
        pairs["FLORES-200"] = []
    return pairs


def _select_online_context(
    pairs_by_source: dict[str, list[tuple[str, str]]],
    curated: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    curated_counts = {
        preset: sum(1 for item in curated if item.get("preset") == preset)
        for preset in CONTEXT_PRESET_TARGETS
    }
    needed = {
        preset: max(0, target - curated_counts.get(preset, 0))
        for preset, target in CONTEXT_PRESET_TARGETS.items()
    }

    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for preset, want in needed.items():
        if want <= 0:
            continue
        index = 0
        for source_name in CONTEXT_PRESET_RULES[preset]["sources"]:
            for source_text, reference in pairs_by_source.get(source_name, []):
                key = (source_text, reference)
                if key in seen:
                    continue
                sample = _build_context_sample(
                    preset=preset,
                    source_text=source_text,
                    reference=reference,
                    source_name=source_name,
                    source_url={
                        "Tatoeba": TATOEBA_ZIP_URL,
                        "QED": QED_ZIP_URL,
                        "FLORES-200": FLORES_TAR_URL,
                    }.get(source_name, ""),
                    license_name={
                        "Tatoeba": TATOEBA_LICENSE,
                        "QED": QED_LICENSE,
                        "FLORES-200": FLORES_LICENSE,
                    }.get(source_name, ""),
                    index=index,
                )
                if sample is None:
                    continue
                selected.append(sample)
                seen.add(key)
                index += 1
                if index >= want:
                    break
            if index >= want:
                break
    return selected


MDPBENCH_REPO_ID = "Delores-Lin/MDPBench"
MDPBENCH_JSON_URL = f"https://huggingface.co/datasets/{MDPBENCH_REPO_ID}/resolve/main/MDPBench_public.json"
MDPBENCH_IMAGE_URL_TEMPLATE = (
    f"https://huggingface.co/datasets/{MDPBENCH_REPO_ID}/resolve/main/MDPBench_img_public/{{name}}"
)
MDPBENCH_LICENSE = "Apache-2.0"
MDPBENCH_JSON_FILENAME = "MDPBench_public.json"
MDPBENCH_IMAGE_DIRNAME = "MDPBench_img_public"

# MDPBench language names / filename prefixes -> short codes used by the app.
MDPBENCH_LANGUAGE_MAP = {
    "simplified chinese": "zh",
    "traditional chinese": "zh_t",
    "english": "en",
    "japanese": "ja",
    "vietnamese": "vi",
    "korean": "ko",
    "french": "fr",
    "german": "de",
    "spanish": "es",
    "portuguese": "pt",
    "russian": "ru",
    "italian": "it",
    "arabic": "ar",
    "hindi": "hi",
    "indonesian": "id",
    "thai": "th",
    "dutch": "nl",
}
MDPBENCH_FILENAME_PREFIX_MAP = {
    "zh": "zh",
    "zh-cht": "zh_t",
    "en": "en",
    "ja": "ja",
    "jp": "ja",
}

# Categories whose ``text`` field is plain reading-order text for OCR scoring.
_MDPBENCH_TEXT_CATEGORIES = frozenset(
    {
        "text_block",
        "title",
        "code_txt",
        "code_txt_caption",
        "reference",
        "equation_isolated",
        "equation_caption",
        "figure_caption",
        "figure_footnote",
        "table_caption",
        "table_footnote",
        "code_algorithm",
        "code_algorithm_caption",
        "header",
        "footer",
        "page_footnote",
        "page_number",
    }
)


def _mdpbench_language_and_split(page_info: dict[str, Any]) -> tuple[str, str]:
    """Return ``(app_language_code, split)`` where split is ``digital`` or ``photo``."""
    image_path = str(page_info.get("image_path") or "")
    language_name = (
        str(page_info.get("page_attribute", {}).get("language") or "").strip().lower()
    )
    language = MDPBENCH_LANGUAGE_MAP.get(language_name, "")

    stem = image_path.rsplit(".", 1)[0]
    parts = [part for part in stem.split("_") if part]
    if not language:
        prefix = parts[0].lower() if parts else ""
        language = MDPBENCH_FILENAME_PREFIX_MAP.get(prefix, prefix or "unknown")

    split = "digital" if len(parts) == 3 else "photo"
    return language, split


def _mdpbench_reference_text(answer: dict[str, Any]) -> str:
    """Join text detections in reading order into a single flat OCR reference."""
    dets = answer.get("layout_dets") or []
    text_dets = [
        det
        for det in dets
        if det.get("text")
        and str(det.get("category_type") or "") in _MDPBENCH_TEXT_CATEGORIES
    ]
    text_dets.sort(key=lambda det: (det.get("order") if det.get("order") is not None else 1 << 30))
    return "\n".join(str(det["text"]).strip() for det in text_dets if str(det["text"]).strip())


def _mdpbench_download_image(image_dir: Path, image_name: str) -> Path:
    target = image_dir / image_name
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    url = MDPBENCH_IMAGE_URL_TEMPLATE.format(name=urllib.parse.quote(image_name))
    target.write_bytes(_download_bytes(url, timeout=180))
    return target


def get_mdpbench_samples(
    languages: Sequence[str] | None = None,
    split: str = "all",
    limit: int = 25,
    cache_dir: Path | None = None,
    allow_download: bool = True,
    download_images: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Load MDPBench OCR samples (document images + reading-order reference text).

    ``limit`` is the maximum number of images **per language**. ``split`` is one
    of ``all``, ``digital`` or ``photo``. When ``languages`` is ``None`` every
    MDPBench language is kept. ``allow_download=False`` restricts the loader to
    already-cached JSON and images.

    Returns ``(samples, metadata)`` where each sample has ``id``,
    ``image_path``, ``source_language``, ``ref_text``, ``split``,
    ``mdpbench_language`` and ``block_count``.
    """
    cache_dir = cache_dir or DEFAULT_CACHE_DIR / "mdpbench"
    cache_dir.mkdir(parents=True, exist_ok=True)
    json_path = cache_dir / MDPBENCH_JSON_FILENAME
    image_dir = cache_dir / MDPBENCH_IMAGE_DIRNAME
    wanted_languages = {lang.strip().lower() for lang in languages} if languages else None

    metadata: dict[str, Any] = {
        "source": "cache" if json_path.exists() else "download",
        "json_file": str(json_path),
        "image_dir": str(image_dir),
        "dataset": f"MDPBench public ({MDPBENCH_REPO_ID})",
        "license": MDPBENCH_LICENSE,
        "url": MDPBENCH_JSON_URL,
        "requested_limit_per_language": limit,
        "requested_languages": sorted(wanted_languages) if wanted_languages else "all",
        "requested_split": split,
    }

    if split not in {"all", "digital", "photo"}:
        raise ValueError(f"split must be one of all/digital/photo, got {split!r}")

    if not json_path.exists():
        if not allow_download:
            metadata.update({"returned_samples": 0, "available_samples": 0, "error": "JSON not cached"})
            return [], metadata
        try:
            json_path.write_bytes(_download_bytes(MDPBENCH_JSON_URL, timeout=300))
        except Exception as exc:  # noqa: BLE001 - network failures are reported, not raised
            logger.warning("Failed to download MDPBench JSON: %s", exc)
            metadata.update({"returned_samples": 0, "available_samples": 0, "error": str(exc)})
            return [], metadata

    try:
        records = _read_json(json_path)
    except Exception as exc:  # noqa: BLE001
        metadata.update({"returned_samples": 0, "available_samples": 0, "error": str(exc)})
        return [], metadata
    if not isinstance(records, list):
        metadata.update({"returned_samples": 0, "available_samples": 0, "error": "unexpected JSON shape"})
        return [], metadata

    per_language_counts: dict[str, int] = {}
    samples: list[dict[str, Any]] = []
    available = 0

    for record in records:
        page_info = record.get("page_info") or {}
        image_name = str(page_info.get("image_path") or "")
        if not image_name:
            continue
        language, record_split = _mdpbench_language_and_split(page_info)
        if split != "all" and record_split != split:
            continue
        if wanted_languages is not None and language not in wanted_languages:
            continue
        available += 1
        if per_language_counts.get(language, 0) >= limit:
            continue

        image_path = image_dir / image_name
        if not image_path.exists():
            if not (allow_download and download_images):
                continue
            try:
                image_path = _mdpbench_download_image(image_dir, image_name)
            except Exception as exc:  # noqa: BLE001 - skip images that fail to download
                logger.warning("Failed to download MDPBench image %s: %s", image_name, exc)
                continue

        ref_text = _mdpbench_reference_text(record)
        if not ref_text.strip():
            continue

        text_dets = [
            det
            for det in record.get("layout_dets") or []
            if det.get("text") and str(det.get("category_type") or "") in _MDPBENCH_TEXT_CATEGORIES
        ]
        samples.append(
            {
                "id": image_name.rsplit(".", 1)[0],
                "image_path": str(image_path),
                "source_language": language,
                "mdpbench_language": language,
                "ref_text": ref_text,
                "split": record_split,
                "block_count": len(text_dets),
            }
        )
        per_language_counts[language] = per_language_counts.get(language, 0) + 1

    metadata.update(
        {
            "returned_samples": len(samples),
            "available_samples": available,
            "per_language": per_language_counts,
            "meets_requirement": len(samples) >= MIN_EVAL_SAMPLES,
        }
    )
    return samples, metadata


# ── VinText (Vietnamese scene text, line-level) ────────────────────────────
VINTEXT_GDRIVE_ID = "1UUQhNvzgpZy7zXBFQp0Qox-BBjunZ0ml"
VINTEXT_URL = f"https://drive.google.com/uc?export=download&id={VINTEXT_GDRIVE_ID}"
VINTEXT_LICENSE = "AGPL-3.0 (research/educational use; cite Nguyen et al., CVPR 2021)"
VINTEXT_ZIP_FILENAME = "vintext_original.zip"
VINTEXT_LABEL_DIRNAME = "vietnamese"
VINTEXT_IMAGE_DIRS = {
    "train": "train_images",
    "val": "test_image",
    "test": "unseen_test_images",
}
VINTEXT_MIN_TEXT_CHARS = 2
VINTEXT_MIN_BOX_SIDE_PX = 8
VINTEXT_MAX_CROP_CHARS = 80


def _download_drive_file(file_id: str, timeout: int = 300) -> bytes:
    """Download a public Google Drive file, following the large-file confirm form."""
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    url = f"https://drive.google.com/uc?export=download&id={urllib.parse.quote(file_id)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener.open(request, timeout=timeout) as response:
        html = response.read()

    if html[:4] == b"PK\x03\x04":
        return html

    form_action = re.search(r'action="([^"]+)"', html.decode("utf-8", "ignore"))
    if form_action is None:
        raise ValueError("Google Drive returned neither a zip payload nor a confirm form")
    inputs = dict(re.findall(r'name="([^"]+)"\s+value="([^"]*)"', html.decode("utf-8", "ignore")))
    confirm_url = form_action.group(1) + "?" + urllib.parse.urlencode(inputs)
    request = urllib.request.Request(confirm_url, headers={"User-Agent": USER_AGENT})
    with opener.open(request, timeout=timeout) as response:
        return response.read()


def _vintext_label_id(filename: str) -> int | None:
    match = re.search(r"(\d+)", Path(filename).name)
    return int(match.group(1)) if match else None


def _parse_vintext_label(text: str) -> list[dict[str, Any]]:
    """Parse ``x1,y1,...,x4,y4,transcript`` lines into annotated crop records."""
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        parts = line.split(",")
        if len(parts) < 9:
            continue
        try:
            coords = [float(value) for value in parts[:8]]
        except ValueError:
            continue
        transcript = ",".join(parts[8:]).strip()
        records.append(
            {
                "quad": coords,
                "text": transcript,
                "bbox": (
                    min(coords[0::2]),
                    min(coords[1::2]),
                    max(coords[0::2]),
                    max(coords[1::2]),
                ),
            }
        )
    return records


def _is_vintext_crop_usable(record: dict[str, Any]) -> bool:
    text = str(record.get("text") or "")
    if "#" in text:
        return False
    if len(text.strip()) < VINTEXT_MIN_TEXT_CHARS:
        return False
    if len(text) > VINTEXT_MAX_CROP_CHARS:
        return False
    x0, y0, x1, y1 = record["bbox"]
    return (x1 - x0) >= VINTEXT_MIN_BOX_SIDE_PX and (y1 - y0) >= VINTEXT_MIN_BOX_SIDE_PX


def _crop_vintext_instance(
    image_bytes: bytes,
    record: dict[str, Any],
    output_path: Path,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(image_bytes)) as image:
        width, height = image.size
        x0 = max(0, min(width - 1, int(round(record["bbox"][0]))))
        y0 = max(0, min(height - 1, int(round(record["bbox"][1]))))
        x1 = max(x0 + 1, min(width, int(round(record["bbox"][2]))))
        y1 = max(y0 + 1, min(height, int(round(record["bbox"][3]))))
        image.convert("RGB").crop((x0, y0, x1, y1)).save(output_path)


def get_vintext_samples(
    split: str = "test",
    limit: int = 100,
    cache_dir: Path | None = None,
    allow_download: bool = True,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Load VinText Vietnamese scene-text crops with ground-truth transcripts.

    Each VinText text instance is cropped using its quadrilateral bounding box
    and saved as a standalone image, because ``POST /api/ocr`` reads a cropped
    region rather than detecting arbitrary text lines in a full scene.
    ``split`` is one of ``train`` (1,200 images), ``val`` (300 images) or
    ``test`` (the unseen 500-image split). ``limit`` caps the number of crops.

    Returns ``(samples, metadata)`` where each sample has ``id``,
    ``image_path``, ``source_language`` (``vi``), ``ref_text``, ``split`` and
    ``bbox``.
    """
    cache_dir = cache_dir or DEFAULT_CACHE_DIR / "vintext"
    cache_dir.mkdir(parents=True, exist_ok=True)
    zip_path = cache_dir / VINTEXT_ZIP_FILENAME
    crop_dir = cache_dir / "crops"
    metadata: dict[str, Any] = {
        "source": "cache" if zip_path.exists() else "download",
        "zip_file": str(zip_path),
        "crop_dir": str(crop_dir),
        "dataset": "VinText (VinAIResearch/dict-guided)",
        "license": VINTEXT_LICENSE,
        "url": VINTEXT_URL,
        "requested_split": split,
        "requested_limit": limit,
    }

    if split not in VINTEXT_IMAGE_DIRS:
        raise ValueError(f"split must be one of {sorted(VINTEXT_IMAGE_DIRS)}, got {split!r}")

    if not zip_path.exists():
        if not allow_download:
            metadata.update({"returned_samples": 0, "available_samples": 0, "error": "zip not cached"})
            return [], metadata
        try:
            zip_path.write_bytes(_download_drive_file(VINTEXT_GDRIVE_ID))
        except Exception as exc:  # noqa: BLE001 - network failures are reported, not raised
            logger.warning("Failed to download VinText: %s", exc)
            metadata.update({"returned_samples": 0, "available_samples": 0, "error": str(exc)})
            return [], metadata

    image_dir = VINTEXT_IMAGE_DIRS[split]
    image_prefix = f"{VINTEXT_LABEL_DIRNAME}/{image_dir}/"
    label_prefix = f"{VINTEXT_LABEL_DIRNAME}/labels/"
    instances: list[dict[str, Any]] = []
    available = 0

    try:
        with zipfile.ZipFile(zip_path) as archive:
            image_names = {
                _vintext_label_id(name): name
                for name in archive.namelist()
                if name.startswith(image_prefix) and name.lower().endswith((".jpg", ".jpeg", ".png"))
            }
            label_names = {
                _vintext_label_id(name): name
                for name in archive.namelist()
                if name.startswith(label_prefix) and name.endswith(".txt")
            }
            for image_id in sorted(image_names):
                label_name = label_names.get(image_id)
                if label_name is None:
                    continue
                records = _parse_vintext_label(archive.read(label_name).decode("utf-8", "ignore"))
                for index, record in enumerate(records):
                    if not _is_vintext_crop_usable(record):
                        continue
                    available += 1
                    instances.append(
                        {
                            "id": f"vintext_{split}_{image_id:04d}_{index:03d}",
                            "image_name": image_names[image_id],
                            "image_id": image_id,
                            "record": record,
                            "split": split,
                        }
                    )
    except Exception as exc:  # noqa: BLE001 - corrupted archives are reported
        metadata.update({"returned_samples": 0, "available_samples": 0, "error": str(exc)})
        return [], metadata

    rng = random.Random(seed)
    rng.shuffle(instances)
    selected = instances[:limit]
    samples: list[dict[str, Any]] = []

    try:
        with zipfile.ZipFile(zip_path) as archive:
            for instance in selected:
                crop_path = crop_dir / f"{instance['id']}.png"
                if not crop_path.exists():
                    _crop_vintext_instance(
                        archive.read(instance["image_name"]),
                        instance["record"],
                        crop_path,
                    )
                samples.append(
                    {
                        "id": instance["id"],
                        "image_path": str(crop_path),
                        "source_language": "vi",
                        "ref_text": instance["record"]["text"],
                        "split": instance["split"],
                        "bbox": list(instance["record"]["bbox"]),
                    }
                )
    except Exception as exc:  # noqa: BLE001
        metadata.update({"returned_samples": len(samples), "available_samples": available, "error": str(exc)})
        return samples, metadata

    metadata.update(
        {
            "returned_samples": len(samples),
            "available_samples": available,
            "per_split": {split: len(samples)},
            "meets_requirement": len(samples) >= MIN_EVAL_SAMPLES,
        }
    )
    return samples, metadata


# ── ICDAR 2019 MLT (Multilingual scene text, line-level) ────────────────────
ICDAR_MLT_REPO_ID = "Yesianrohn/MLT2019"
ICDAR_MLT_URL_TEMPLATE = (
    "https://huggingface.co/datasets/{repo}/resolve/main/{script}/data.mdb"
)
ICDAR_MLT_LICENSE = "Research-only (ICDAR 2019 RRC-MLT; redistribution restricted)"
ICDAR_MLT_SCRIPT_MAP = {
    "latin": ("en", "Latin"),
    "chinese": ("zh", "Chinese"),
    "japanese": ("ja", "Japanese"),
}
ICDAR_MLT_LANGUAGE_TO_SCRIPT = {
    language: script for script, (language, _) in ICDAR_MLT_SCRIPT_MAP.items()
}
ICDAR_MLT_MIN_TEXT_CHARS = 2
ICDAR_MLT_MAX_TEXT_CHARS = 80


def _ensure_icdar_mlt_script(
    script: str,
    cache_dir: Path,
    allow_download: bool,
) -> tuple[Path | None, str | None, bool]:
    """Return ``(lmdb_path, error, downloaded)`` for one script LMDB."""
    script_dir = cache_dir / script
    mdb_path = script_dir / "data.mdb"
    if mdb_path.exists():
        return mdb_path, None, False
    if not allow_download:
        return None, f"{script} LMDB not cached", False
    try:
        import lmdb  # noqa: F401, PLC0415 - optional dependency only needed for MLT
    except ImportError:
        return None, "lmdb Python package is not installed", False
    script_name = ICDAR_MLT_SCRIPT_MAP[script][1]
    url = ICDAR_MLT_URL_TEMPLATE.format(repo=ICDAR_MLT_REPO_ID, script=script_name)
    try:
        script_dir.mkdir(parents=True, exist_ok=True)
        mdb_path.write_bytes(_download_bytes(url, timeout=600))
    except Exception as exc:  # noqa: BLE001 - network failures are reported
        logger.warning("Failed to download ICDAR-MLT %s LMDB: %s", script, exc)
        return None, str(exc), False
    return mdb_path, None, True


def _iter_icdar_mlt_index(mdb_path: Path):
    """Yield ``(key_suffix, label_text)`` for every labelled image in one MLT LMDB."""
    import lmdb  # noqa: PLC0415 - optional dependency

    env = lmdb.open(str(mdb_path), subdir=False, readonly=True, lock=False, max_readers=1, readahead=False)
    try:
        with env.begin() as txn:
            for key in txn.cursor().iternext(keys=True, values=False):
                if not key.startswith(b"image-"):
                    continue
                suffix = key.split(b"-", 1)[1]
                label_bytes = txn.get(b"label-" + suffix)
                if label_bytes is None:
                    continue
                yield suffix.decode("ascii"), label_bytes.decode("utf-8", "ignore").strip()
    finally:
        env.close()


def _read_icdar_mlt_image(mdb_path: Path, suffix: str) -> bytes | None:
    """Read one image payload from an MLT LMDB by key suffix."""
    import lmdb  # noqa: PLC0415 - optional dependency

    env = lmdb.open(str(mdb_path), subdir=False, readonly=True, lock=False, max_readers=1, readahead=False)
    try:
        with env.begin() as txn:
            return txn.get(f"image-{suffix}".encode("ascii"))
    finally:
        env.close()


def get_icdar_mlt_samples(
    languages: Sequence[str] | None = None,
    limit: int = 100,
    cache_dir: Path | None = None,
    allow_download: bool = True,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Load ICDAR 2019 MLT line-level scene-text crops.

    ``languages`` accepts app language codes (``en``, ``zh``, ``ja``) and maps
    them to the dataset's Latin/Chinese/Japanese LMDB files. ``limit`` is the
    maximum number of crops **per language**. Images are decoded from the LMDB
    and written as PNG crops next to the cache so ``POST /api/ocr`` can read
    them like any uploaded photo.
    """
    cache_dir = cache_dir or DEFAULT_CACHE_DIR / "icdar_mlt"
    cache_dir.mkdir(parents=True, exist_ok=True)
    crop_dir = cache_dir / "crops"
    wanted_languages = {str(lang).strip().lower() for lang in languages} if languages else None
    if wanted_languages is None:
        wanted_scripts = set(ICDAR_MLT_SCRIPT_MAP)
    else:
        wanted_scripts = {
            ICDAR_MLT_LANGUAGE_TO_SCRIPT[lang]
            for lang in wanted_languages
            if lang in ICDAR_MLT_LANGUAGE_TO_SCRIPT
        }
    metadata: dict[str, Any] = {
        "source": "cache",
        "cache_dir": str(cache_dir),
        "crop_dir": str(crop_dir),
        "dataset": f"ICDAR 2019 MLT ({ICDAR_MLT_REPO_ID})",
        "license": ICDAR_MLT_LICENSE,
        "requested_languages": sorted(wanted_languages) if wanted_languages is not None else "all",
        "requested_limit_per_language": limit,
    }

    samples: list[dict[str, Any]] = []
    available_per_language: dict[str, int] = {}
    errors: list[str] = []
    sources: set[str] = set()

    for script in sorted(wanted_scripts):
        language = ICDAR_MLT_SCRIPT_MAP[script][0]
        mdb_path, error, downloaded = _ensure_icdar_mlt_script(script, cache_dir, allow_download)
        if error or mdb_path is None:
            errors.append(f"{script}: {error}")
            continue
        sources.add("download" if downloaded else "cache")

        available = 0
        kept: list[dict[str, Any]] = []
        try:
            for suffix, text in _iter_icdar_mlt_index(mdb_path):
                if len(text) < ICDAR_MLT_MIN_TEXT_CHARS or len(text) > ICDAR_MLT_MAX_TEXT_CHARS:
                    continue
                available += 1
                kept.append({"suffix": suffix, "text": text})
        except Exception as exc:  # noqa: BLE001 - corrupted LMDBs are reported
            errors.append(f"{script}: {exc}")
            continue

        available_per_language[language] = available
        rng = random.Random(seed)
        rng.shuffle(kept)
        for entry in kept[:limit]:
            sample_id = f"icdar_mlt_{language}_{entry['suffix']}"
            crop_path = crop_dir / f"{sample_id}.png"
            if not crop_path.exists():
                image_bytes = _read_icdar_mlt_image(mdb_path, entry["suffix"])
                if image_bytes is None:
                    continue
                crop_dir.mkdir(parents=True, exist_ok=True)
                with Image.open(io.BytesIO(image_bytes)) as image:
                    image.convert("RGB").save(crop_path)
            samples.append(
                {
                    "id": sample_id,
                    "image_path": str(crop_path),
                    "source_language": language,
                    "ref_text": entry["text"],
                    "split": script,
                }
            )

    metadata.update(
        {
            "source": "+".join(sorted(sources)) if sources else "missing",
            "returned_samples": len(samples),
            "available_samples": sum(available_per_language.values()),
            "available_per_language": available_per_language,
            "per_language": {
                language: sum(1 for sample in samples if sample["source_language"] == language)
                for language in sorted({sample["source_language"] for sample in samples})
            },
            "meets_requirement": len(samples) >= MIN_EVAL_SAMPLES,
        }
    )
    if errors:
        metadata["error"] = "; ".join(errors)
    return samples, metadata


def get_context_dataset(
    limit: int = MIN_EVAL_SAMPLES,
    cache_dir: Path | None = None,
    allow_download: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Load at least 100 context cases: 15 curated cases plus online En-Vi pairs.

    Online samples are selected by preset-specific keyword cues. The merged
    selection is cached in ``context_online.json`` for deterministic reruns.
    """
    cache_dir = cache_dir or DEFAULT_CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "context_online.json"
    curated = load_context_dataset()
    metadata: dict[str, Any] = {
        "source": "curated",
        "cache_file": str(cache_file),
        "requested_limit": limit,
        "minimum_required": MIN_EVAL_SAMPLES,
        "dataset": "curated + Tatoeba/QED/FLORES-200",
        "license": f"mixed: curated, {TATOEBA_LICENSE}, {QED_LICENSE}, {FLORES_LICENSE}",
        "licenses": ["curated", TATOEBA_LICENSE, QED_LICENSE, FLORES_LICENSE],
    }

    if not allow_download:
        samples = curated[:limit]
        metadata.update(
            {
                "returned_samples": len(samples),
                "available_samples": len(curated),
                "meets_requirement": len(samples) >= MIN_EVAL_SAMPLES,
            }
        )
        return samples, metadata

    online: list[dict[str, Any]] = []
    if cache_file.exists():
        try:
            cached = _read_json(cache_file)
            if cached and isinstance(cached, list):
                online = cached
                metadata["source"] = "cache"
        except Exception as e:
            logger.debug("Failed reading cache %s: %s", cache_file, e)

    if not online:
        pairs_by_source = _load_online_context_pairs(cache_dir)
        online = _select_online_context(pairs_by_source, curated)
        if online:
            _write_json(cache_file, online)
            metadata["source"] = "curated+online"
            logger.info("Cached %d online context samples to %s", len(online), cache_file)

    merged: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in [*curated, *online]:
        key = (str(item.get("source", "")), str(item.get("reference", "")))
        if key in seen:
            continue
        merged.append(item)
        seen.add(key)

    samples = merged[:limit]
    preset_counts = {
        preset: sum(1 for item in samples if item.get("preset") == preset)
        for preset in CONTEXT_PRESET_TARGETS
    }
    metadata.update(
        {
            "returned_samples": len(samples),
            "available_samples": len(merged),
            "curated_samples": len(curated),
            "online_samples": len(online),
            "preset_counts": preset_counts,
            "meets_requirement": len(samples) >= MIN_EVAL_SAMPLES,
        }
    )
    return samples, metadata


LOCAL_ASR_SAMPLES = [
    ("sample_16k.wav", "Một hai ba bốn một hai ba bốn thử giọng thử giọng."),
    ("sample.wav", "Một hai ba bốn một hai ba bốn thử giọng thử giọng."),
    ("two.wav", "Một hai ba bốn một hai ba bốn thử giọng thử giọng."),
]


def get_asr_samples(
    limit: int = 10,
    workspace_root: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Load local repository WAV files for ASR smoke evaluation.

    VIVOS is not downloaded or bundled here. The references below are manual
    and marked as unverified, so WER/CER are only indicative until a human has
    checked them against the audio.
    """
    samples: list[dict[str, Any]] = []

    if workspace_root is None:
        workspace_root = DEFAULT_BENCHMARK_DIR.parent.parent

    for filename, approx_ref in LOCAL_ASR_SAMPLES:
        file_path = workspace_root / filename
        if file_path.exists() and file_path.stat().st_size > 1000:
            samples.append(
                {
                    "id": file_path.stem,
                    "audio_path": str(file_path.resolve()),
                    "reference": approx_ref,
                    "reference_verified": False,
                }
            )

    return samples[:limit]


def get_vivos_samples(
    limit: int = 10,
    workspace_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Deprecated alias for :func:`get_asr_samples`."""
    return get_asr_samples(limit=limit, workspace_root=workspace_root)


# ── Bilingual image OCR + translation datasets (en-vi / vi-en) ──────────────
IMAGE_PAIR_DATASETS: dict[str, dict[str, str]] = {
    "en-vi": {
        "dataset": "Bilingual image OCR + translation (en -> vi)",
        "source_language": "en",
        "target_language": "vi",
    },
    "vi-en": {
        "dataset": "Bilingual image OCR + translation (vi -> en)",
        "source_language": "vi",
        "target_language": "en",
    },
}
IMAGE_PAIR_REQUIRED_FIELDS = (
    "id",
    "image",
    "source_language",
    "target_language",
    "expected_ocr",
    "expected_translation",
)
IMAGE_PAIR_LICENSE = "not specified in dataset manifest"


def _safe_extract_zip(archive_path: Path, destination: Path) -> None:
    """Extract a zip archive while rejecting path-traversal members."""
    destination.mkdir(parents=True, exist_ok=True)
    resolved_destination = destination.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(resolved_destination):
                raise ValueError(
                    f"Refusing to extract {member.filename!r}: escapes {destination}"
                )
        archive.extractall(destination)


def _find_image_pair_manifest(
    name: str,
    cache_dir: Path,
) -> tuple[Path, str] | None:
    """Locate the manifest for a pair dataset in extracted dirs or cached zips."""
    if not cache_dir.exists():
        return None

    dir_candidates = [
        path
        for path in sorted(cache_dir.iterdir())
        if path.is_dir() and path.name.startswith(f"{name}-")
    ]
    dir_candidates.append(cache_dir / name)
    for candidate in dir_candidates:
        for manifest in (
            candidate / name / f"{name}.json",
            candidate / f"{name}.json",
        ):
            if manifest.is_file():
                return manifest, "cache"

    for archive_path in sorted(cache_dir.glob(f"{name}-*.zip")):
        extracted_dir = cache_dir / archive_path.stem
        try:
            if not extracted_dir.exists():
                _safe_extract_zip(archive_path, extracted_dir)
        except Exception as exc:  # noqa: BLE001 - try the next archive
            logger.warning("Failed extracting %s: %s", archive_path, exc)
            continue
        for manifest in (
            extracted_dir / name / f"{name}.json",
            extracted_dir / f"{name}.json",
        ):
            if manifest.is_file():
                return manifest, "cache_zip_extracted"

    return None


def _resolve_image_pair_path(
    manifest_dir: Path,
    dataset_root: Path,
    image_ref: str,
) -> tuple[Path | None, bool]:
    """Resolve a manifest image path; return ``(path, used_extension_fallback)``."""
    relative = Path(image_ref)
    candidates = [
        manifest_dir / relative,
        dataset_root / relative,
        manifest_dir / relative.name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate, False
    suffix = relative.suffix.lower()
    alternatives = (
        (".jpg", ".jpeg")
        if suffix == ".webp"
        else (".webp",)
        if suffix in {".jpg", ".jpeg"}
        else ()
    )
    for candidate in candidates:
        for alternative in alternatives:
            fallback = candidate.with_suffix(alternative)
            if fallback.is_file():
                return fallback, True
    return None, False


def get_image_pair_samples(
    name: str,
    limit: int | None = None,
    cache_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Load a bilingual image OCR + translation dataset from its JSON manifest.

    Supports both an extracted cache directory (``<name>-*/<name>/<name>.json``)
    and a cached zip archive (extracted on first use). Each sample carries the
    manifest fields ``expected_ocr`` and ``expected_translation`` plus the
    resolved ``image_path``. Raises ``ValueError`` when the manifest is missing,
    malformed, has duplicate ids, or references an image that cannot be found.
    """
    if name not in IMAGE_PAIR_DATASETS:
        raise ValueError(
            f"Unknown image pair dataset {name!r}; expected one of "
            f"{sorted(IMAGE_PAIR_DATASETS)}"
        )
    spec = IMAGE_PAIR_DATASETS[name]
    cache_dir = cache_dir or DEFAULT_CACHE_DIR
    located = _find_image_pair_manifest(name, cache_dir)
    if located is None:
        raise ValueError(
            f"Image pair dataset {name!r} not found under {cache_dir} "
            f"(expected {name}-*/{name}/{name}.json or {name}-*.zip)"
        )
    manifest_path, source = located
    manifest_dir = manifest_path.parent
    dataset_root = manifest_dir.parent

    try:
        raw_manifest = _read_json(manifest_path)
    except Exception as exc:  # noqa: BLE001 - surface manifest parse errors clearly
        raise ValueError(f"Could not read manifest {manifest_path}: {exc}") from exc
    if not isinstance(raw_manifest, list):
        raise ValueError(
            f"Manifest {manifest_path} must contain a JSON list, got "
            f"{type(raw_manifest).__name__}"
        )

    samples: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    extension_fallbacks: list[str] = []
    review_statuses: dict[str, int] = {}

    for index, entry in enumerate(raw_manifest):
        if not isinstance(entry, dict):
            raise ValueError(f"Manifest entry #{index} in {manifest_path} is not an object")
        missing_fields = [
            field for field in IMAGE_PAIR_REQUIRED_FIELDS if field not in entry
        ]
        if missing_fields:
            raise ValueError(
                f"Manifest entry #{index} in {manifest_path} is missing fields: "
                f"{missing_fields}"
            )
        sample_id = str(entry["id"]).strip()
        if not sample_id:
            raise ValueError(f"Manifest entry #{index} in {manifest_path} has an empty id")
        if sample_id in seen_ids:
            raise ValueError(f"Duplicate sample id {sample_id!r} in {manifest_path}")
        seen_ids.add(sample_id)
        for field in ("image", "source_language", "target_language", "expected_ocr", "expected_translation"):
            if not isinstance(entry[field], str) or not entry[field].strip():
                raise ValueError(
                    f"Manifest entry {sample_id!r} in {manifest_path} has an empty "
                    f"or non-string {field!r}"
                )

        image_ref = entry["image"].strip()
        image_path, used_fallback = _resolve_image_pair_path(
            manifest_dir,
            dataset_root,
            image_ref,
        )
        if image_path is None:
            raise ValueError(
                f"Image for sample {sample_id!r} not found: {image_ref!r} "
                f"(manifest {manifest_path})"
            )
        if used_fallback:
            extension_fallbacks.append(sample_id)

        review_status = str(entry.get("review_status", "unknown"))
        review_statuses[review_status] = review_statuses.get(review_status, 0) + 1
        samples.append(
            {
                "id": sample_id,
                "image_path": str(image_path.resolve()),
                "source_language": entry["source_language"].strip(),
                "target_language": entry["target_language"].strip(),
                "expected_ocr": entry["expected_ocr"].strip(),
                "expected_translation": entry["expected_translation"].strip(),
                "review_status": review_status,
                "dataset": name,
            }
        )

    available_samples = len(samples)
    if limit is not None and limit > 0:
        samples = samples[:limit]

    warnings: list[str] = []
    draft_samples = review_statuses.get("draft", 0)
    if draft_samples:
        warnings.append(
            f"{draft_samples}/{available_samples} references are marked "
            "review_status=draft and have not been human-reviewed."
        )

    metadata: dict[str, Any] = {
        "dataset": spec["dataset"],
        "name": name,
        "source": source,
        "manifest_path": str(manifest_path.resolve()),
        "license": IMAGE_PAIR_LICENSE,
        "source_language": spec["source_language"],
        "target_language": spec["target_language"],
        "requested_limit": limit,
        "available_samples": available_samples,
        "returned_samples": len(samples),
        "review_statuses": review_statuses,
        "draft_samples": draft_samples,
        "extension_fallbacks": extension_fallbacks,
        "warnings": warnings,
    }
    return samples, metadata
