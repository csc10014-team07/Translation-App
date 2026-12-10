#!/usr/bin/env python3
"""
Model download helper script.

Downloads the required model weights into local storage / cache:
1. PhoASR-whisper-small -> models/phoasr
2. TranslateGemma 4B GGUF (Q5_K_M) -> models/gemma/translategemma-4b-it.Q5_K_M.gguf
3. TranslateGemma vision encoder (mmproj F16) -> models/gemma/translategemma-4b-it.mmproj-f16.gguf
   (required by POST /api/ocr; without it photo OCR returns 503)
4. Pocket TTS (multi-language checkpoints) -> Hugging Face cache (~/.cache/huggingface/hub/)
"""
import argparse
import shutil
import sys
from pathlib import Path

PHOASR_MODEL_ID = "Qualcomm-AI-Research/PhoASR-whisper-small"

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

    print(f"\n[1/3] Downloading PhoASR ({PHOASR_MODEL_ID}) to {target_dir}...")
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


GEMMA_REPO_ID = "mradermacher/translategemma-4b-it-GGUF"
GEMMA_GGUF_FILENAME = "translategemma-4b-it.Q5_K_M.gguf"
GEMMA_MMPROJ_FILENAME = "translategemma-4b-it.mmproj-f16.gguf"
# A partial/corrupt download is far smaller than the real files
# (GGUF ~2.8 GB, mmproj F16 ~0.85 GB), so anything below this is re-fetched.
_MIN_MODEL_BYTES = 1024 * 1024 * 100


def _download_gemma_file(filename: str, target_file: Path, label: str) -> None:
    """Download one file from the TranslateGemma GGUF repo, skipping complete files."""
    target_dir = target_file.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    print(f"\nDownloading {label} ({filename}) from {GEMMA_REPO_ID}...")
    if target_file.exists() and target_file.stat().st_size > _MIN_MODEL_BYTES:
        print(f"File already exists: {target_file} ({target_file.stat().st_size / (1024*1024):.1f} MB)")
        return

    try:
        downloaded_path = hf_hub_download(
            repo_id=GEMMA_REPO_ID,
            filename=filename,
            local_dir=str(target_dir),
        )
        downloaded_p = Path(downloaded_path)
        if downloaded_p.resolve() != target_file.resolve():
            shutil.move(str(downloaded_p), str(target_file))
        print(f"{label} ready at: {target_file}")
    except Exception as exc:
        print(
            f"Failed to auto-download {label}: {exc}\n"
            "If gated or restricted, you can manually download it from:\n"
            f"  https://huggingface.co/{GEMMA_REPO_ID}\n"
            f"and place it at: {target_file}"
        )


def download_gemma_gguf(target_file: Path) -> None:
    """Download TranslateGemma 4B GGUF (Q5_K_M) and its vision encoder (mmproj).

    The mmproj file must land next to the GGUF: it is the default
    ``GEMMA_MMPROJ_PATH`` and the adapter also resolves it from the GGUF
    directory. Both files are fetched even when the GGUF already exists,
    so running this on a machine with only the GGUF still provisions OCR.
    """
    _download_gemma_file(GEMMA_GGUF_FILENAME, target_file, "TranslateGemma 4B GGUF")
    _download_gemma_file(
        GEMMA_MMPROJ_FILENAME,
        target_file.parent / GEMMA_MMPROJ_FILENAME,
        "TranslateGemma vision encoder (mmproj)",
    )


def download_pocket_tts(languages: list[str]) -> None:
    """Pre-download Pocket TTS model checkpoints into local cache for specified languages."""
    print(f"\n[3/3] Pre-downloading Pocket TTS models for languages: {', '.join(languages)}...")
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

    print("\n[Done] All requested models downloaded or configured successfully.")


if __name__ == "__main__":
    main()
