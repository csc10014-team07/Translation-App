"""OCR route — POST /api/ocr (Two-Stage Multimodal Image Translation)."""
from __future__ import annotations

import asyncio
import io
import logging
import math
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from PIL import Image, ImageOps

from app.api.deps import dep_model_manager
from app.core.config import settings
from app.core.vram_monitor import vram_tracker
from app.models.manager import ModelManager
from app.models.translation_adapter import LANGUAGE_CODES
from app.schemas.ocr import OCRResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ocr", tags=["OCR"])

_SUPPORTED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"}
_MAX_IMAGE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB


def _language_hint(value: str) -> str:
    """Normalize "Japanese" / "ja-JP" / "ja" to a short language code."""
    raw = value.strip().lower()
    base = raw.replace("_", "-").split("-")[0]
    return LANGUAGE_CODES.get(raw, LANGUAGE_CODES.get(base, base))


_REGION_MIN_SIZE = 0.01  # 1% of a side, keeps the crop meaningful for OCR


def _parse_region(value: str | None) -> tuple[float, float, float, float] | None:
    """Parse the client's "x0,y0,x1,y1" selection, normalized to 0..1."""
    if value is None or not value.strip():
        return None

    parts = value.replace(";", ",").split(",")
    if len(parts) != 4:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="region must contain four numbers: x0,y0,x1,y1",
        )
    try:
        x0, y0, x1, y1 = (float(part) for part in parts)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="region values must be numbers normalized to 0..1",
        ) from exc

    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="region values must be finite numbers",
        )
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="region must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1",
        )
    if (x1 - x0) < _REGION_MIN_SIZE or (y1 - y0) < _REGION_MIN_SIZE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"region must be at least {_REGION_MIN_SIZE:.0%} of each side",
        )
    return x0, y0, x1, y1


def _crop_to_region(image_bytes: bytes, box: tuple[float, float, float, float]) -> bytes:
    """Crop the uploaded image to the user's selection, honouring EXIF rotation."""
    with Image.open(io.BytesIO(image_bytes)) as pil_img:
        upright = ImageOps.exif_transpose(pil_img).convert("RGB")

    width, height = upright.size
    x0, y0, x1, y1 = box
    left = max(0, min(width - 1, int(round(x0 * width))))
    top = max(0, min(height - 1, int(round(y0 * height))))
    right = max(left + 1, min(width, int(round(x1 * width))))
    bottom = max(top + 1, min(height, int(round(y1 * height))))

    cropped = upright.crop((left, top, right, bottom))
    buffer = io.BytesIO()
    cropped.save(buffer, format="PNG")
    return buffer.getvalue()


@router.post(
    "",
    response_model=OCRResponse,
    summary="Extract and translate text from an image",
    description=(
        "Upload an image file (PNG, JPEG, WebP, BMP, TIFF) to read its text with "
        "TranslateGemma's vision encoder (falls back to RapidOCR on CPU when the "
        "source language is missing or vision fails) and produce a context-aware "
        "translation via TranslateGemma. Send region='x0,y0,x1,y1' (normalized to "
        "0..1) to translate only the part of the photo the user selected."
    ),
)
async def ocr_image(
    image: UploadFile = File(...),  # noqa: B008
    target_language: str | None = Form(None),
    source_language: str | None = Form(None),
    context_preset: str = Form("General"),
    custom_context: str = Form(""),
    region: str | None = Form(None),
    manager: ModelManager = Depends(dep_model_manager),  # noqa: B008
) -> OCRResponse:
    """Run two-stage image translation: text extraction (vision or RapidOCR) + TranslateGemma translation."""
    t0 = time.monotonic()

    # ── 1. Validate file extension ─────────────────────────────────────────
    suffix = Path(image.filename or "image.png").suffix.lower()
    if suffix not in _SUPPORTED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                f"Unsupported image format '{suffix}'. "
                f"Supported: {sorted(_SUPPORTED_IMAGE_EXTENSIONS)}"
            ),
        )

    # ── 2. Read bytes and guard size ───────────────────────────────────────
    chunks: list[bytes] = []
    total = 0
    while chunk := await image.read(65_536):
        if total + len(chunk) > _MAX_IMAGE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Image file exceeds 20 MB limit.",
            )
        total += len(chunk)
        chunks.append(chunk)
    image_bytes = b"".join(chunks)

    if len(image_bytes) < 10:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Image file is empty or too small.",
        )

    # ── 3. Validate image integrity ────────────────────────────────────────
    try:
        with Image.open(io.BytesIO(image_bytes)) as pil_img:
            pil_img.verify()
    except Exception as exc:
        logger.warning("Invalid or corrupted image uploaded: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid or corrupted image: {exc}",
        ) from exc

    # ── 3b. Optional: crop to the region the user picked before capture ─────
    region_box = _parse_region(region)
    if region_box is not None:
        try:
            image_bytes = _crop_to_region(image_bytes, region_box)
        except Exception as exc:  # noqa: BLE001 - decode/rotate failures are client data issues
            logger.warning("Could not crop the image to region %s: %s", region, exc)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Could not crop the image to the selected region: {exc}",
            ) from exc

    # ── 4. Stage 1: Read the text in the image ─────────────────────────────
    # TranslateGemma's vision encoder covers its 55 languages but needs to know
    # the source language, so the client must send one. RapidOCR (CPU, vi/en/ja/zh)
    # stays as the fallback for clients that do not send it or when vision fails.
    ocr_started = time.monotonic()
    loop = asyncio.get_event_loop()
    source_hint = (source_language or "").strip()
    extracted_text = ""
    detected_lang = ""
    boxes: list = []
    engine = "rapidocr"

    if source_hint and settings.VISION_OCR_ENABLED:
        try:
            translation = await manager.get_translation()
            if getattr(translation, "vision_available", False):
                extracted_text = await loop.run_in_executor(
                    None, translation.extract_text_from_image, image_bytes, source_hint
                )
                detected_lang = _language_hint(source_hint)
                engine = "gemma_vision"
        except RuntimeError as exc:
            logger.info("TranslateGemma vision OCR unavailable: %s", exc)
        except Exception:  # noqa: BLE001 - any vision failure falls back to RapidOCR
            logger.exception("TranslateGemma vision OCR failed; falling back to RapidOCR")

    if engine == "gemma_vision":
        # Vision returns text only, so there are no OCR boxes to report.
        boxes = []
    else:
        try:
            ocr = await manager.get_ocr()
            extracted_text, detected_lang, boxes = await loop.run_in_executor(
                None, ocr.extract_text, image_bytes
            )
        except RuntimeError as exc:
            logger.warning("OCR engine unavailable: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OCR service unavailable.",
            ) from exc
        except Exception as exc:
            logger.exception("RapidOCR extraction failed")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"OCR extraction failed: {exc}",
            ) from exc

    ocr_ms = (time.monotonic() - ocr_started) * 1000

    # ── 5. Stage 2: Context-Aware Translation ──────────────────────────────
    resolved_target = (target_language or "").strip()
    if not resolved_target:
        # Auto-resolve target language based on detected source language
        resolved_target = "en" if detected_lang.lower() == "vi" else "vi"
    
    # Use explicit source_language if provided, otherwise use detected language
    resolved_source = (source_language or "").strip() or detected_lang

    translated_text = ""
    if extracted_text.strip():
        try:
            translation = await manager.get_translation()
            raw_res = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: translation.translate(
                    text=extracted_text,
                    source_language=resolved_source,
                    target_language=resolved_target,
                    context_preset=context_preset,
                    custom_context=custom_context,
                ),
            )
            translated_text = raw_res[0] if isinstance(raw_res, tuple) else raw_res
        except Exception as exc:  # noqa: BLE001
            logger.warning("Stage 2 translation failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Translation service unavailable: {exc}",
            ) from exc

    # Determine backward-compatible vietnamese_text for mobile client
    if detected_lang.lower() == "vi":
        vietnamese_text = extracted_text
    elif resolved_target.lower() == "vi":
        vietnamese_text = translated_text
    else:
        vietnamese_text = extracted_text or translated_text

    elapsed_ms = (time.monotonic() - t0) * 1000
    vram_tracker.record_warm_inference(engine, ocr_ms)

    return OCRResponse(
        extracted_text=extracted_text,
        detected_language=detected_lang or "en",
        target_language=resolved_target,
        translated_text=translated_text,
        boxes=boxes,
        elapsed_ms=round(elapsed_ms, 2),
        vietnamese_text=vietnamese_text,
    )
