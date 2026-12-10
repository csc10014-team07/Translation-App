#!/usr/bin/env python3
"""HTTP and WebSocket load/stress tests for the Translation-App backend."""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import random
import statistics
import subprocess
import time
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import psutil
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
ROOT_DIR = BACKEND_DIR.parent
CACHE_DIR = BACKEND_DIR / "benchmarks" / "cache"
REPORT_DIR = BACKEND_DIR / "benchmarks" / "reports" / "load_stress"
LATIN_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
REFERENCE_AUDIO = ROOT_DIR / "voice" / "clone_eval_user" / "reference.wav"

LOAD_LEVELS = [1, 2, 4, 8]
ASR_LEVELS = [1, 2, 4]
OCR_LEVELS = [1, 2, 4]
POCKET_TTS_LEVELS = [1, 2, 4]
EDGE_TTS_LEVELS = [1, 2]
MIXED_LEVELS = [4, 8]
STRESS_LEVELS = [8, 16, 32, 64]
WS_LEVELS = [2, 4, 8]

LOAD_DURATION_S = 45.0
EDGE_DURATION_S = 30.0
MIXED_DURATION_S = 60.0
STRESS_DURATION_S = 60.0
REQUEST_TIMEOUT_S = 120.0
RESOURCE_INTERVAL_S = 1.0

POCKET_TEXTS = [
    "The quick brown fox jumps over the lazy dog.",
    "Please confirm the meeting time tomorrow morning.",
    "The weather is beautiful today.",
    "I would like to book a table for two.",
    "Thank you for your help and support.",
]

FALLBACK_VI_TEXTS = [
    "Hôm nay trời đẹp và mọi người đang đi dạo trong công viên.",
    "Cuộc họp bắt đầu lúc tám giờ sáng tại phòng họp tầng hai.",
    "Tôi muốn đặt một bàn cho hai người vào tối nay.",
    "Vui lòng giữ lại hóa đơn để đổi hàng trong vòng bảy ngày.",
    "Tàu khởi hành lúc chín giờ và đến nơi sau hai tiếng.",
    "Cảm ơn bạn đã giúp đỡ và hỗ trợ trong tuần qua.",
    "Thời tiết ngày mai có thể mưa nhẹ vào buổi chiều.",
    "Cửa hàng mở cửa từ bảy giờ sáng đến chín giờ tối.",
    "Chúng tôi cần thêm thời gian để kiểm tra tài liệu này.",
    "Đây là cách rất quan trọng để phân biệt hai loại tín hiệu.",
]

CJK_FONT = CACHE_DIR / "fonts" / "NotoSansCJKsc-Regular.otf"
CJK_FONT_URL = (
    "https://raw.githubusercontent.com/notofonts/noto-cjk/main/"
    "Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf"
)


@dataclass
class RequestResult:
    status: int
    latency_ms: float
    ok: bool
    error: str | None = None
    timed_out: bool = False


@dataclass
class AbortState:
    event: asyncio.Event = field(default_factory=asyncio.Event)
    reasons: list[str] = field(default_factory=list)

    def trigger(self, reason: str) -> None:
        if not self.event.is_set():
            self.reasons.append(reason)
            self.event.set()


@dataclass
class Assets:
    translate_texts: list[str]
    asr_samples: list[dict[str, Any]]
    ocr_images: list[dict[str, Any]]
    edge_texts: list[str]
    reference_bytes: bytes
    ws_clips: list[dict[str, Any]]


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "count": 0,
            "mean": None,
            "p50": None,
            "p95": None,
            "p99": None,
            "min": None,
            "max": None,
        }
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 2),
        "p50": round(_percentile(values, 50) or 0.0, 2),
        "p95": round(_percentile(values, 95) or 0.0, 2),
        "p99": round(_percentile(values, 99) or 0.0, 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
    }


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator * 100.0, 2) if denominator else 0.0


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _gpu_stats() -> dict[str, float | None]:
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        ).strip()
        parts = [part.strip() for part in output.splitlines()[0].split(",")]
        return {
            "utilization_percent": float(parts[0]),
            "memory_used_mb": float(parts[1]),
            "memory_total_mb": float(parts[2]),
            "temperature_c": float(parts[3]),
            "power_w": float(parts[4]) if parts[4] not in {"N/A", "[N/A]"} else None,
        }
    except Exception:
        return {
            "utilization_percent": None,
            "memory_used_mb": None,
            "memory_total_mb": None,
            "temperature_c": None,
            "power_w": None,
        }


def _find_server_pid(port: int) -> int | None:
    for process in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmdline = process.info.get("cmdline") or []
            text = " ".join(cmdline)
            if "uvicorn" in text and "app.main:app" in text and f"--port {port}" in text:
                return int(process.info["pid"])
        except (psutil.Error, TypeError, ValueError):
            continue
    return None


def _host_stats(process: psutil.Process | None) -> dict[str, Any]:
    memory = psutil.virtual_memory()
    result: dict[str, Any] = {
        "host_memory_percent": round(memory.percent, 2),
        "host_memory_used_mb": round((memory.total - memory.available) / 1024**2, 2),
        "process_cpu_percent": None,
        "process_rss_mb": None,
        "process_threads": None,
    }
    if process is not None:
        try:
            with process.oneshot():
                result["process_cpu_percent"] = round(process.cpu_percent(interval=None), 2)
                result["process_rss_mb"] = round(process.memory_info().rss / 1024**2, 2)
                result["process_threads"] = process.num_threads()
        except psutil.Error:
            pass
    return result


def _resolve_cjk_font() -> Path | None:
    if CJK_FONT.exists():
        return CJK_FONT
    try:
        CJK_FONT.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(
            CJK_FONT_URL,
            headers={"User-Agent": "TranslationAppLoadStress/1.0"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            CJK_FONT.write_bytes(response.read())
        return CJK_FONT
    except Exception:
        return None


def _load_translation_texts() -> list[str]:
    path = CACHE_DIR / "fleurs_vi_vn_test.json"
    if path.exists():
        try:
            rows = _read_json(path)
            texts = []
            for row in rows:
                text = str(row.get("text") or "").strip()
                if 30 <= len(text) <= 220 and text not in texts:
                    texts.append(text)
                if len(texts) >= 10:
                    return texts
        except Exception:
            pass
    return FALLBACK_VI_TEXTS


def _load_asr_samples() -> list[dict[str, Any]]:
    path = CACHE_DIR / "fleurs_vi_vn_asr" / "metadata.json"
    if not path.exists():
        raise FileNotFoundError(f"Missing ASR cache metadata: {path}")
    rows = _read_json(path)
    selected = []
    for row in rows:
        duration = float(row.get("duration_s", 0.0))
        audio_path = Path(row.get("audio_path") or "")
        if 5.0 <= duration <= 20.0 and audio_path.exists():
            selected.append(
                {
                    "id": row.get("id"),
                    "name": audio_path.name,
                    "path": audio_path,
                    "duration_s": duration,
                    "bytes": audio_path.read_bytes(),
                }
            )
        if len(selected) >= 5:
            return selected
    raise RuntimeError("Not enough 5-20s FLEURS ASR samples in cache.")


def _load_ocr_images() -> list[dict[str, Any]]:
    image_dir = CACHE_DIR / "ocr_benchmark_images"
    preferred = [
        image_dir / "en_000.png",
        image_dir / "en_001.png",
        image_dir / "en_002.png",
        image_dir / "en_translation_000.png",
        image_dir / "en_translation_001.png",
    ]
    images = []
    for path in preferred:
        if path.exists():
            images.append({"name": path.name, "bytes": path.read_bytes()})
    if len(images) < 3:
        for path in sorted(image_dir.glob("*.png")):
            if path.name not in {item["name"] for item in images}:
                images.append({"name": path.name, "bytes": path.read_bytes()})
            if len(images) >= 5:
                break
    if not images:
        raise RuntimeError(f"No OCR benchmark images found in {image_dir}.")
    return images


def _load_reference_bytes() -> bytes:
    data, sample_rate = sf.read(str(REFERENCE_AUDIO), dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    target_duration = max(3.3, len(data) / sample_rate)
    padded_length = int(round(target_duration * sample_rate))
    padded = np.zeros(padded_length, dtype=np.float32)
    padded[: min(len(data), padded_length)] = data[:padded_length]
    buffer = io.BytesIO()
    sf.write(buffer, padded, sample_rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def _load_ws_clips() -> list[dict[str, Any]]:
    path = CACHE_DIR / "fleurs_vi_vn_asr" / "metadata.json"
    rows = _read_json(path)
    clips = []
    for row in rows:
        duration = float(row.get("duration_s", 0.0))
        audio_path = Path(row.get("audio_path") or "")
        if 2.0 <= duration <= 8.0 and audio_path.exists():
            data, sample_rate = sf.read(str(audio_path), dtype="float32")
            if data.ndim > 1:
                data = data.mean(axis=1)
            if sample_rate != 16000:
                import librosa

                data = librosa.resample(data, orig_sr=sample_rate, target_sr=16000)
            data = np.asarray(data, dtype=np.float32)
            peak = float(np.max(np.abs(data))) if data.size else 0.0
            if peak > 0:
                data = data / peak * 0.9
            pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype(np.int16)
            clips.append({"id": row.get("id"), "pcm": pcm, "duration_s": len(data) / 16000})
        if len(clips) >= 5:
            return clips
    if not clips:
        raise RuntimeError("No 2-8s FLEURS clips available for WebSocket testing.")
    return clips


def load_assets() -> Assets:
    _resolve_cjk_font()
    return Assets(
        translate_texts=_load_translation_texts(),
        asr_samples=_load_asr_samples(),
        ocr_images=_load_ocr_images(),
        edge_texts=_load_translation_texts()[:5],
        reference_bytes=_load_reference_bytes(),
        ws_clips=_load_ws_clips(),
    )


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 2)


async def _measure(
    call: Callable[[], Awaitable[httpx.Response]],
    validate: Callable[[dict[str, Any]], bool],
) -> RequestResult:
    started = time.perf_counter()
    try:
        response = await call()
    except httpx.TimeoutException as exc:
        return RequestResult(
            status=0,
            latency_ms=_elapsed_ms(started),
            ok=False,
            error=f"timeout: {exc.__class__.__name__}",
            timed_out=True,
        )
    except Exception as exc:
        return RequestResult(
            status=0,
            latency_ms=_elapsed_ms(started),
            ok=False,
            error=f"{exc.__class__.__name__}: {exc}",
        )
    elapsed = _elapsed_ms(started)
    if response.status_code != 200:
        return RequestResult(
            status=response.status_code,
            latency_ms=elapsed,
            ok=False,
            error=response.text[:400],
        )
    try:
        body = response.json()
    except Exception as exc:
        return RequestResult(
            status=response.status_code,
            latency_ms=elapsed,
            ok=False,
            error=f"invalid json: {exc}",
        )
    try:
        valid = validate(body)
    except Exception as exc:
        return RequestResult(
            status=response.status_code,
            latency_ms=elapsed,
            ok=False,
            error=f"validation error: {exc}",
        )
    return RequestResult(
        status=response.status_code,
        latency_ms=elapsed,
        ok=valid,
        error=None if valid else "response validation failed",
    )


async def _translate_request(
    client: httpx.AsyncClient,
    assets: Assets,
    worker: int,
    sequence: int,
) -> RequestResult:
    text = assets.translate_texts[(worker + sequence) % len(assets.translate_texts)]
    return await _measure(
        lambda: client.post(
            "/api/translate",
            json={
                "text": text,
                "source_language": "vi",
                "target_language": "English",
            },
        ),
        lambda body: bool(str(body.get("translated_text") or "").strip()),
    )


async def _asr_request(
    client: httpx.AsyncClient,
    assets: Assets,
    worker: int,
    sequence: int,
) -> RequestResult:
    sample = assets.asr_samples[(worker + sequence) % len(assets.asr_samples)]
    return await _measure(
        lambda: client.post(
            "/api/asr",
            files={"audio": (sample["name"], sample["bytes"], "audio/wav")},
        ),
        lambda body: bool(str(body.get("text") or "").strip()),
    )


async def _ocr_request(
    client: httpx.AsyncClient,
    assets: Assets,
    worker: int,
    sequence: int,
) -> RequestResult:
    image = assets.ocr_images[(worker + sequence) % len(assets.ocr_images)]
    return await _measure(
        lambda: client.post(
            "/api/ocr",
            files={"image": (image["name"], image["bytes"], "image/png")},
            data={
                "source_language": "en",
                "target_language": "vi",
                "context_preset": "General",
                # Stress predicate below requires translated_text: opt in.
                "include_translation": "true",
            },
        ),
        lambda body: bool(str(body.get("extracted_text") or "").strip())
        and bool(str(body.get("translated_text") or "").strip()),
    )


async def _pocket_tts_request(
    client: httpx.AsyncClient,
    assets: Assets,
    worker: int,
    sequence: int,
) -> RequestResult:
    text = POCKET_TEXTS[(worker + sequence) % len(POCKET_TEXTS)]
    return await _measure(
        lambda: client.post(
            "/api/tts",
            data={"text": text, "language": "en"},
            files={"reference_audio": ("reference.wav", assets.reference_bytes, "audio/wav")},
        ),
        lambda body: bool(body.get("audio_base64"))
        and body.get("engine") == "pocket_tts"
        and bool(body.get("voice_cloned")),
    )


async def _edge_tts_request(
    client: httpx.AsyncClient,
    assets: Assets,
    worker: int,
    sequence: int,
) -> RequestResult:
    text = assets.edge_texts[(worker + sequence) % len(assets.edge_texts)]
    return await _measure(
        lambda: client.post("/api/tts", data={"text": text, "language": "vi"}),
        lambda body: bool(body.get("audio_base64")) and body.get("engine") == "edge_tts",
    )


async def _mixed_request(
    client: httpx.AsyncClient,
    assets: Assets,
    worker: int,
    sequence: int,
) -> RequestResult:
    rng = random.Random((worker << 16) + sequence + 17)
    choice = rng.choices(
        ["translate", "asr", "ocr", "pocket_tts"],
        weights=[70, 15, 10, 5],
        k=1,
    )[0]
    if choice == "translate":
        return await _translate_request(client, assets, worker, sequence)
    if choice == "asr":
        return await _asr_request(client, assets, worker, sequence)
    if choice == "ocr":
        return await _ocr_request(client, assets, worker, sequence)
    return await _pocket_tts_request(client, assets, worker, sequence)


async def _fetch_metrics(client: httpx.AsyncClient) -> dict[str, Any]:
    try:
        response = await client.get("/api/metrics", timeout=5.0)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        return {"error": f"{exc.__class__.__name__}: {exc}"}


def _warm_counts(metrics: dict[str, Any]) -> dict[str, int]:
    warm = metrics.get("latency_metrics", {}).get("warm_inferences", {})
    return {
        model: int(values.get("count", 0))
        for model, values in warm.items()
        if isinstance(values, dict)
    }


def _metrics_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, int]:
    before_counts = _warm_counts(before)
    after_counts = _warm_counts(after)
    return {
        model: after_counts.get(model, 0) - before_counts.get(model, 0)
        for model in sorted(set(before_counts) | set(after_counts))
    }


async def _resource_monitor(
    base_url: str,
    process: psutil.Process | None,
    stop_event: asyncio.Event,
    abort_state: AbortState,
    samples: list[dict[str, Any]],
) -> None:
    if process is not None:
        try:
            process.cpu_percent(interval=None)
        except psutil.Error:
            process = None
    health_failures = 0
    async with httpx.AsyncClient(base_url=base_url, timeout=3.0) as client:
        while not stop_event.is_set():
            gpu = await asyncio.to_thread(_gpu_stats)
            host = _host_stats(process)
            health_ok = False
            health_body: dict[str, Any] = {}
            try:
                response = await client.get("/health")
                health_ok = response.status_code == 200 and response.json().get("status") == "ok"
                if health_ok:
                    health_body = response.json()
            except Exception:
                health_ok = False

            if health_ok:
                health_failures = 0
            else:
                health_failures += 1
                if health_failures >= 3:
                    abort_state.trigger("health endpoint failed 3 consecutive times")

            gpu_memory_used = gpu.get("memory_used_mb")
            gpu_memory_total = gpu.get("memory_total_mb")
            gpu_temp = gpu.get("temperature_c")
            if (
                gpu_memory_used is not None
                and gpu_memory_total is not None
                and gpu_memory_total > 0
                and gpu_memory_used / gpu_memory_total >= 0.95
            ):
                abort_state.trigger("GPU memory usage reached 95%")
            if gpu_temp is not None and gpu_temp >= 85.0:
                abort_state.trigger("GPU temperature reached 85C")
            if host.get("host_memory_percent") is not None and host["host_memory_percent"] >= 90.0:
                abort_state.trigger("host memory usage reached 90%")

            samples.append(
                {
                    "ts": round(time.time(), 3),
                    "gpu": gpu,
                    "host": host,
                    "health_ok": health_ok,
                    "app_vram_mb": (
                        health_body.get("vram", {}).get("used_mb") if health_ok else None
                    ),
                }
            )
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=RESOURCE_INTERVAL_S)
            except asyncio.TimeoutError:
                pass


def _summarize_resources(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {"samples": 0}
    gpu_util = [
        float(sample["gpu"]["utilization_percent"])
        for sample in samples
        if sample["gpu"].get("utilization_percent") is not None
    ]
    gpu_mem = [
        float(sample["gpu"]["memory_used_mb"])
        for sample in samples
        if sample["gpu"].get("memory_used_mb") is not None
    ]
    gpu_temp = [
        float(sample["gpu"]["temperature_c"])
        for sample in samples
        if sample["gpu"].get("temperature_c") is not None
    ]
    host_mem = [
        float(sample["host"]["host_memory_percent"])
        for sample in samples
        if sample["host"].get("host_memory_percent") is not None
    ]
    cpu = [
        float(sample["host"]["process_cpu_percent"])
        for sample in samples
        if sample["host"].get("process_cpu_percent") is not None
    ]
    rss = [
        float(sample["host"]["process_rss_mb"])
        for sample in samples
        if sample["host"].get("process_rss_mb") is not None
    ]
    app_vram = [
        float(sample["app_vram_mb"])
        for sample in samples
        if sample.get("app_vram_mb") is not None
    ]
    return {
        "samples": len(samples),
        "health_failures": sum(1 for sample in samples if not sample["health_ok"]),
        "gpu_utilization_percent": {
            "mean": round(statistics.fmean(gpu_util), 2) if gpu_util else None,
            "max": round(max(gpu_util), 2) if gpu_util else None,
        },
        "gpu_memory_used_mb": {
            "mean": round(statistics.fmean(gpu_mem), 2) if gpu_mem else None,
            "max": round(max(gpu_mem), 2) if gpu_mem else None,
        },
        "gpu_temperature_c": {
            "mean": round(statistics.fmean(gpu_temp), 2) if gpu_temp else None,
            "max": round(max(gpu_temp), 2) if gpu_temp else None,
        },
        "host_memory_percent": {
            "mean": round(statistics.fmean(host_mem), 2) if host_mem else None,
            "max": round(max(host_mem), 2) if host_mem else None,
        },
        "process_cpu_percent": {
            "mean": round(statistics.fmean(cpu), 2) if cpu else None,
            "max": round(max(cpu), 2) if cpu else None,
        },
        "process_rss_mb": {
            "mean": round(statistics.fmean(rss), 2) if rss else None,
            "max": round(max(rss), 2) if rss else None,
        },
        "app_vram_used_mb": {
            "mean": round(statistics.fmean(app_vram), 2) if app_vram else None,
            "max": round(max(app_vram), 2) if app_vram else None,
        },
    }


async def _closed_loop(
    client: httpx.AsyncClient,
    request_fn: Callable[[httpx.AsyncClient, int, int], Awaitable[RequestResult]],
    concurrency: int,
    duration_s: float,
    abort_state: AbortState,
) -> tuple[list[RequestResult], float]:
    stop_at = time.perf_counter() + duration_s
    results: list[RequestResult] = []

    async def worker(worker_id: int) -> None:
        sequence = 0
        while time.perf_counter() < stop_at and not abort_state.event.is_set():
            result = await request_fn(client, worker_id, sequence)
            results.append(result)
            sequence += 1

    started = time.perf_counter()
    await asyncio.gather(*(worker(index) for index in range(concurrency)))
    return results, round(time.perf_counter() - started, 3)


def _summarize_results(
    name: str,
    concurrency: int,
    duration_s: float,
    results: list[RequestResult],
    wall_s: float,
    abort_state: AbortState,
    resources: dict[str, Any],
    before_metrics: dict[str, Any],
    after_metrics: dict[str, Any],
) -> dict[str, Any]:
    successful = [result for result in results if result.ok]
    errors = [result for result in results if not result.ok]
    timeouts = [result for result in results if result.timed_out]
    status_counts: dict[str, int] = {}
    for result in results:
        key = str(result.status)
        status_counts[key] = status_counts.get(key, 0) + 1
    error_samples = []
    seen_errors: set[str] = set()
    for result in errors:
        message = result.error or f"status={result.status}"
        if message in seen_errors:
            continue
        seen_errors.add(message)
        error_samples.append(message[:300])
        if len(error_samples) >= 5:
            break
    return {
        "name": name,
        "concurrency": concurrency,
        "duration_s": duration_s,
        "wall_s": wall_s,
        "requests": len(results),
        "successful": len(successful),
        "success_rate_percent": _rate(len(successful), len(results)),
        "errors": len(errors),
        "error_rate_percent": _rate(len(errors), len(results)),
        "timeouts": len(timeouts),
        "timeout_rate_percent": _rate(len(timeouts), len(results)),
        "status_counts": dict(sorted(status_counts.items())),
        "latency_ms": _summary([result.latency_ms for result in successful]),
        "all_latency_ms": _summary([result.latency_ms for result in results]),
        "throughput_rps": round(len(results) / wall_s, 3) if wall_s > 0 else 0.0,
        "aborted": abort_state.event.is_set(),
        "abort_reasons": abort_state.reasons.copy(),
        "error_samples": error_samples,
        "resources": resources,
        "metrics_delta": _metrics_delta(before_metrics, after_metrics),
        "metrics_before_error": before_metrics.get("error"),
        "metrics_after_error": after_metrics.get("error"),
    }


async def run_scenario(
    base_url: str,
    name: str,
    request_fn: Callable[[httpx.AsyncClient, int, int], Awaitable[RequestResult]],
    concurrency: int,
    duration_s: float,
    process: psutil.Process | None,
    request_timeout: float,
) -> dict[str, Any]:
    print(
        f"  {name}: concurrency={concurrency} duration={duration_s:.0f}s",
        flush=True,
    )
    abort_state = AbortState()
    resource_samples: list[dict[str, Any]] = []
    monitor_stop = asyncio.Event()
    limits = httpx.Limits(
        max_connections=max(concurrency + 16, 32),
        max_keepalive_connections=max(concurrency + 16, 32),
    )
    timeout = httpx.Timeout(
        connect=10.0,
        read=request_timeout,
        write=60.0,
        pool=10.0,
    )
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout, limits=limits) as client:
        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as metrics_client:
            before_metrics = await _fetch_metrics(metrics_client)
        monitor_task = asyncio.create_task(
            _resource_monitor(
                base_url=base_url,
                process=process,
                stop_event=monitor_stop,
                abort_state=abort_state,
                samples=resource_samples,
            )
        )
        try:
            results, wall_s = await _closed_loop(
                client=client,
                request_fn=lambda http_client, worker, sequence: request_fn(
                    http_client,
                    worker,
                    sequence,
                ),
                concurrency=concurrency,
                duration_s=duration_s,
                abort_state=abort_state,
            )
        finally:
            monitor_stop.set()
            await monitor_task
        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as metrics_client:
            after_metrics = await _fetch_metrics(metrics_client)
    summary = _summarize_results(
        name=name,
        concurrency=concurrency,
        duration_s=duration_s,
        results=results,
        wall_s=wall_s,
        abort_state=abort_state,
        resources=_summarize_resources(resource_samples),
        before_metrics=before_metrics,
        after_metrics=after_metrics,
    )
    print(
        f"    requests={summary['requests']} success={summary['success_rate_percent']}% "
        f"p50={summary['latency_ms']['p50']}ms p95={summary['latency_ms']['p95']}ms "
        f"errors={summary['error_rate_percent']}% rps={summary['throughput_rps']}",
        flush=True,
    )
    if summary["aborted"]:
        print(f"    ABORTED: {'; '.join(summary['abort_reasons'])}", flush=True)
    return summary


async def _stream_session(
    base_url: str,
    pcm: np.ndarray,
    timeout_s: float,
) -> dict[str, Any]:
    import websockets

    ws_url = base_url.replace("http://", "ws://").replace("https://", "wss://") + "/ws/stream"
    payload = pcm.tobytes()
    chunk_bytes = 3200
    events: list[dict[str, Any]] = []
    started = time.perf_counter()
    speech_end = 0.0
    timed_out = False
    error: str | None = None
    try:
        async with websockets.connect(
            ws_url,
            max_size=64 * 1024 * 1024,
            open_timeout=15,
            close_timeout=15,
        ) as websocket:
            await websocket.send(
                json.dumps(
                    {
                        "action": "start",
                        "source_lang": "vi",
                        "target_lang": "en",
                        "context_preset": "",
                        "custom_context": "",
                        "clone_voice": False,
                    }
                )
            )

            async def receiver() -> None:
                nonlocal timed_out
                try:
                    while True:
                        raw = await asyncio.wait_for(websocket.recv(), timeout=180.0)
                        if isinstance(raw, bytes):
                            continue
                        message = json.loads(raw)
                        kind = str(message.get("type") or message.get("event") or "?")
                        events.append(
                            {"type": kind, "time": time.perf_counter(), "message": message}
                        )
                        if kind == "stopped":
                            return
                except asyncio.TimeoutError:
                    timed_out = True

            receiver_task = asyncio.create_task(receiver())
            for offset in range(0, len(payload), chunk_bytes):
                await websocket.send(payload[offset : offset + chunk_bytes])
                await asyncio.sleep(0.1)
            speech_end = time.perf_counter()
            silence = b"\x00\x00" * int(16000 * 0.8)
            for offset in range(0, len(silence), chunk_bytes):
                await websocket.send(silence[offset : offset + chunk_bytes])
                await asyncio.sleep(0.1)
            await websocket.send(json.dumps({"action": "stop"}))
            try:
                await asyncio.wait_for(receiver_task, timeout=timeout_s)
            except asyncio.TimeoutError:
                timed_out = True
                receiver_task.cancel()
    except Exception as exc:
        error = f"{exc.__class__.__name__}: {exc}"

    def first_after_speech_end(kind: str) -> float | None:
        for event in events:
            if event["type"] == kind and event["time"] >= speech_end:
                return event["time"]
        return None

    asr_time = first_after_speech_end("asr_final")
    delta_time = first_after_speech_end("trans_delta")
    trans_time = first_after_speech_end("trans_final")
    tts_time = first_after_speech_end("tts_audio")
    asr_segments = sum(1 for event in events if event["type"] == "asr_final")
    error_events = sum(1 for event in events if event["type"] == "error")
    return {
        "wall_ms": _elapsed_ms(started),
        "speech_end_to_asr_final_ms": (
            round((asr_time - speech_end) * 1000.0, 2) if asr_time else None
        ),
        "speech_end_to_first_delta_ms": (
            round((delta_time - speech_end) * 1000.0, 2) if delta_time else None
        ),
        "speech_end_to_trans_final_ms": (
            round((trans_time - speech_end) * 1000.0, 2) if trans_time else None
        ),
        "speech_end_to_first_tts_ms": (
            round((tts_time - speech_end) * 1000.0, 2) if tts_time else None
        ),
        "asr_final_seen": asr_segments > 0,
        "asr_final_after_speech_end": asr_time is not None,
        "translation_seen": trans_time is not None,
        "tts_seen": tts_time is not None,
        "asr_segments": asr_segments,
        "error_events": error_events,
        "timed_out": timed_out,
        "error": error,
        "success": asr_segments > 0 and trans_time is not None and tts_time is not None,
    }


async def run_ws_level(
    base_url: str,
    level: int,
    assets: Assets,
    timeout_s: float,
) -> dict[str, Any]:
    print(f"  websocket: sessions={level}", flush=True)
    started = time.perf_counter()
    tasks = [
        _stream_session(
            base_url,
            assets.ws_clips[index % len(assets.ws_clips)]["pcm"],
            timeout_s,
        )
        for index in range(level)
    ]
    records = await asyncio.gather(*tasks)
    wall_s = round(time.perf_counter() - started, 3)
    successful = [record for record in records if record["success"]]
    latency_keys = [
        "speech_end_to_asr_final_ms",
        "speech_end_to_first_delta_ms",
        "speech_end_to_trans_final_ms",
        "speech_end_to_first_tts_ms",
    ]
    print(
        f"    sessions={len(records)} success={_rate(len(successful), len(records))}% "
        f"wall={wall_s}s",
        flush=True,
    )
    return {
        "sessions": len(records),
        "successful": len(successful),
        "success_rate_percent": _rate(len(successful), len(records)),
        "wall_s": wall_s,
        "latency": {
            key: _summary(
                [record[key] for record in successful if record.get(key) is not None]
            )
            for key in latency_keys
        },
        "error_events": sum(int(record["error_events"]) for record in records),
        "timeouts": sum(1 for record in records if record["timed_out"]),
        "records": records,
    }


def _create_boundary_assets() -> dict[str, Any]:
    import tempfile

    directory = Path(tempfile.mkdtemp(prefix="translation_load_stress_"))
    asr_rows = _read_json(CACHE_DIR / "fleurs_vi_vn_asr" / "metadata.json")
    longest = max(asr_rows, key=lambda row: float(row.get("duration_s", 0.0)))
    data, sample_rate = sf.read(longest["audio_path"], dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    target_samples = int(29.5 * sample_rate)
    repeats = int(math.ceil(target_samples / len(data)))
    long_audio = np.tile(data, repeats)[:target_samples]
    long_audio_path = directory / "near_30s.wav"
    sf.write(long_audio_path, long_audio, sample_rate, subtype="PCM_16")

    rng = np.random.default_rng(42)
    pixels = rng.integers(0, 256, (1500, 1500, 3), dtype=np.uint8)
    image = Image.fromarray(pixels, mode="RGB")
    draw = ImageDraw.Draw(image)
    font = (
        ImageFont.truetype(str(LATIN_FONT), 84)
        if LATIN_FONT.exists()
        else ImageFont.load_default()
    )
    draw.text((80, 80), "Load test boundary image", font=font, fill=(255, 255, 255))
    large_image_path = directory / "large_ocr.png"
    image.save(large_image_path, optimize=False)

    base_text = FALLBACK_VI_TEXTS[0]
    return {
        "directory": directory,
        "near_30s_audio": long_audio_path.read_bytes(),
        "large_image": large_image_path.read_bytes(),
        "long_text_2000": (" ".join([base_text] * 40))[:2000],
        "long_text_8000": (" ".join([base_text] * 200))[:8000],
        "long_tts_text": (" ".join([base_text] * 10))[:600],
    }


async def run_boundary_tests(
    base_url: str,
    boundary: dict[str, Any],
    request_timeout: float,
) -> list[dict[str, Any]]:
    print("  boundary payloads", flush=True)
    results = []
    timeout = httpx.Timeout(connect=10.0, read=request_timeout, write=60.0, pool=10.0)
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
        translate_calls = [
            ("translate_2000_chars", boundary["long_text_2000"]),
            ("translate_8000_chars", boundary["long_text_8000"]),
        ]
        for name, text in translate_calls:
            result = await _measure(
                lambda text=text: client.post(
                    "/api/translate",
                    json={
                        "text": text,
                        "source_language": "vi",
                        "target_language": "English",
                    },
                ),
                lambda body: bool(str(body.get("translated_text") or "").strip()),
            )
            results.append(
                {
                    "name": name,
                    "status": result.status,
                    "ok": result.ok,
                    "latency_ms": result.latency_ms,
                    "timed_out": result.timed_out,
                    "error": result.error,
                }
            )
        result = await _measure(
            lambda: client.post(
                "/api/asr",
                files={"audio": ("near_30s.wav", boundary["near_30s_audio"], "audio/wav")},
            ),
            lambda body: bool(str(body.get("text") or "").strip()),
        )
        results.append(
            {
                "name": "asr_near_30s",
                "status": result.status,
                "ok": result.ok,
                "latency_ms": result.latency_ms,
                "timed_out": result.timed_out,
                "error": result.error,
            }
        )
        result = await _measure(
            lambda: client.post(
                "/api/ocr",
                files={"image": ("large_ocr.png", boundary["large_image"], "image/png")},
                data={"source_language": "en", "target_language": "vi", "context_preset": "General"},
            ),
            lambda body: bool(str(body.get("extracted_text") or "").strip()),
        )
        results.append(
            {
                "name": "ocr_1500px_noise",
                "status": result.status,
                "ok": result.ok,
                "latency_ms": result.latency_ms,
                "timed_out": result.timed_out,
                "error": result.error,
            }
        )
        result = await _measure(
            lambda: client.post(
                "/api/tts",
                data={"text": boundary["long_tts_text"], "language": "vi"},
            ),
            lambda body: bool(body.get("audio_base64")),
        )
        results.append(
            {
                "name": "tts_600_chars",
                "status": result.status,
                "ok": result.ok,
                "latency_ms": result.latency_ms,
                "timed_out": result.timed_out,
                "error": result.error,
            }
        )
    for item in results:
        print(
            f"    {item['name']}: status={item['status']} ok={item['ok']} "
            f"latency={item['latency_ms']}ms",
            flush=True,
        )
    return results


async def warmup_endpoints(
    base_url: str,
    assets: Assets,
    request_timeout: float,
) -> dict[str, Any]:
    print("Warm-up", flush=True)
    timeout = httpx.Timeout(connect=10.0, read=request_timeout, write=60.0, pool=10.0)
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
        calls = {
            "translate": _translate_request,
            "asr": _asr_request,
            "ocr": _ocr_request,
            "pocket_tts": _pocket_tts_request,
            "edge_tts": _edge_tts_request,
        }
        results: dict[str, Any] = {}
        for name, request_fn in calls.items():
            count = 2 if name == "translate" else 1
            samples = []
            for index in range(count):
                result = await request_fn(client, assets, 0, index)
                samples.append(
                    {
                        "status": result.status,
                        "ok": result.ok,
                        "latency_ms": result.latency_ms,
                        "error": result.error,
                    }
                )
            results[name] = {
                "attempts": count,
                "successful": sum(1 for sample in samples if sample["ok"]),
                "samples": samples,
            }
            print(
                f"  {name}: {results[name]['successful']}/{count} successful",
                flush=True,
            )
        return results


async def preflight(
    base_url: str,
    process: psutil.Process | None,
) -> dict[str, Any]:
    print("Preflight", flush=True)
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        response = await client.get("/health")
        response.raise_for_status()
        health = response.json()
        metrics = await _fetch_metrics(client)
    gpu = await asyncio.to_thread(_gpu_stats)
    host = _host_stats(process)
    result = {
        "health": health,
        "gpu": gpu,
        "host": host,
        "metrics": metrics,
        "server_pid": process.pid if process is not None else None,
    }
    print(
        f"  health={health.get('status')} device={health.get('device')} "
        f"gpu_used={gpu.get('memory_used_mb')}/{gpu.get('memory_total_mb')}MB "
        f"gpu_temp={gpu.get('temperature_c')}C",
        flush=True,
    )
    return result


async def recovery_check(base_url: str, request_timeout: float) -> dict[str, Any]:
    print("Recovery check", flush=True)
    await asyncio.sleep(3.0)
    timeout = httpx.Timeout(connect=10.0, read=request_timeout, write=60.0, pool=10.0)
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
        health_ok = False
        health_body: dict[str, Any] = {}
        try:
            response = await client.get("/health")
            health_ok = response.status_code == 200 and response.json().get("status") == "ok"
            if health_ok:
                health_body = response.json()
        except Exception as exc:
            health_body = {"error": f"{exc.__class__.__name__}: {exc}"}
        result = await _measure(
            lambda: client.post(
                "/api/translate",
                json={
                    "text": FALLBACK_VI_TEXTS[0],
                    "source_language": "vi",
                    "target_language": "English",
                },
            ),
            lambda body: bool(str(body.get("translated_text") or "").strip()),
        )
        metrics = await _fetch_metrics(client)
    print(
        f"  health={health_ok} translate_ok={result.ok} translate_ms={result.latency_ms}",
        flush=True,
    )
    return {
        "health_ok": health_ok,
        "health": health_body,
        "translate_ok": result.ok,
        "translate_status": result.status,
        "translate_latency_ms": result.latency_ms,
        "translate_error": result.error,
        "metrics": metrics,
    }


async def run_suite(args: argparse.Namespace) -> dict[str, Any]:
    base_url = args.base_url.rstrip("/")
    process = None
    pid = args.server_pid or _find_server_pid(args.port)
    if pid is not None:
        try:
            process = psutil.Process(pid)
        except psutil.Error:
            process = None
    assets = load_assets()
    result: dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "base_url": base_url,
        "server_pid": pid,
        "settings": {
            "load_duration_s": args.load_duration,
            "stress_duration_s": args.stress_duration,
            "request_timeout_s": args.request_timeout,
            "load_levels": args.load_levels,
            "stress_levels": args.stress_levels,
            "ws_levels": [] if args.skip_ws else args.ws_levels,
            "skip_edge": args.skip_edge,
        },
        "preflight": await preflight(base_url, process),
    }
    result["warmup"] = await warmup_endpoints(base_url, assets, args.request_timeout)

    if args.mode in ("all", "load"):
        load: dict[str, Any] = {"translate": [], "asr": [], "ocr": [], "pocket_tts": [], "edge_tts": [], "mixed": []}
        for level in args.load_levels:
            load["translate"].append(
                await run_scenario(
                    base_url,
                    "translate",
                    lambda client, worker, sequence: _translate_request(
                        client, assets, worker, sequence
                    ),
                    level,
                    args.load_duration,
                    process,
                    args.request_timeout,
                )
            )
        for level in ASR_LEVELS:
            load["asr"].append(
                await run_scenario(
                    base_url,
                    "asr",
                    lambda client, worker, sequence: _asr_request(
                        client, assets, worker, sequence
                    ),
                    level,
                    args.load_duration,
                    process,
                    args.request_timeout,
                )
            )
        for level in OCR_LEVELS:
            load["ocr"].append(
                await run_scenario(
                    base_url,
                    "ocr",
                    lambda client, worker, sequence: _ocr_request(
                        client, assets, worker, sequence
                    ),
                    level,
                    args.load_duration,
                    process,
                    args.request_timeout,
                )
            )
        for level in POCKET_TTS_LEVELS:
            load["pocket_tts"].append(
                await run_scenario(
                    base_url,
                    "pocket_tts",
                    lambda client, worker, sequence: _pocket_tts_request(
                        client, assets, worker, sequence
                    ),
                    level,
                    args.load_duration,
                    process,
                    args.request_timeout,
                )
            )
        if not args.skip_edge:
            for level in EDGE_TTS_LEVELS:
                load["edge_tts"].append(
                    await run_scenario(
                        base_url,
                        "edge_tts",
                        lambda client, worker, sequence: _edge_tts_request(
                            client, assets, worker, sequence
                        ),
                        level,
                        args.edge_duration,
                        process,
                        args.request_timeout,
                    )
                )
        for level in MIXED_LEVELS:
            load["mixed"].append(
                await run_scenario(
                    base_url,
                    "mixed",
                    lambda client, worker, sequence: _mixed_request(
                        client, assets, worker, sequence
                    ),
                    level,
                    args.mixed_duration,
                    process,
                    args.request_timeout,
                )
            )
        result["load"] = load

    if args.mode in ("all", "stress"):
        stress_levels = []
        for level in args.stress_levels:
            summary = await run_scenario(
                base_url,
                "translate_stress",
                lambda client, worker, sequence: _translate_request(
                    client, assets, worker, sequence
                ),
                level,
                args.stress_duration,
                process,
                args.request_timeout,
            )
            stress_levels.append(summary)
            if summary["aborted"]:
                break
            if summary["error_rate_percent"] > 20.0 or (
                summary["latency_ms"]["p95"] is not None
                and float(summary["latency_ms"]["p95"]) > 30000.0
            ):
                summary["breakpoint"] = True
                break
        boundary_dir = None
        boundary_assets = _create_boundary_assets()
        boundary_dir = boundary_assets["directory"]
        try:
            boundary_results = await run_boundary_tests(
                base_url,
                boundary_assets,
                args.request_timeout,
            )
        finally:
            for path in boundary_dir.glob("*"):
                path.unlink(missing_ok=True)
            boundary_dir.rmdir()
        result["stress"] = {
            "levels": stress_levels,
            "boundary": boundary_results,
        }

    if args.mode in ("all", "ws") and not args.skip_ws:
        ws_results = []
        for level in args.ws_levels:
            ws_results.append(
                await run_ws_level(
                    base_url,
                    level,
                    assets,
                    args.ws_timeout,
                )
            )
        result["websocket"] = ws_results

    result["recovery"] = await recovery_check(base_url, args.request_timeout)
    return result


def _format_ms(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"{value} ms"


def _format_percent(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"{value}%"


def _write_markdown(result: dict[str, Any], path: Path) -> None:
    lines = [
        "# Load and Stress Test Report",
        "",
        f"- Timestamp: `{result['timestamp']}`",
        f"- Base URL: `{result['base_url']}`",
        f"- Server PID: `{result.get('server_pid')}`",
        "",
        "## Preflight",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
    ]
    preflight = result["preflight"]
    health = preflight["health"]
    gpu = preflight["gpu"]
    host = preflight["host"]
    lines.extend(
        [
            f"| Health | {health.get('status')} |",
            f"| Device | {health.get('device')} |",
            f"| App VRAM used | {health.get('vram', {}).get('used_mb')} MB |",
            f"| App VRAM allocated | {health.get('vram', {}).get('allocated_mb')} MB |",
            f"| GPU memory used / total | {gpu.get('memory_used_mb')} / {gpu.get('memory_total_mb')} MB |",
            f"| GPU temperature | {gpu.get('temperature_c')} C |",
            f"| Host memory used | {host.get('host_memory_percent')}% |",
            f"| Server RSS | {host.get('process_rss_mb')} MB |",
            "",
            "## Warm-up",
            "",
            "| Endpoint | Successful | Attempts | Last latency |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )
    for name, data in result["warmup"].items():
        last_latency = data["samples"][-1]["latency_ms"] if data["samples"] else None
        lines.append(
            f"| {name} | {data['successful']} | {data['attempts']} | {_format_ms(last_latency)} |"
        )

    if "load" in result:
        lines.extend(
            [
                "",
                "## Load Test",
                "",
                "| Workload | Conc | Requests | Success | Errors | Timeouts | p50 | p95 | p99 | Throughput |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for workload, scenarios in result["load"].items():
            for summary in scenarios:
                latency = summary["latency_ms"]
                lines.append(
                    f"| {workload} | {summary['concurrency']} | {summary['requests']} | "
                    f"{_format_percent(summary['success_rate_percent'])} | "
                    f"{_format_percent(summary['error_rate_percent'])} | "
                    f"{summary['timeouts']} | {_format_ms(latency['p50'])} | "
                    f"{_format_ms(latency['p95'])} | {_format_ms(latency['p99'])} | "
                    f"{summary['throughput_rps']} rps |"
                )

    if "websocket" in result:
        lines.extend(
            [
                "",
                "## WebSocket Streaming",
                "",
                "| Sessions | Success | Wall | ASR final p50/p95 | First token p50/p95 | Translation final p50/p95 | First TTS p50/p95 |",
                "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for item in result["websocket"]:
            latency = item["latency"]
            lines.append(
                f"| {item['sessions']} | {_format_percent(item['success_rate_percent'])} | "
                f"{item['wall_s']} s | "
                f"{_format_ms(latency['speech_end_to_asr_final_ms']['p50'])} / "
                f"{_format_ms(latency['speech_end_to_asr_final_ms']['p95'])} | "
                f"{_format_ms(latency['speech_end_to_first_delta_ms']['p50'])} / "
                f"{_format_ms(latency['speech_end_to_first_delta_ms']['p95'])} | "
                f"{_format_ms(latency['speech_end_to_trans_final_ms']['p50'])} / "
                f"{_format_ms(latency['speech_end_to_trans_final_ms']['p95'])} | "
                f"{_format_ms(latency['speech_end_to_first_tts_ms']['p50'])} / "
                f"{_format_ms(latency['speech_end_to_first_tts_ms']['p95'])} |"
            )

    if "stress" in result:
        lines.extend(
            [
                "",
                "## Stress Test",
                "",
                "| Conc | Requests | Success | Errors | Timeouts | p50 | p95 | p99 | Throughput | Aborted |",
                "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
        for summary in result["stress"]["levels"]:
            latency = summary["latency_ms"]
            lines.append(
                f"| {summary['concurrency']} | {summary['requests']} | "
                f"{_format_percent(summary['success_rate_percent'])} | "
                f"{_format_percent(summary['error_rate_percent'])} | "
                f"{summary['timeouts']} | {_format_ms(latency['p50'])} | "
                f"{_format_ms(latency['p95'])} | {_format_ms(latency['p99'])} | "
                f"{summary['throughput_rps']} rps | {summary['aborted']} |"
            )
        lines.extend(
            [
                "",
                "### Boundary Payloads",
                "",
                "| Payload | Status | OK | Latency | Error |",
                "| :--- | ---: | :---: | ---: | :--- |",
            ]
        )
        for item in result["stress"]["boundary"]:
            lines.append(
                f"| {item['name']} | {item['status']} | {item['ok']} | "
                f"{_format_ms(item['latency_ms'])} | {item['error'] or ''} |"
            )

    recovery = result["recovery"]
    lines.extend(
        [
            "",
            "## Recovery",
            "",
            "| Metric | Value |",
            "| :--- | ---: |",
            f"| Health OK after test | {recovery['health_ok']} |",
            f"| Translation OK after test | {recovery['translate_ok']} |",
            f"| Translation latency | {_format_ms(recovery['translate_latency_ms'])} |",
            "",
            "## Resource Peaks",
            "",
            "| Workload | Conc | GPU util max | GPU memory max | GPU temp max | Host RAM max | RSS max | App VRAM max |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    resource_scenarios: list[dict[str, Any]] = []
    for scenarios in result.get("load", {}).values():
        resource_scenarios.extend(scenarios)
    resource_scenarios.extend(result.get("stress", {}).get("levels", []))
    for summary in resource_scenarios:
        resources = summary["resources"]
        if not resources.get("samples"):
            continue
        lines.append(
            f"| {summary['name']} | {summary['concurrency']} | "
            f"{resources['gpu_utilization_percent']['max']}% | "
            f"{resources['gpu_memory_used_mb']['max']} MB | "
            f"{resources['gpu_temperature_c']['max']} C | "
            f"{resources['host_memory_percent']['max']}% | "
            f"{resources['process_rss_mb']['max']} MB | "
            f"{resources['app_vram_used_mb']['max']} MB |"
        )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- Success requires HTTP 200 plus expected non-empty response fields; TTS also checks the requested engine.",
            "- Edge TTS is an external network dependency and is reported separately.",
            "- GPU memory is device-wide from `nvidia-smi`; app VRAM is from `/health`.",
            "- The backend uses one uvicorn worker and per-model inference locks, so concurrency mostly queues work.",
            "- P95/P99 for low sample counts are indicative only.",
            "",
            "## Limitations",
            "",
            "- Local single-host test; no WAN/network latency simulation.",
            "- No mobile client, TLS termination, or Tailscale Funnel in the path.",
            "- No long soak/thermal endurance run was performed by default.",
            "- Edge TTS results depend on external network conditions.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def _parse_int_list(value: str) -> list[int]:
    return [int(item.strip()) for item in value.split(",") if item.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Translation-App load and stress tests.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--server-pid", type=int, default=None)
    parser.add_argument("--mode", choices=["all", "load", "stress", "ws", "preflight"], default="all")
    parser.add_argument("--load-levels", type=_parse_int_list, default=LOAD_LEVELS)
    parser.add_argument("--stress-levels", type=_parse_int_list, default=STRESS_LEVELS)
    parser.add_argument("--ws-levels", type=_parse_int_list, default=WS_LEVELS)
    parser.add_argument("--load-duration", type=float, default=LOAD_DURATION_S)
    parser.add_argument("--mixed-duration", type=float, default=MIXED_DURATION_S)
    parser.add_argument("--stress-duration", type=float, default=STRESS_DURATION_S)
    parser.add_argument("--edge-duration", type=float, default=EDGE_DURATION_S)
    parser.add_argument("--request-timeout", type=float, default=REQUEST_TIMEOUT_S)
    parser.add_argument("--ws-timeout", type=float, default=180.0)
    parser.add_argument("--skip-edge", action="store_true")
    parser.add_argument("--skip-ws", action="store_true")
    parser.add_argument("--json-output", default=None)
    parser.add_argument("--markdown-output", default=None)
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    json_path = Path(args.json_output or REPORT_DIR / f"load_stress_{timestamp}.json")
    markdown_path = Path(args.markdown_output or REPORT_DIR / f"load_stress_{timestamp}.md")
    try:
        result = asyncio.run(run_suite(args))
    except KeyboardInterrupt:
        raise SystemExit("Interrupted by user.") from None
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_markdown(result, markdown_path)
    print(f"\n[OK] JSON: {json_path}")
    print(f"[OK] Markdown: {markdown_path}")


if __name__ == "__main__":
    main()
