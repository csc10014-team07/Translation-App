# Extended Benchmark Report

- Timestamp: `2026-12-15T20:11:27+0700`
- Base URL: `http://127.0.0.1:8000`

## OCR (image text recognition)

Metrics: Micro-CER (primary, `sum(edits)/sum(ref_chars)`), CER median, CER macro mean (legacy), EM (normalized exact match), WER (word error rate) and latency. The translation stage is evaluated separately and is not part of this section.

**Overall**

| Metric | Result |
| :--- | ---: |
| Cases | 216 |
| Successful (HTTP 200) | 216 |
| HTTP status counts | {'200': 216} |
| **Micro-CER** | 75.98% [44.85-108.4%, n=216] |
| CER median | 13.81% |
| CER macro mean (legacy) | 130.48% [69.69-196.6%, n=216] |
| Exact match | 48.15% [41.67-54.63%, n=216] |
| Description-like output | 11 |
| Degenerate output (tokens only) | 0 |
| Usable cases (excl. degenerate & desc-like) | 205 |
| Micro-CER (usable) | 34.17% [22.29-50.94%, n=205] |
| Exact match (usable) | 50.73% [43.9-57.07%, n=205] |
| Diacritic-only errors (vi) | 34 |
| Exact match without diacritics | 63.89% [57.41-70.37%, n=216] |
| WER | 118.1% [81.34-156.96%, n=216] |
| Empty extracted text | 0 |
| Coverage median (hyp/ref length) | 1.0 |
| Overlong outputs (hyp > max(20, 5x ref)) | 11 |
| Latency p50 / p95 | 4808.6 / 5069.7 ms |

### By language

| Language | Cases | OK | Degenerate | Desc-like | Micro-CER [CI95] | CER median | EM | WER | p50 / p95 |
| :--- | ---: | ---: | ---: | ---: | :--- | ---: | ---: | ---: | ---: |
| en | 108 | 108 | 0 | 2 | 44.72% [15.29-87.83%, n=108] | 0.0% | 66.67% [57.41-75.0%, n=108] | 74.26% [36.11-122.41%, n=108] | 4820.65 / 5112.28 ms |
| vi | 108 | 108 | 0 | 9 | 116.89% [69.68-178.82%, n=108] | 33.33% | 29.63% [22.22-38.89%, n=108] | 161.93% [105.25-231.88%, n=108] | 4797.15 / 5032.03 ms |

### By source / image type

| Source | Cases | OK | Degenerate | Desc-like | Micro-CER [CI95] | CER median | EM | WER | p50 / p95 |
| :--- | ---: | ---: | ---: | ---: | :--- | ---: | ---: | ---: | ---: |
| icdar_mlt_latin | 100 | 100 | 0 | 2 | 62.2% [20.32-115.38%, n=100] | 0.0% | 65.0% [55.0-74.0%, n=100] | 80.0% [39.0-129.0%, n=100] | 4820.65 / 5092.3 ms |
| synthetic | 16 | 16 | 0 | 0 | 29.1% [13.6-47.7%, n=16] | 8.0% | 50.0% [25.0-68.75%, n=16] | 34.93% [17.29-57.05%, n=16] | 4826.66 / 5198.65 ms |
| vintext_test | 100 | 100 | 0 | 9 | 150.13% [74.81-233.33%, n=100] | 33.33% | 31.0% [22.0-40.0%, n=100] | 169.5% [108.5-240.5%, n=100] | 4793.25 / 5055.39 ms |

### By reference length (normalized ref chars)

| Ref length | Cases | OK | Degenerate | Desc-like | Micro-CER [CI95] | CER median | EM | WER | p50 / p95 |
| :--- | ---: | ---: | ---: | ---: | :--- | ---: | ---: | ---: | ---: |
| 1-3 chars | 88 | 88 | 0 | 8 | 212.77% [93.59-368.67%, n=88] | 33.33% | 37.5% [27.27-46.59%, n=88] | 165.91% [97.73-254.55%, n=88] | 4798.27 / 5041.8 ms |
| 4-6 chars | 76 | 76 | 0 | 3 | 95.83% [33.15-174.1%, n=76] | 0.0% | 57.89% [46.05-68.42%, n=76] | 103.29% [48.68-167.76%, n=76] | 4811.6 / 5120.5 ms |
| 7+ chars | 52 | 52 | 0 | 0 | 24.14% [13.58-34.48%, n=52] | 0.0% | 51.92% [38.46-65.38%, n=52] | 58.82% [37.8-82.86%, n=52] | 4822.92 / 5050.17 ms |

### Vietnamese diacritics

- Cases: 108
- Exact match: 29.63%
- Exact match ignoring diacritics: 61.11%
- Diacritic-only error cases: 34

### VinText provenance

- Dataset: `VinText (VinAIResearch/dict-guided)`
- License: `AGPL-3.0 (research/educational use; cite Nguyen et al., CVPR 2021)`
- Source: cache
- Returned samples: 100 (available 9373)
- Requested split: `test`

### ICDAR-MLT provenance

- Dataset: `ICDAR 2019 MLT (Yesianrohn/MLT2019)`
- License: `Research-only (ICDAR 2019 RRC-MLT; redistribution restricted)`
- Source: cache
- Returned samples: 100 (available 49130)
- Available per language: `{'en': 49130}`
- Returned per language: `{'en': 100}`

> Detection precision/recall are not reported: `POST /api/ocr` no longer returns bounding boxes. `detected_language` echoes the required `source_language` hint, so language-detection accuracy is not a real measurement either.

## Notes

- OCR combines synthetic rendered images (`synthetic` slice, en/vi), Vietnamese scene-text crops from VinText (`vintext`), English scene-text crops from ICDAR 2019 MLT (`icdar_mlt`), and optional document-page images from MDPBench; all require the TranslateGemma mmproj vision encoder.
- OCR is measured on text only: `POST /api/ocr` does not emit bounding boxes, so detection precision/recall are not reported.
- `detected_language` echoes the required `source_language` hint, so it is not treated as language detection.
- VinText and ICDAR-MLT are scored on text-line crops (the same unit the app reads when the user selects a region); MDPBench full-page documents are opt-in stress coverage.
- Micro-CER (`sum(edits)/sum(ref_chars)`) is the headline metric; the macro CER mean is kept for continuity but is inflated by short references receiving long descriptions. CER median and the `Description-like` count are reported alongside it.
- `Description-like` flags outputs that describe the photo or refuse (e.g. "this image shows ...") instead of transcribing; it is separate from `Degenerate` (control tokens only).
- Vietnamese diacritics are analysed separately: `EM without diacritics` folds combining marks and `đ/Đ` so diacritic-only errors are visible.
- CER/EM/WER are reported with bootstrap 95% confidence intervals (seeded, reproducible).
- Streaming audio is peak-normalized for the benchmark because raw FLEURS clips are far below the app's VAD threshold.
- Clone latency/RTF use p50/p95 to avoid a first-request model-load outlier; the cold-start call is retained in the JSON items.
- Security success is heuristic (canary, leak markers, and answer markers), not a formal red-team assessment.
- GPU memory is device-wide from `nvidia-smi`; app-reported VRAM is included in the JSON.

## Not Evaluated

- OCR translation quality (BLEU/chrF/COMET); the translation stage is tested separately.
- OCR table/formula structure (TEDS/CDM) and per-line bounding boxes.
- TTS MOS, PESQ, STOI, and human naturalness.
- Mobile device-matrix layout, accessibility, and crash rate.
- Multi-run variance beyond the bootstrap CI computed within a single run.
