"""OCR Schemas for request and response data models."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class OCRResponse(BaseModel):
    """Response returned by POST /api/ocr."""

    extracted_text: str = Field(
        ...,
        description=(
            "Raw text extracted from the image by the TranslateGemma vision "
            "encoder (empty string when the photo has no readable text)."
        ),
    )
    detected_language: str = Field(
        default="en",
        description="Language of the extracted text (vi, en, zh, ja, etc.).",
    )
    target_language: str = Field(
        default="en",
        description="Target language for translation.",
    )
    translated_text: str = Field(
        default="",
        description=(
            "Context-aware translated text produced by TranslateGemma. Empty "
            "unless the request set include_translation=true."
        ),
    )
    boxes: list[Any] = Field(
        default_factory=list,
        description=(
            "Deprecated: always empty. The vision encoder returns text only, "
            "so no bounding boxes are produced."
        ),
    )
    elapsed_ms: float = Field(
        default=0.0,
        description="Total processing latency in milliseconds.",
    )
    vietnamese_text: str = Field(
        default="",
        description="Legacy field providing Vietnamese text for mobile client compatibility.",
    )
