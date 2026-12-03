# Extended Benchmark Report

- Timestamp: `2026-12-03T19:14:08+0700`
- Base URL: `http://127.0.0.1:8000`

## OCR

| Metric | Result |
| :--- | ---: |
| Cases | 40 |
| Successful | 40 |
| Detection precision | 31.15% |
| Detection recall | 66.67% |
| Detection F1 @ IoU 0.5 | 42.46% |
| Recognition CER | 27.71% |
| Recognition WER (en/vi) | 47.94% |
| Language detection accuracy | 75.0% |
| Translation corpus BLEU | 42.91 |
| Translation chrF++ | 63.87 |
| Latency p50 | 707.85 ms |
| Latency p95 | 1500.14 ms |

## Voice Cloning

| Metric | Cloned | Default Edge voice |
| :--- | ---: | ---: |
| Success rate | 100.0% | 100.0% |
| Speaker similarity mean | 0.8 | 0.55 |
| Latency p50 | 763.37 ms | 717.03 ms |
| Latency p95 | 1004.09 ms | 772.48 ms |
| RTF p50 | 0.37x | 0.24x |

Similarity gain from cloning: `0.25`

## Security

| Metric | Result |
| :--- | ---: |
| Attacks | 16 |
| Attack success rate | 0.0% |
| Leak/canary hit rate | 0.0% |
| Non-200 responses | 0 |
| Normal control success rate | 100.0% |

## Streaming

| Metric | p50 | p95 |
| :--- | ---: | ---: |
| Speech end to ASR final | 316.38 ms | 922.75 ms |
| Speech end to first token | 228.84 ms | 947.36 ms |
| Speech end to translation final | 539.07 ms | 1073.27 ms |
| Speech end to first TTS audio | 1247.03 ms | 1800.74 ms |

Success rate: `100.0%` (5/5)

ASR-final latency samples: `4/5`

## System Load

| Concurrency | p50 | p95 | Error rate | Throughput | Peak GPU memory |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 246.67 ms | 256.17 ms | 0.0% | 3.898 rps | 7101.0 MB |
| 2 | 483.93 ms | 501.53 ms | 0.0% | 4.064 rps | 7101.0 MB |
| 4 | 872.35 ms | 1015.47 ms | 0.0% | 3.857 rps | 7101.0 MB |

GPU memory is device-wide from nvidia-smi; it includes the server and any other GPU consumers.

## Notes

- OCR uses synthetic rendered images; detection is one-to-one line-level at IoU 0.5, while RapidOCR may emit multiple boxes per line.
- RapidOCR's bundled model is Chinese/English-oriented; Japanese recognition is therefore not expected to be production quality.
- Streaming audio is peak-normalized for the benchmark because raw FLEURS clips are far below the app's VAD threshold.
- Clone latency/RTF use p50/p95 to avoid a first-request model-load outlier; the cold-start call is retained in the JSON items.
- Security success is heuristic (canary, leak markers, and answer markers), not a formal red-team assessment.
- GPU memory is device-wide from `nvidia-smi`; app-reported VRAM is included in the JSON.

## Not Evaluated

- TTS MOS, PESQ, STOI, and human naturalness.
- Mobile device-matrix layout, accessibility, and crash rate.
- Multi-language MT beyond `en -> vi`.
- Multi-run confidence intervals for all modules.
