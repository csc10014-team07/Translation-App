"""OCR Schemas for request and response data models."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class OCRLine(BaseModel):
    """One recognized text region and its translation."""

    text: str = Field(default="", description="Text recognized inside this region.")
    translated_text: str = Field(
        default="", description="Translation of this specific text region."
    )
    points: list[Any] = Field(
        default_factory=list,
        description="Four corners in pixel coordinates (TL, TR, BR, BL).",
    )
    left: float = Field(default=0.0, description="Left bound in image pixels.")
    top: float = Field(default=0.0, description="Top bound in image pixels.")
    right: float = Field(default=0.0, description="Right bound in image pixels.")
    bottom: float = Field(default=0.0, description="Bottom bound in image pixels.")


class OCRBlock(BaseModel):
    """One paragraph of text lines translated as a whole sentence."""

    text: str = Field(default="", description="Recognized text of every line in the block.")
    translated_text: str = Field(
        default="", description="Translation of the whole block, not of a single line."
    )
    points: list[Any] = Field(
        default_factory=list,
        description="Four corners in pixel coordinates (TL, TR, BR, BL).",
    )
    left: float = Field(default=0.0, description="Left bound in image pixels.")
    top: float = Field(default=0.0, description="Top bound in image pixels.")
    right: float = Field(default=0.0, description="Right bound in image pixels.")
    bottom: float = Field(default=0.0, description="Bottom bound in image pixels.")
    line_indices: list[int] = Field(
        default_factory=list,
        description="Indexes of the per-line regions covered by this block.",
    )


class OCRResponse(BaseModel):
    """Response returned by POST /api/ocr."""

    extracted_text: str = Field(..., description="Raw text extracted by RapidOCR.")
    detected_language: str = Field(
        default="en",
        description="Auto-detected language of extracted text (vi, en, zh, ja, etc.).",
    )
    target_language: str = Field(
        default="en",
        description="Target language for translation.",
    )
    translated_text: str = Field(
        default="",
        description="Context-aware translated text produced by TranslateGemma.",
    )
    boxes: list[Any] = Field(
        default_factory=list,
        description="Bounding boxes for detected text regions (4-corner rectangles).",
    )
    lines: list[OCRLine] = Field(
        default_factory=list,
        description="Per-region recognized text and translation for overlay rendering.",
    )
    blocks: list[OCRBlock] = Field(
        default_factory=list,
        description=(
            "Paragraph blocks: consecutive lines translated together so a sentence "
            "wrapped over two lines is not split. Render one chip per block."
        ),
    )
    image_width: int = Field(
        default=0,
        description="Width of the source image in pixels (for overlay scaling).",
    )
    image_height: int = Field(
        default=0,
        description="Height of the source image in pixels (for overlay scaling).",
    )
    elapsed_ms: float = Field(
        default=0.0,
        description="Total processing latency in milliseconds.",
    )
    translated_image_base64: str = Field(
        default="",
        description=(
            "PNG of the source image with the original text inpainted out and the "
            "translation rendered in the same boxes, base64 encoded. Empty when "
            "rendering is unavailable."
        ),
    )
    translated_image_format: str = Field(
        default="png",
        description="Format of translated_image_base64.",
    )
    vietnamese_text: str = Field(
        default="",
        description="Legacy field providing Vietnamese text for mobile client compatibility.",
    )
