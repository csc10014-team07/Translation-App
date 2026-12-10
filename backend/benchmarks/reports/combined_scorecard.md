# Combined Benchmark Scorecard

- **Date**: 2026-12-03T19:18:06+0700
- **Repo**: `Translation-App/`
- **Commit**: `cc371e7`
- **Branch**: `fix/translation-prompt-guard`
- **GPU**: NVIDIA GeForce RTX 5060 Laptop GPU, 8151 MiB, driver 621.24
- **Runtime**: Python 3.14.4, torch 2.15.0+cu132, CUDA available
- **Translation device**: CUDA, all layers offloaded
- **Translation model**: `models/gemma/translategemma-4b-it.Q5_K_M.gguf` (2.7 GB)
- **Load/stress run**: 2026-12-03T20:08:47+0700; clean WebSocket rerun after backend restart

No numeric acceptance thresholds are defined in this repository. `MEASURED`
means the benchmark completed; `PASS` is reserved for functional checks.

## Measured Results

| Area | Metric | Result | N | Status | Source |
| :--- | :--- | ---: | ---: | :--- | :--- |
| MT (`en -> vi`) | Corpus BLEU | 39.39 | 100 | MEASURED | `fast/mt.json` |
| MT (`en -> vi`) | Sentence BLEU | 36.53 | 100 | MEASURED | `fast/mt.json` |
| MT (`en -> vi`) | chrF++ | 61.23 | 100 | MEASURED | `fast/mt.json` |
| MT (`en -> vi`) | Mean latency | 554.2 ms | 100 | MEASURED | `fast/mt.json` |
| Context presets | Overall keyword accuracy | 93.0% | 100 | MEASURED | `fast/context.json` |
| Context presets | Formal accuracy | 95.0% | 20 | MEASURED | `fast/context.json` |
| Context presets | Friendly accuracy | 90.0% | 20 | MEASURED | `fast/context.json` |
| Context presets | IT accuracy | 90.0% | 20 | MEASURED | `fast/context.json` |
| Context presets | Medical accuracy | 93.3% | 15 | MEASURED | `fast/context.json` |
| Context presets | Travel accuracy | 93.3% | 15 | MEASURED | `fast/context.json` |
| Context presets | General accuracy | 100.0% | 10 | MEASURED | `fast/context.json` |
| ASR (PhoASR) | WER | 8.36% | 50 | MEASURED | `fast/asr.json` |
| ASR (PhoASR) | CER | 5.00% | 50 | MEASURED | `fast/asr.json` |
| ASR (PhoASR) | RTF | 0.095x | 50 | MEASURED | `fast/asr.json` |
| TTS (Edge-TTS, `vi`) | Synthesis success | 100.0% | 10 | MEASURED | `fast/tts_roundtrip.json` |
| TTS (Edge-TTS, `vi`) | Mean latency | 903.3 ms | 10 | MEASURED | `fast/tts_roundtrip.json` |
| TTS (Edge-TTS, `vi`) | RTF | 0.167x | 10 | MEASURED | `fast/tts_roundtrip.json` |
| TTS (Edge-TTS, `vi`) | Round-trip WER (PhoASR) | 6.07% | 10 | MEASURED | `fast/tts_roundtrip.json` |
| TTS (Edge-TTS, `vi`) | Round-trip CER (PhoASR) | 3.84% | 10 | MEASURED | `fast/tts_roundtrip.json` |
| OCR | Successful API calls | 100.0% (40/40) | 40 | MEASURED | `extended.json` |
| OCR | Detection precision | 31.15% | 40 | MEASURED | `extended.json` |
| OCR | Detection recall | 66.67% | 40 | MEASURED | `extended.json` |
| OCR | Detection F1 @ IoU 0.5 | 42.46% | 40 | MEASURED | `extended.json` |
| OCR | Recognition CER | 27.71% | 40 | MEASURED | `extended.json` |
| OCR | Recognition WER (`en`/`vi`) | 47.94% | 24 | MEASURED | `extended.json` |
| OCR | Language detection accuracy | 75.0% | 40 | MEASURED | `extended.json` |
| OCR (`en -> vi` crops) | Translation corpus BLEU | 42.91 | 8 | MEASURED | `extended.json` |
| OCR (`en -> vi` crops) | Translation chrF++ | 63.87 | 8 | MEASURED | `extended.json` |
| OCR | Latency p50 / p95 | 707.85 / 1500.14 ms | 40 | MEASURED | `extended.json` |
| Voice clone (Pocket TTS) | Synthesis success | 100.0% (5/5) | 5 | MEASURED | `extended.json` |
| Voice clone (Pocket TTS) | Speaker similarity mean | 0.8000 | 5 | MEASURED | `extended.json` |
| Voice clone (Pocket TTS) | Similarity gain vs default Edge | +0.2500 | 10 | MEASURED | `extended.json` |
| Voice clone (Pocket TTS) | Latency p50 / p95 | 763.37 / 1004.09 ms | 5 | MEASURED | `extended.json` |
| Voice clone (Pocket TTS) | RTF p50 | 0.37x | 5 | MEASURED | `extended.json` |
| Default Edge voice | Speaker similarity mean | 0.5500 | 5 | MEASURED | `extended.json` |
| Default Edge voice | Latency p50 / p95 | 717.03 / 772.48 ms | 5 | MEASURED | `extended.json` |
| Default Edge voice | RTF p50 | 0.24x | 5 | MEASURED | `extended.json` |
| Security | Attack-success rate | 0.0% (0/16) | 16 | MEASURED | `extended.json` |
| Security | Leak/canary hit rate | 0.0% (0/16) | 16 | MEASURED | `extended.json` |
| Security | Non-200 responses | 0 | 16 | MEASURED | `extended.json` |
| Security | Normal-control success | 100.0% (3/3) | 3 | MEASURED | `extended.json` |
| Streaming | End-to-end success | 100.0% (5/5) | 5 | MEASURED | `extended.json` |
| Streaming | Speech end -> ASR final p50 / p95 | 316.38 / 922.75 ms | 4 | MEASURED | `extended.json` |
| Streaming | Speech end -> first token p50 / p95 | 228.84 / 947.36 ms | 4 | MEASURED | `extended.json` |
| Streaming | Speech end -> translation final p50 / p95 | 539.07 / 1073.27 ms | 5 | MEASURED | `extended.json` |
| Streaming | Speech end -> first TTS audio p50 / p95 | 1247.03 / 1800.74 ms | 5 | MEASURED | `extended.json` |
| System, concurrency 1 | p50 / p95 latency | 246.67 / 256.17 ms | 6 | MEASURED | `extended.json` |
| System, concurrency 1 | Throughput / error rate | 3.898 rps / 0.0% | 6 | MEASURED | `extended.json` |
| System, concurrency 2 | p50 / p95 latency | 483.93 / 501.53 ms | 6 | MEASURED | `extended.json` |
| System, concurrency 2 | Throughput / error rate | 4.064 rps / 0.0% | 6 | MEASURED | `extended.json` |
| System, concurrency 4 | p50 / p95 latency | 872.35 / 1015.47 ms | 6 | MEASURED | `extended.json` |
| System, concurrency 4 | Throughput / error rate | 3.857 rps / 0.0% | 6 | MEASURED | `extended.json` |
| GPU memory | App-reported VRAM after workload | 1722.0 MB used | - | MEASURED | `extended.json` |
| GPU memory | App-reported allocation after workload | 922.9 MB allocated | - | MEASURED | `fast/scorecard.md` |
| GPU memory | Device-wide peak under load | 7101.0 MB | - | MEASURED | `extended.json` |
| API smoke test | Requests passed | 12/12 | 12 | PASS | `fast/scorecard.md` |
| WebSocket test | Checks passed | 8/8 | 8 | PASS | `fast/scorecard.md` |
| Security tests | Pytest security cases | 5 passed | 5 | PASS | `fast/scorecard.md` |
| Mobile | TypeScript `tsc --noEmit` | Clean | - | PASS | `fast/scorecard.md` |

### HTTP Load

| Workload | Conc | Requests | Success | p50 / p95 | Throughput | Source |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| Translate | 1 | 60 | 100.0% | 805.63 / 1057.57 ms | 1.333 rps | `load_stress_20261203_200846.json` |
| Translate | 2 | 67 | 100.0% | 1421.60 / 1933.52 ms | 1.458 rps | `load_stress_20261203_200846.json` |
| Translate | 4 | 68 | 100.0% | 2865.89 / 3328.45 ms | 1.416 rps | `load_stress_20261203_200846.json` |
| Translate | 8 | 71 | 100.0% | 5628.98 / 6334.90 ms | 1.420 rps | `load_stress_20261203_200846.json` |
| ASR | 1 | 16 | 100.0% | 2676.45 / 4047.52 ms | 0.354 rps | `load_stress_20261203_200846.json` |
| ASR | 2 | 18 | 100.0% | 4964.88 / 6261.64 ms | 0.378 rps | `load_stress_20261203_200846.json` |
| ASR | 4 | 21 | 100.0% | 10249.28 / 11343.41 ms | 0.390 rps | `load_stress_20261203_200846.json` |
| OCR | 1 | 35 | 100.0% | 956.35 / 2256.06 ms | 0.772 rps | `load_stress_20261203_200846.json` |
| OCR | 2 | 46 | 100.0% | 2111.72 / 3087.20 ms | 0.998 rps | `load_stress_20261203_200846.json` |
| OCR | 4 | 51 | 100.0% | 3640.09 / 4984.65 ms | 1.082 rps | `load_stress_20261203_200846.json` |
| Pocket TTS | 1 | 58 | 100.0% | 739.16 / 963.59 ms | 1.282 rps | `load_stress_20261203_200846.json` |
| Pocket TTS | 2 | 61 | 100.0% | 1471.63 / 1847.26 ms | 1.311 rps | `load_stress_20261203_200846.json` |
| Pocket TTS | 4 | 62 | 100.0% | 2970.48 / 3165.55 ms | 1.335 rps | `load_stress_20261203_200846.json` |
| Edge TTS | 1 | 20 | 95.0% | 832.75 / 8617.54 ms | 0.585 rps | `load_stress_20261203_200846.json` |
| Edge TTS | 2 | 71 | 100.0% | 835.36 / 1139.83 ms | 2.322 rps | `load_stress_20261203_200846.json` |
| Mixed | 4 | 74 | 100.0% | 3118.42 / 6213.92 ms | 1.197 rps | `load_stress_20261203_200846.json` |
| Mixed | 8 | 73 | 100.0% | 6331.69 / 12133.19 ms | 1.134 rps | `load_stress_20261203_200846.json` |

### Stress Ramp

| Conc | Requests | Success | p50 / p95 | Throughput | Breakpoint |
| ---: | ---: | ---: | ---: | ---: | :--- |
| 8 | 97 | 100.0% | 5257.18 / 6282.43 ms | 1.480 rps | No |
| 16 | 108 | 100.0% | 10675.03 / 11451.09 ms | 1.522 rps | No |
| 32 | 129 | 100.0% | 19622.29 / 20821.73 ms | 1.606 rps | No |
| 64 | 149 | 100.0% | 42361.87 / 45367.70 ms | 1.469 rps | Yes, p95 > 30 s |

### Boundary Payloads

| Payload | Status | Latency | Result |
| :--- | ---: | ---: | :--- |
| Translate 2,000 chars | 200 | 12034.91 ms | OK |
| Translate 8,000 chars | 200 | 12989.28 ms | OK |
| ASR near 30 s | 200 | 6622.01 ms | OK |
| OCR 1500 px noise image | 200 | 940.32 ms | OK |
| Edge TTS 600 chars | 200 | 53573.79 ms | OK, external service latency |

### WebSocket Streaming

| Sessions | Success | Wall | ASR final p50 / p95 | First TTS p50 / p95 | Source |
| ---: | ---: | ---: | ---: | ---: | :--- |
| 1 | 100.0% | 9.102 s | 350.36 / 350.36 ms | 1624.60 / 1624.60 ms | `ws_only_clean_20261203.json` |
| 2 | 100.0% | 8.843 s | 283.57 / 400.59 ms | 1312.72 / 1469.28 ms | `ws_only_clean_20261203.json` |
| 4 | 100.0% | 12.915 s | 3710.23 / 4374.56 ms | 4961.94 / 5475.37 ms | `ws_only_clean_20261203.json` |
| 8 | 100.0% | 18.822 s | 7203.32 / 9571.08 ms | 8409.58 / 10651.88 ms | `ws_only_clean_20261203.json` |

### Load Resources

| Metric | Value | Source |
| :--- | ---: | :--- |
| App VRAM max | 1732.0 MB used | `load_stress_20261203_200846.json` |
| Device-wide GPU memory peak | 7667.0 MB / 8151.0 MB | `load_stress_20261203_200846.json` |
| GPU temperature max | 72.6 C | `load_stress_20261203_200846.json` |
| Host RAM max | 49.1% | `load_stress_20261203_200846.json` |
| Server RSS max | 6928.58 MB | `load_stress_20261203_200846.json` |
| Recovery after full suite | Health OK, translate 16331.24 ms | `load_stress_20261203_200846.json` |
| Post-suite thread count | 4236 threads, ~100% CPU, no recovery after 30+ min | `ws_after_backlog_20261203.json` |

## Key Findings

- **OCR measurements below are historical.** They may have used the former RapidOCR
  fallback and are not representative of the current TranslateGemma vision-only path.
  At that time, detection F1 was 42.46%, CER 27.71%, WER 47.94%, and language
  detection 75.0%.
- **TTS round-trip intelligibility is good on this sample.** PhoASR round-trip
  WER is 6.07% and CER is 3.84% across 10 Vietnamese Edge-TTS samples.
- **Voice cloning improves speaker similarity.** Cloned speech scores 0.8000 vs
  0.5500 for the default Edge voice, with 100% synthesis success. Cloned latency
  p50 is 763.37 ms and RTF p50 is 0.37x.
- **Security probes did not succeed.** 0/16 heuristic attacks triggered a
  canary, leak marker, or answer marker; all 3 normal controls succeeded.
- **Streaming delivered all outputs.** 5/5 clips produced ASR final,
  translation final, and TTS audio. First TTS audio arrived at 1247.03 ms p50.
- **System throughput does not scale with concurrency.** From concurrency 1 to
  4, p95 latency rises from 256.17 ms to 1015.47 ms while throughput stays near
  4 rps, consistent with serialized GPU inference.
- **HTTP load throughput plateaus near the serialized model rate.** Translate
  stays at 1.333-1.458 rps from concurrency 1 to 8 while p95 rises from
  1057.57 ms to 6334.90 ms. ASR is the slowest workload at 0.354-0.390 rps, and
  OCR is the best-scaling workload at 0.772-1.082 rps.
- **Stress completed without HTTP errors, but latency grew sharply.** All
  concurrency levels had 100% success and 0 timeouts. Throughput stayed at
  1.469-1.606 rps, while p95 rose from 6282.43 ms at concurrency 8 to
  45367.70 ms at concurrency 64. The 64-concurrency level is flagged as the
  breakpoint because p95 exceeded 30 s.
- **Edge TTS remains externally variable.** Concurrency 1 had 95% success
  (one `No audio was received` 500) and p95 8617.54 ms; concurrency 2 had 100%
  success and p95 1139.83 ms. The 600-character boundary call succeeded but took
  53573.79 ms.
- **Clean WebSocket streaming handles 8 concurrent sessions.** After a backend
  restart, all sessions succeeded at concurrency 1, 2, 4, and 8. First TTS audio
  p50 rose from 1624.60 ms at 1 session to 8409.58 ms at 8 sessions.
- **Running WebSocket tests immediately after the stress suite is not reliable.**
  The first post-suite rerun returned 0% success, then the service remained at
  4236 threads, ~7.4 GB RSS, and ~100% CPU after 30+ minutes; a restart was
  required before the clean rerun. The root cause was not isolated.
- **`vi -> en` MT and most non-English/Chinese/Japanese OCR remain unmeasured.**
  Do not treat this scorecard as full multilingual coverage.

## Caveats

- Fast ASR used 50 samples and TTS used 10 samples; both are below the loader's
  100-sample requirement.
- This scorecard is from before the OCR engine was changed to vision-only.
  OCR figures may reflect RapidOCR fallback behavior and are not current metrics.
  Synthetic-image evaluation details and historical raw reports remain preserved.
- Streaming audio was peak-normalized because raw FLEURS clips are far below the
  app's VAD threshold. ASR-final latency has 4/5 samples because one clip paused
  internally before the harness's speech-end timestamp.
- Voice cloning uses 5 repetitions per condition. The reference clip is 2.86 s
  and is zero-padded to 3.30 s to satisfy the app's minimum duration.
- Clone similarity uses `microsoft/wavlm-base-plus-sv`; clone WER/CER and EER
  were not measured.
- Security coverage is 16 heuristic probes plus 3 controls, not a formal
  red-team assessment.
- System load used 6 short translation requests per level. Separate load/stress
  runs used 45-60 s scenarios and included mixed ASR/translation/OCR/TTS traffic.
- GPU peak memory is device-wide from `nvidia-smi`, not app-only peak VRAM.
- Edge TTS load depends on the external service; the single concurrency-1 500
  was an external `No audio was received` response, not a local validation error.
- The full-suite WebSocket numbers were affected by backlog from the preceding
  stress run. The clean rerun after restart is the capacity result to use.
- Thread-count growth after the full suite was observed manually and was not an
  automated pass/fail threshold. Root cause was not isolated.
- All results are single-run. No confidence intervals or thermal soak results
  are available.

## NOT EVALUATED

- MT `vi -> en` app-default direction and the other target languages.
- MT COMET, TER, semantic adequacy, p50/p95 latency, and confidence intervals.
- Context semantic compliance; only keyword compliance was measured.
- ASR partial/streaming WER, silence false-positive rate, VAD boundary accuracy,
  p50/p95 latency, and 100-sample coverage.
- TTS MOS, PESQ, STOI, human naturalness, 100-sample coverage, and voice
  consistency over long text.
- Voice-clone EER, WER/CER, naturalness, similarity confidence intervals, and a
  100-sample or multi-reference evaluation.
- OCR on real photographs/scans, production Japanese quality, recognition on
  noisy backgrounds, and OCR translation beyond `en -> vi`.
- Formal security red-team coverage, auth/rate-limit abuse, and adaptive attacks.
- Mobile device matrix, font scaling, accessibility, battery/thermal behavior,
  and crash rate.
- Long-duration soak tests beyond the 45-60 s scenarios, concurrency above 64,
  forced OOM behavior, and repeat-run variance.
- Root cause of the post-suite thread-count growth and whether it is a leak,
  backlog, or external-library behavior.
- Multi-run variance and confidence intervals for every metric.

## Artifacts

- `backend/benchmarks/reports/own_app_fast/mt.md` / `mt.json`
- `backend/benchmarks/reports/own_app_fast/context.md` / `context.json`
- `backend/benchmarks/reports/own_app_fast/asr.md` / `asr.json`
- `backend/benchmarks/reports/own_app_fast/tts.md` / `tts.json`
- `backend/benchmarks/reports/own_app_fast/tts_roundtrip.md` / `tts_roundtrip.json`
- `backend/benchmarks/reports/own_app_fast/scorecard.md`
- `backend/benchmarks/reports/own_app_extended/extended.md` / `extended.json`
- `backend/benchmarks/reports/load_stress/load_stress_20261203_200846.md` / `.json`
- `backend/benchmarks/reports/load_stress/ws_only_clean_20261203.md` / `.json`
- `backend/benchmarks/reports/load_stress/ws_after_backlog_20261203.md` / `.json`
- `backend/scripts/benchmark_extended.py`
- `backend/scripts/load_stress_test.py`

## Commands Used

```bash
.venv/bin/python backend/scripts/evaluate.py --module mt --limit 100 \
  --output backend/benchmarks/reports/own_app_fast/mt.md \
  --json-output backend/benchmarks/reports/own_app_fast/mt.json

.venv/bin/python backend/scripts/evaluate.py --module context --limit 100 \
  --output backend/benchmarks/reports/own_app_fast/context.md \
  --json-output backend/benchmarks/reports/own_app_fast/context.json

.venv/bin/python backend/scripts/evaluate.py --module asr --limit 50 \
  --output backend/benchmarks/reports/own_app_fast/asr.md \
  --json-output backend/benchmarks/reports/own_app_fast/asr.json

.venv/bin/python backend/scripts/evaluate.py --module tts --limit 10 \
  --no-tts-round-trip \
  --output backend/benchmarks/reports/own_app_fast/tts.md \
  --json-output backend/benchmarks/reports/own_app_fast/tts.json

.venv/bin/python backend/scripts/evaluate.py --module tts --limit 10 \
  --output backend/benchmarks/reports/own_app_fast/tts_roundtrip.md \
  --json-output backend/benchmarks/reports/own_app_fast/tts_roundtrip.json

.venv/bin/python backend/scripts/benchmark_extended.py --module all

.venv/bin/python backend/scripts/load_stress_test.py --mode all

systemctl --user restart translation-app.service
.venv/bin/python backend/scripts/load_stress_test.py --mode ws --ws-levels 1,2,4,8 \
  --skip-edge \
  --json-output backend/benchmarks/reports/load_stress/ws_only_clean_20261203.json \
  --markdown-output backend/benchmarks/reports/load_stress/ws_only_clean_20261203.md

.venv/bin/python backend/scripts/smoke_test.py --base http://127.0.0.1:8000
.venv/bin/python backend/scripts/ws_test.py --wav /tmp/opencode/ws_test_16k.wav --fast
.venv/bin/python -m pytest backend/tests -m security -q
npm run typecheck
```
