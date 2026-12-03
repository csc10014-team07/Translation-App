# Load and Stress Test Report

- Timestamp: `2026-12-03T20:45:02+0700`
- Base URL: `http://127.0.0.1:8000`
- Server PID: `25428`

## Preflight

| Metric | Value |
| :--- | ---: |
| Health | ok |
| Device | cuda |
| App VRAM used | 1014.0 MB |
| App VRAM allocated | 922.9 MB |
| GPU memory used / total | 6013.0 / 8151.0 MB |
| GPU temperature | 49.3 C |
| Host memory used | 15.8% |
| Server RSS | 1703.48 MB |

## Warm-up

| Endpoint | Successful | Attempts | Last latency |
| :--- | ---: | ---: | ---: |
| translate | 2 | 2 | 214.82 ms |
| asr | 1 | 1 | 3319.1 ms |
| ocr | 1 | 1 | 1209.79 ms |
| pocket_tts | 1 | 1 | 4440.76 ms |
| edge_tts | 1 | 1 | 1480.04 ms |

## WebSocket Streaming

| Sessions | Success | Wall | ASR final p50/p95 | First token p50/p95 | Translation final p50/p95 | First TTS p50/p95 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 100.0% | 9.102 s | 350.36 ms / 350.36 ms | N/A / N/A | 631.03 ms / 631.03 ms | 1624.6 ms / 1624.6 ms |
| 2 | 100.0% | 8.843 s | 283.57 ms / 400.59 ms | 187.51 ms / 187.51 ms | 509.2 ms / 651.0 ms | 1312.72 ms / 1469.28 ms |
| 4 | 100.0% | 12.915 s | 3710.23 ms / 4374.56 ms | 3579.18 ms / 3924.76 ms | 4157.99 ms / 4682.64 ms | 4961.94 ms / 5475.37 ms |
| 8 | 100.0% | 18.822 s | 7203.32 ms / 9571.08 ms | 6887.42 ms / 9341.7 ms | 7662.07 ms / 9911.56 ms | 8409.58 ms / 10651.88 ms |

## Recovery

| Metric | Value |
| :--- | ---: |
| Health OK after test | True |
| Translation OK after test | True |
| Translation latency | 269.56 ms |

## Resource Peaks

| Workload | Conc | GPU util max | GPU memory max | GPU temp max | Host RAM max | RSS max | App VRAM max |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |

## Notes

- Success requires HTTP 200 plus expected non-empty response fields; TTS also checks the requested engine.
- Edge TTS is an external network dependency and is reported separately.
- GPU memory is device-wide from `nvidia-smi`; app VRAM is from `/health`.
- The backend uses one uvicorn worker and per-model inference locks, so concurrency mostly queues work.
- P95/P99 for low sample counts are indicative only.

## Limitations

- Local single-host test; no WAN/network latency simulation.
- No mobile client, TLS termination, or Tailscale Funnel in the path.
- No long soak/thermal endurance run was performed by default.
- Edge TTS results depend on external network conditions.
