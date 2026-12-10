"""OCR route — POST /api/ocr (PP-OCRv6 image translation pipeline).

Stages: PP-OCRv6 medium detection + recognition, Vietnamese diacritic restore,
TranslateGemma translation, then inpainting + re-rendering of the translation.
"""
from __future__ import annotations

import asyncio
import base64
import inspect
import io
import logging
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from PIL import Image

from app.api.deps import dep_model_manager
from app.core.vram_monitor import vram_tracker
from app.models.image_renderer import render_translated_blocks
from app.models.manager import ModelManager
from app.models.ocr_adapter import build_text_boxes
from app.models.ocr_blocks import group_regions_into_blocks, split_block_translation
from app.schemas.ocr import OCRBlock, OCRLine, OCRResponse
from app.utils.load_image import load_oriented_image

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ocr", tags=["OCR"])

_SUPPORTED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"}
_MAX_IMAGE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB


def _extract_regions(
    extract_regions: Any, image_bytes: bytes, language_hint: str | None
) -> Any:
    """Call ``extract_text_regions`` with the language hint when it accepts one.

    Older adapters and test doubles only take the image bytes, so the hint is
    passed by keyword only when the callable declares it.
    """
    try:
        parameters = inspect.signature(extract_regions).parameters
    except (TypeError, ValueError):  # builtins without introspectable signature
        parameters = {}
    if "language_hint" in parameters:
        return extract_regions(image_bytes, language_hint=language_hint)
    return extract_regions(image_bytes)


@router.post(
    "",
    response_model=OCRResponse,
    summary="Extract and translate text from an image",
    description=(
        "Upload an image file (PNG, JPEG, WebP, BMP, TIFF) to extract text regions "
        "with PP-OCRv6 medium on CPU (0MB VRAM), automatically detect the language, "
        "produce a context-aware translation via TranslateGemma, and return the "
        "image with the source text inpainted out and the translation rendered in place."
    ),
)
async def ocr_image(
    image: UploadFile = File(...),  # noqa: B008
    target_language: str | None = Form(None),
    source_language: str | None = Form(None),
    context_preset: str = Form("General"),
    custom_context: str = Form(""),
    manager: ModelManager = Depends(dep_model_manager),  # noqa: B008
) -> OCRResponse:
    """Run the PP-OCRv6 medium image translation pipeline."""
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

    # ── 3. Validate image integrity and apply EXIF rotation ───────────────
    try:
        with Image.open(io.BytesIO(image_bytes)) as pil_img:
            pil_img.verify()
        image_bytes, image_width, image_height = load_oriented_image(image_bytes)
    except Exception as exc:
        logger.warning("Invalid or corrupted image uploaded: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid or corrupted image: {exc}",
        ) from exc

    # ── 4. Stage 1: PP-OCRv6 detection + language-routed recognition ────────
    ocr_started = time.monotonic()
    try:
        ocr = await manager.get_ocr()
        extract_regions = getattr(ocr, "extract_text_regions", None)
        if extract_regions is not None:
            # PP-OCRv6 always finds the boxes; the hint decides who reads them:
            # VietOCR for Vietnamese (PP-OCRv6 lacks 44 of the 67 letters),
            # PP-OCRv6 for every other language.
            extracted_text, detected_lang, regions = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: _extract_regions(extract_regions, image_bytes, source_language),
            )
            text_boxes = [{k: v for k, v in region.items() if k != "text"} for region in regions]
        else:
            # Compatibility with OCR fakes/adapters that only expose extract_text.
            extracted_text, detected_lang, boxes = await asyncio.get_event_loop().run_in_executor(
                None, ocr.extract_text, image_bytes
            )
            text_boxes = build_text_boxes(boxes, image_width, image_height)
            regions = [{**box, "text": ""} for box in text_boxes]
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

    resolved_target = (target_language or "").strip()
    if not resolved_target:
        # Auto-resolve target language based on detected source language
        resolved_target = "en" if detected_lang.lower() == "vi" else "vi"

    # Use explicit source_language if provided, otherwise use detected language
    resolved_source = (source_language or "").strip() or detected_lang

    # ── 5. Restore Vietnamese diacritics the recognizer may still have lost ─
    # VietOCR usually returns the marks already; this stays as the fallback for
    # installations without its weights (and fixes case the recognizer dropped).
    if regions and resolved_source.lower() == "vi":
        try:
            translation = await manager.get_translation()
            restore = getattr(translation, "restore_vietnamese_diacritics", None)
            if restore is not None:
                current_texts = [region.get("text", "").strip() for region in regions]
                restored = await asyncio.get_event_loop().run_in_executor(
                    None, restore, current_texts
                )
                for region, value in zip(regions, restored, strict=False):
                    region["text"] = value
                extracted_text = " ".join(
                    region["text"] for region in regions if region["text"]
                ).strip()
        except Exception as exc:  # noqa: BLE001 - never lose OCR text
            logger.warning("Vietnamese diacritic restore skipped: %s", exc)

    # ── 6. Stage 2: Context-Aware Translation ──────────────────────────────
    translated_text = ""
    line_texts = [region.get("text", "").strip() for region in regions]
    translated_lines: list[str] = [""] * len(line_texts)
    # Group wrapped lines into paragraphs first: translating line by line splits
    # a sentence that runs over two lines into two unrelated fragments.
    blocks = group_regions_into_blocks(regions)
    block_texts = [block["text"] for block in blocks]
    if extracted_text.strip():
        try:
            translation = await manager.get_translation()
            translate_lines_fn = getattr(translation, "translate_lines", None)
            if translate_lines_fn is not None and any(block_texts):
                translated_blocks = await asyncio.get_event_loop().run_in_executor(
                    None,
                    lambda: translate_lines_fn(
                        lines=block_texts,
                        source_language=resolved_source,
                        target_language=resolved_target,
                        context_preset=context_preset,
                        custom_context=custom_context,
                    ),
                )
            else:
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
                translated_blocks = [translated_text] if len(blocks) == 1 else [""] * len(blocks)

            for block, block_translation in zip(blocks, translated_blocks, strict=False):
                value = (block_translation or "").strip()
                block["translated_text"] = value
                indices = block["line_indices"]
                if len(indices) == 1:
                    if indices[0] < len(translated_lines):
                        translated_lines[indices[0]] = value
                    continue
                # Older clients render one chip per line: hand each line its
                # share of the sentence so no chip is empty, while the block
                # keeps the full, correctly ordered translation.
                block_lines = [
                    line_texts[index] for index in indices if index < len(line_texts)
                ]
                for index, piece in zip(
                    indices,
                    split_block_translation(value, block_lines),
                    strict=False,
                ):
                    if index < len(translated_lines):
                        translated_lines[index] = piece

            joined = " ".join(
                block["translated_text"] for block in blocks if block["translated_text"]
            ).strip()
            if joined:
                translated_text = joined
        except Exception as exc:  # noqa: BLE001
            # Keep the OCR result: translation is best-effort here, so a
            # translation outage must not discard recognized text and boxes.
            logger.warning(
                "Stage 2 translation failed; returning OCR text only: %s", exc
            )

    lines = [
        OCRLine(
            text=region.get("text", ""),
            translated_text=(
                translated_lines[index] if index < len(translated_lines) else ""
            ),
            points=region.get("points", []),
            left=float(region.get("left", 0.0)),
            top=float(region.get("top", 0.0)),
            right=float(region.get("right", 0.0)),
            bottom=float(region.get("bottom", 0.0)),
        )
        for index, region in enumerate(regions)
    ]

    response_blocks = [
        OCRBlock(
            text=block["text"],
            translated_text=block["translated_text"],
            points=block["points"],
            left=float(block["left"]),
            top=float(block["top"]),
            right=float(block["right"]),
            bottom=float(block["bottom"]),
            line_indices=block["line_indices"],
        )
        for block in blocks
    ]

    # ── 7. Stage 3: inpaint the source text and render the translation ─────
    translated_image_base64 = ""
    if regions and any(block["translated_text"] for block in blocks):
        try:
            # Render per paragraph, not per line: a block translation is one
            # sentence and must land in one box.
            rendered = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: render_translated_blocks(
                    image_bytes, regions, blocks, resolved_target
                ),
            )
            if rendered:
                translated_image_base64 = base64.b64encode(rendered).decode("ascii")
        except Exception as exc:  # noqa: BLE001 - the rendered image is optional
            logger.warning("Translated image rendering skipped: %s", exc)

    # Determine backward-compatible vietnamese_text for mobile client
    if detected_lang.lower() == "vi":
        vietnamese_text = extracted_text
    elif resolved_target.lower() == "vi":
        vietnamese_text = translated_text or extracted_text
    else:
        vietnamese_text = extracted_text or translated_text

    elapsed_ms = (time.monotonic() - t0) * 1000
    vram_tracker.record_warm_inference("rapidocr", ocr_ms)

    return OCRResponse(
        extracted_text=extracted_text,
        detected_language=detected_lang or "en",
        target_language=resolved_target,
        translated_text=translated_text,
        boxes=text_boxes,
        lines=lines,
        blocks=response_blocks,
        image_width=image_width,
        image_height=image_height,
        elapsed_ms=round(elapsed_ms, 2),
        vietnamese_text=vietnamese_text,
        translated_image_base64=translated_image_base64,
        translated_image_format="png",
    )
