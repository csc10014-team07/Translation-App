# Fast Benchmark Scorecard

> **Note:** Extended OCR, clone, security, streaming, system, and TTS round-trip
> results are now in `backend/benchmarks/reports/combined_scorecard.md`.

- **Date**: 2026-12-03T18:11:16+07:00
- **Commit**: `cc371e7`
- **Branch**: `fix/translation-prompt-guard`
- **GPU**: NVIDIA GeForce RTX 5060 Laptop GPU, 8151 MiB, driver 621.24, compute capability 12.0
- **Runtime**: Python 3.14.4, torch 2.15.0+cu132, CUDA available
- **Translation device**: CUDA, all layers offloaded (`n_gpu_layers=-1`)
- **Translation model**: `models/gemma/translategemma-4b-it.Q5_K_M.gguf` (2.7 GB)

## Scope

This is the shortened scorecard. It covers the existing MT, context, ASR, and TTS
benchmarks plus API/WebSocket/security smoke checks. Unmeasured metrics are
explicitly marked **NOT EVALUATED** and must not be reported as passing scores.

## Measured Results

| Area | Metric | Result | Sample size | Status |
| :--- | :--- | ---: | ---: | :--- |
| MT (`en -> vi`) | Corpus BLEU | 39.39 | 100 | PASS |
| MT (`en -> vi`) | Sentence BLEU | 36.53 | 100 | PASS |
| MT (`en -> vi`) | chrF++ | 61.23 | 100 | PASS |
| MT (`en -> vi`) | Mean latency | 554.2 ms | 100 | PASS |
| Context presets | Overall accuracy | 93.0% | 100 | PASS |
| Context presets | Formal | 95.0% | 20 | PASS |
| Context presets | Friendly | 90.0% | 20 | PASS |
| Context presets | IT | 90.0% | 20 | PASS |
| Context presets | Medical | 93.3% | 15 | PASS |
| Context presets | Travel | 93.3% | 15 | PASS |
| Context presets | General | 100.0% | 10 | PASS |
| ASR (PhoASR) | WER | 8.36% | 50 | PASS |
| ASR (PhoASR) | CER | 5.00% | 50 | PASS |
| ASR (PhoASR) | RTF | 0.095x | 50 | PASS |
| TTS (Edge-TTS, `vi`) | Synthesis success | 100.0% | 10 | PASS |
| TTS (Edge-TTS, `vi`) | Mean latency | 884.4 ms | 10 | PASS |
| TTS (Edge-TTS, `vi`) | RTF | 0.163x | 10 | PASS |

Note: ASR was reduced to 50 samples and TTS to 10 samples. The evaluation
loader therefore reports `meets_requirement=false` for those two modules even
though the scores completed successfully.

## Comparison With Existing Reports

| Metric | Existing GPU/default report | This run | Delta | Interpretation |
| :--- | ---: | ---: | ---: | :--- |
| MT corpus BLEU | 38.21 | 39.39 | +1.18 | Better |
| MT sentence BLEU | 35.84 | 36.53 | +0.69 | Better |
| MT chrF++ | 60.12 | 61.23 | +1.11 | Better |
| MT latency | 561.3 ms | 554.2 ms | -7.1 ms | Slightly faster |
| Context accuracy | 95.0% | 93.0% | -2.0 pp | Lower; compare with CPU report 93.0% |
| ASR WER | 8.91% | 8.36% | -0.55 pp | Better |
| ASR CER | 5.70% | 5.00% | -0.70 pp | Better |
| ASR RTF | 0.107x | 0.095x | -0.012x | Faster |
| TTS success | 85.0% | 100.0% | +15.0 pp | Not directly comparable (10 vs 100 samples) |
| TTS latency | 11533.5 ms | 884.4 ms | -10649.1 ms | Not directly comparable; network and sample count differ |
| TTS RTF | 1.867x | 0.163x | -1.704x | Not directly comparable |

## API, Streaming, and Static Checks

| Check | Result |
| :--- | :--- |
| `smoke_test.py` | 12/12 passed |
| `ws_test.py` | 8/8 checks passed; ASR, translation, and TTS events observed |
| Security tests | 5 passed, 122 deselected (`-m security`) |
| Mobile TypeScript check | `tsc --noEmit` clean |
| Translation auth/fallback | Local `translategemma-4b`, no online fallback observed |
| Current app VRAM metric after workload | 1720.0 MB used, 922.9 MB allocated (app-reported; not a peak measurement) |

## NOT EVALUATED

These metrics were skipped to shorten runtime. They are **not** passes:

- MT for the other 10 target languages and `vi -> en` app-default direction.
- MT semantic/COMET/TER scores; only BLEU/chrF++ were measured.
- Context semantic compliance; only keyword compliance was measured.
- ASR streaming/partial WER, silence false-positive rate, VAD boundary accuracy.
- TTS round-trip WER/CER (explicitly disabled with `--no-tts-round-trip`).
- TTS MOS, PESQ, STOI, naturalness, and human listening tests.
- Voice cloning speaker similarity, EER, clone WER/CER, latency, and RTF.
- OCR text-recognition CER/WER, detection precision/recall/F1/IoU, language
  detection, translation quality, and latency.
- Streaming time-to-first-token, first-TTS-audio latency, end-to-end latency,
  and dropped/error rate distribution.
- Security attack-success rate and raw-answer leakage rate; only test pass/fail
  was checked.
- Peak VRAM under load, concurrency throughput, OOM rate, and thermal behavior.
- Mobile device matrix, layout/font-scale checks, accessibility, and crash rate.
- Multi-run variance, p50/p95 latency, and confidence intervals.

## Artifacts

- `mt.md` / `mt.json`
- `context.md` / `context.json`
- `asr.md` / `asr.json`
- `tts.md` / `tts.json`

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

.venv/bin/python backend/scripts/smoke_test.py --base http://127.0.0.1:8000
.venv/bin/python backend/scripts/ws_test.py --wav /tmp/opencode/ws_test_16k.wav --fast
.venv/bin/python -m pytest backend/tests -m security -q
npm run typecheck
```
