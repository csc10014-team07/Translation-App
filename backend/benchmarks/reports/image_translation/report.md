# Image OCR + Translation Benchmark

- Timestamp: `2026-12-16T15:03:07+0700`
- Base URL: `http://127.0.0.1:8000`
- Datasets: `en-vi, vi-en`

Metrics: OCR uses Micro-CER (`sum(edits)/sum(ref_chars)`), CER median, exact match with and without diacritics, WER, and latency. Translation uses corpus BLEU, average sentence BLEU, average chrF++, normalized EM, and latency. Measured only; no pass/fail threshold is defined.

## Dataset `en-vi`

- Name: `en-vi`
- Dataset: `Bilingual image OCR + translation (en -> vi)`
- Source: `cache`
- Manifest: `backend/benchmarks/cache/en-vi-20261215T152332Z-1-001/en-vi/en-vi.json`
- License: `not specified in dataset manifest`
- Language pair: `en` -> `vi`
- Samples: 45 (available 45)
- Review statuses: `{'draft': 45}`
- **Warning**: 45/45 references are marked review_status=draft and have not been human-reviewed.

### OCR

| Metric | Result |
| :--- | ---: |
| Cases | 45 |
| Successful (HTTP 200) | 45 |
| HTTP status counts | {'200': 45} |
| **Micro-CER** | 39.86% [19.47-73.92%, n=45] |
| CER median | 2.78% |
| CER macro mean | 247.25% [31.41-636.01%, n=45] |
| Exact match | 46.67% [33.33-62.22%, n=45] |
| Exact match without diacritics | 46.67% [33.33-62.22%, n=45] |
| Diacritic-only errors (vi) | 0 |
| Description-like output | 1 |
| Degenerate output | 0 |
| Empty extracted text | 3 |
| WER | 216.07% [38.01-521.63%, n=45] |
| Latency p50 / p95 | 5370.71 / 6791.95 ms |

### Retry log

- Max attempts per sample: 2
- Retried samples: 3
- Recovered after retry: 0
- Still failing after retry: 3

| Sample | First attempt issue | Retry issue | Final used |
| :--- | :--- | :--- | ---: |
| `0c8fba4e` | ocr_empty_text | ocr_empty_text | 2 |
| `1feddb5f` | ocr_empty_text | ocr_empty_text | 2 |
| `2a51108e` | ocr_empty_text | ocr_empty_text | 2 |

### Translation

`End-to-end` reads the image and translates in one `/api/ocr` call; `MT separate` translates the manifest `expected_ocr` text with `/api/translate` so OCR errors are excluded from the translation score.

| Metric | End-to-end | MT separate | Delta (E2E - MT) |
| :--- | ---: | ---: | ---: |
| Cases | 45 | 45 | - |
| Successful | 45 | 45 | - |
| Error cases | 0 | 0 | - |
| Corpus BLEU | 26.99 | 32.24 | -5.25 |
| Avg sentence BLEU | 23.61 | 22.61 | 1.0 |
| Avg chrF++ | 39.59 | 37.77 | 1.82 |
| Normalized EM | 2.22% [0.0-6.67%, n=45] | 2.22% [0.0-6.67%, n=45] | 0.0% |
| Empty translations | 3 | 0 | - |
| Latency p50 / p95 | 5348.61 / 6767.17 ms | 399.64 / 818.69 ms | 4948.97 ms (p50) |

> References for `en-vi` carry `review_status` values `{'draft': 45}`; `draft` entries are not human-reviewed gold references.

## Dataset `vi-en`

- Name: `vi-en`
- Dataset: `Bilingual image OCR + translation (vi -> en)`
- Source: `cache`
- Manifest: `backend/benchmarks/cache/vi-en-20261215T152346Z-1-001/vi-en/vi-en.json`
- License: `not specified in dataset manifest`
- Language pair: `vi` -> `en`
- Samples: 40 (available 40)
- Review statuses: `{'draft': 40}`
- **Warning**: 40/40 references are marked review_status=draft and have not been human-reviewed.

### OCR

| Metric | Result |
| :--- | ---: |
| Cases | 40 |
| Successful (HTTP 200) | 40 |
| HTTP status counts | {'200': 40} |
| **Micro-CER** | 72.76% [50.83-111.14%, n=40] |
| CER median | 67.43% |
| CER macro mean | 116.64% [68.6-193.67%, n=40] |
| Exact match | 2.5% [0.0-7.5%, n=40] |
| Exact match without diacritics | 2.5% [0.0-7.5%, n=40] |
| Diacritic-only errors (vi) | 0 |
| Description-like output | 3 |
| Degenerate output | 0 |
| Empty extracted text | 8 |
| WER | 125.58% [76.82-191.73%, n=40] |
| Latency p50 / p95 | 5146.2 / 6459.7 ms |

### Retry log

- Max attempts per sample: 2
- Retried samples: 8
- Recovered after retry: 0
- Still failing after retry: 8

| Sample | First attempt issue | Retry issue | Final used |
| :--- | :--- | :--- | ---: |
| `im0138` | ocr_empty_text | ocr_empty_text | 2 |
| `im0036` | ocr_empty_text | ocr_empty_text | 2 |
| `im1295` | ocr_empty_text | ocr_empty_text | 2 |
| `im1757` | ocr_empty_text | ocr_empty_text | 2 |
| `im1414` | ocr_empty_text | ocr_empty_text | 2 |
| `im1500` | ocr_empty_text | ocr_empty_text | 2 |
| `im1595` | ocr_empty_text | ocr_empty_text | 2 |
| `im1688` | ocr_empty_text | ocr_empty_text | 2 |

### Translation

`End-to-end` reads the image and translates in one `/api/ocr` call; `MT separate` translates the manifest `expected_ocr` text with `/api/translate` so OCR errors are excluded from the translation score.

| Metric | End-to-end | MT separate | Delta (E2E - MT) |
| :--- | ---: | ---: | ---: |
| Cases | 40 | 40 | - |
| Successful | 40 | 40 | - |
| Error cases | 0 | 0 | - |
| Corpus BLEU | 14.13 | 24.39 | -10.26 |
| Avg sentence BLEU | 9.87 | 29.89 | -20.02 |
| Avg chrF++ | 20.8 | 29.09 | -8.29 |
| Normalized EM | 0.0% [0.0-0.0%, n=40] | 15.0% [5.0-27.5%, n=40] | -15.0% |
| Empty translations | 8 | 0 | - |
| Latency p50 / p95 | 5121.51 / 6430.44 ms | 200.63 / 490.71 ms | 4920.88 ms (p50) |

> References for `vi-en` carry `review_status` values `{'draft': 40}`; `draft` entries are not human-reviewed gold references.

## Notes

- Only the dataset manifests (`en-vi.json`, `vi-en.json`) are used; no labels or references from other datasets are merged.
- End-to-end translation quality is measured on `/api/ocr` output with `include_translation=true`; separate MT translates `expected_ocr` directly through `/api/translate`.
- Each sample gets at most one retry when a request fails or returns empty/degenerate text; aggregate metrics use the post-retry result.
- Description-like output is reported but not retried.
- Draft references are reported as-is and labelled as not human-reviewed.
- Requests are sent sequentially to avoid inference contention.
