#!/usr/bin/env python3
"""
Model download helper script.

Downloads the required model weights into local storage / cache:
1. PhoASR-whisper-small -> models/phoasr
2. TranslateGemma 4B GGUF (Q5_K_M) -> models/gemma/translategemma-4b-it.Q5_K_M.gguf
3. Pocket TTS (multi-language checkpoints) -> Hugging Face cache (~/.cache/huggingface/hub/)
4. RapidOCR PP-OCRv6 medium det/rec (ONNX) -> models/rapidocr
5. VietOCR vgg_transformer (Vietnamese recognition) -> models/vietocr
"""
import argparse
import shutil
import sys
from pathlib import Path

PHOASR_MODEL_ID = "Qualcomm-AI-Research/PhoASR-whisper-small"
VIETOCR_REPO_ID = "brianhuster/VietnameseOCR"
VIETOCR_FILENAME = "vgg_transformer.pth"

try:
    from huggingface_hub import hf_hub_download, snapshot_download
except ImportError:
    print(
        "ERROR: huggingface_hub is required to download models.\n"
        "Please run: pip install huggingface_hub"
    )
    sys.exit(1)

POCKET_TTS_SUPPORTED_LANGUAGES = [
    "english",
    "french",
    "german",
    "spanish",
    "portuguese",
    "italian",
    "dutch",
]



def download_phoasr(target_dir: Path) -> None:
    """Download the PhoASR Whisper model snapshot into ``target_dir``."""
    target_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n[1/5] Downloading PhoASR ({PHOASR_MODEL_ID}) to {target_dir}...")
    try:
        snapshot_download(
            repo_id=PHOASR_MODEL_ID,
            local_dir=str(target_dir),
        )
        print(f"PhoASR ready at: {target_dir}")
    except Exception as exc:
        print(
            f"Failed to auto-download PhoASR: {exc}\n"
            "If gated or restricted, download the model manually from:\n"
            f"  https://huggingface.co/{PHOASR_MODEL_ID}\n"
            f"and place its files at: {target_dir}"
        )


def download_gemma_gguf(target_file: Path) -> None:
    """Download TranslateGemma 4B GGUF (Q5_K_M quantization)."""
    repo_id = "mradermacher/translategemma-4b-it-GGUF"
    filename = "translategemma-4b-it.Q5_K_M.gguf"
    target_dir = target_file.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n[2/5] Downloading TranslateGemma 4B GGUF ({filename}) from {repo_id}...")
    if target_file.exists() and target_file.stat().st_size > 1024 * 1024 * 100:
        print(f"File already exists: {target_file} ({target_file.stat().st_size / (1024*1024):.1f} MB)")
        return

    try:
        downloaded_path = hf_hub_download(
            repo_id=repo_id,
            filename=filename,
            local_dir=str(target_dir),
        )
        downloaded_p = Path(downloaded_path)
        if downloaded_p.resolve() != target_file.resolve():
            shutil.move(str(downloaded_p), str(target_file))
        print(f"TranslateGemma GGUF ready at: {target_file}")
    except Exception as exc:
        print(
            f"Failed to auto-download TranslateGemma GGUF: {exc}\n"
            "If gated or restricted, you can manually download the Q5_K_M GGUF from:\n"
            f"  https://huggingface.co/{repo_id}\n"
            f"and place it at: {target_file}"
        )


def download_pocket_tts(languages: list[str]) -> None:
    """Pre-download Pocket TTS model checkpoints into local cache for specified languages."""
    print(f"\n[3/5] Pre-downloading Pocket TTS models for languages: {', '.join(languages)}...")
    try:
        from pocket_tts import TTSModel
    except ImportError:
        print(
            "WARNING: pocket-tts is not installed. Run `pip install pocket-tts` to use Pocket TTS."
        )
        return

    for lang in languages:
        lang_normalized = lang.strip().lower()
        if lang_normalized not in POCKET_TTS_SUPPORTED_LANGUAGES:
            print(
                f"  Skipping unsupported Pocket TTS language '{lang}'. "
                f"Available: {', '.join(POCKET_TTS_SUPPORTED_LANGUAGES)}"
            )
            continue
        try:
            print(f"  --> Downloading/caching Pocket TTS for '{lang_normalized}'...")
            TTSModel.load_model(language=lang_normalized)
            print(f"  Pocket TTS for '{lang_normalized}' ready.")
        except Exception as exc:
            print(f"  Failed to download Pocket TTS for '{lang_normalized}': {exc}")

    print("Pocket TTS pre-download complete.")


def download_rapidocr(target_dir: Path) -> None:
    """Pre-download the RapidOCR PP-OCRv6 medium ONNX models."""
    target_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[4/5] Downloading RapidOCR PP-OCRv6 medium models to {target_dir}...")
    try:
        from rapidocr.inference_engine.base import FileInfo
        from rapidocr.utils.download_models import download_task
        from rapidocr.utils.typings import EngineType, ModelType, OCRVersion, TaskType
    except ImportError:
        print(
            "WARNING: rapidocr is not installed. Run "
            "`pip install -r backend/requirements.txt` before downloading OCR models."
        )
        return

    tasks = (
        (TaskType.DET, OCRVersion.PPOCRV6, ModelType.MEDIUM),
        (TaskType.CLS, OCRVersion.PPOCRV4, ModelType.MOBILE),
        (TaskType.REC, OCRVersion.PPOCRV6, ModelType.MEDIUM),
    )
    try:
        for task_type, ocr_version, model_type in tasks:
            download_task(
                target_dir,
                FileInfo(
                    engine_type=EngineType.ONNXRUNTIME,
                    ocr_version=ocr_version,
                    task_type=task_type,
                    lang_type="ch",
                    model_type=model_type,
                ),
            )
        print(f"RapidOCR models ready at: {target_dir}")
    except Exception as exc:
        print(
            f"Failed to download RapidOCR models: {exc}\n"
            "If the server is offline, copy PP-OCRv6_det_medium.onnx, "
            "PP-OCRv6_rec_medium.onnx and ch_ppocr_mobile_v2.0_cls_mobile.onnx "
            f"into: {target_dir}"
        )


def download_vietocr(target_dir: Path) -> None:
    """Download the VietOCR ``vgg_transformer`` weights used for Vietnamese lines."""
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / VIETOCR_FILENAME

    print(f"\n[5/5] Downloading VietOCR ({VIETOCR_FILENAME}) from {VIETOCR_REPO_ID}...")
    if target_file.exists() and target_file.stat().st_size > 1024 * 1024 * 100:
        print(
            f"File already exists: {target_file} "
            f"({target_file.stat().st_size / (1024 * 1024):.1f} MB)"
        )
        return

    try:
        downloaded_path = hf_hub_download(
            repo_id=VIETOCR_REPO_ID,
            filename=VIETOCR_FILENAME,
            local_dir=str(target_dir),
        )
        downloaded = Path(downloaded_path)
        if downloaded.resolve() != target_file.resolve():
            shutil.move(str(downloaded), str(target_file))
        print(f"VietOCR ready at: {target_file}")
    except Exception as exc:
        print(
            f"Failed to auto-download VietOCR: {exc}\n"
            "Vietnamese lines will keep PP-OCRv6 text (tone marks lost) until the "
            "weights are in place. Download manually from:\n"
            f"  https://huggingface.co/{VIETOCR_REPO_ID}/resolve/main/{VIETOCR_FILENAME}\n"
            f"and save it as: {target_file}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Download AI models for Translation App")
    parser.add_argument(
        "--models-dir",
        type=str,
        default="./models",
        help="Target base directory for model weights (default: ./models)",
    )
    parser.add_argument(
        "--skip-gemma",
        action="store_true",
        help="Skip downloading Gemma GGUF file",
    )
    parser.add_argument(
        "--skip-phoasr",
        action="store_true",
        help="Skip downloading PhoASR Whisper model",
    )
    parser.add_argument(
        "--skip-tts",
        action="store_true",
        help="Skip pre-downloading Pocket TTS models",
    )
    parser.add_argument(
        "--skip-ocr",
        action="store_true",
        help="Skip downloading the RapidOCR PP-OCRv6 models",
    )
    parser.add_argument(
        "--skip-vietocr",
        action="store_true",
        help="Skip downloading the VietOCR Vietnamese recognition weights",
    )
    parser.add_argument(
        "--tts-languages",
        nargs="+",
        default=["english"],
        help=(
            "List of languages to pre-download for Pocket TTS (e.g. english french german or 'all'). "
            f"Supported: {', '.join(POCKET_TTS_SUPPORTED_LANGUAGES)}. Default: english"
        ),
    )
    args = parser.parse_args()

    base_dir = Path(args.models_dir).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    print(f"Models storage directory: {base_dir}")

    gemma_file = base_dir / "gemma" / "translategemma-4b-it.Q5_K_M.gguf"
    phoasr_dir = base_dir / "phoasr"
    rapidocr_dir = base_dir / "rapidocr"
    vietocr_dir = base_dir / "vietocr"

    if not args.skip_phoasr:
        download_phoasr(phoasr_dir)

    if not args.skip_gemma:
        download_gemma_gguf(gemma_file)

    if not args.skip_tts:
        # Determine languages to download
        tts_langs = args.tts_languages
        if any(item.lower() == "all" for item in tts_langs):
            tts_langs = POCKET_TTS_SUPPORTED_LANGUAGES
        download_pocket_tts(tts_langs)

    if not args.skip_ocr:
        download_rapidocr(rapidocr_dir)

    if not args.skip_vietocr:
        download_vietocr(vietocr_dir)

    print("\n[Done] All requested models downloaded or configured successfully.")


if __name__ == "__main__":
    main()
