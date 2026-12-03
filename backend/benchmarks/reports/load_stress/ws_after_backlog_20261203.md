# Load and Stress Test Report

- Timestamp: `2026-12-03T20:32:01+0700`
- Base URL: `http://127.0.0.1:8000`
- Server PID: `464`

## Preflight

| Metric | Value |
| :--- | ---: |
| Health | ok |
| Device | cuda |
| App VRAM used | 1732.0 MB |
| App VRAM allocated | 1483.0 MB |
| GPU memory used / total | 7853.0 / 8151.0 MB |
| GPU temperature | 56.6 C |
| Host memory used | 51.5% |
| Server RSS | 7421.21 MB |

## Warm-up

| Endpoint | Successful | Attempts | Last latency |
| :--- | ---: | ---: | ---: |
| translate | 2 | 2 | 24784.12 ms |
| asr | 0 | 1 | 120107.34 ms |
| ocr | 1 | 1 | 11917.67 ms |
| pocket_tts | 1 | 1 | 1293.85 ms |
| edge_tts | 1 | 1 | 797.66 ms |

## WebSocket Streaming

| Sessions | Success | Wall | ASR final p50/p95 | First token p50/p95 | Translation final p50/p95 | First TTS p50/p95 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.0% | 38.29 s | N/A / N/A | N/A / N/A | N/A / N/A | N/A / N/A |
| 2 | 0.0% | 38.163 s | N/A / N/A | N/A / N/A | N/A / N/A | N/A / N/A |
| 4 | 0.0% | 38.186 s | N/A / N/A | N/A / N/A | N/A / N/A | N/A / N/A |
| 8 | 0.0% | 38.684 s | N/A / N/A | N/A / N/A | N/A / N/A | N/A / N/A |

## Recovery

| Metric | Value |
| :--- | ---: |
| Health OK after test | True |
| Translation OK after test | True |
| Translation latency | 42637.86 ms |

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
