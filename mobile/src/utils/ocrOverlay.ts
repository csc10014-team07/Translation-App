import type { OCRBlock, OCRLine } from '../services/api';

/** A detected line, a paragraph block, or the whole image as one region. */
export type OverlayLine = OCRLine & { line_indices?: number[] };

interface OcrOverlaySource {
  text: string;
  lines: OCRLine[];
  blocks: OCRBlock[];
  imageWidth: number;
  imageHeight: number;
}

/**
 * Collapse every recognized line into one box covering the whole image.
 *
 * The camera review used to draw one chip per detected line, which turned a
 * photo of a page into a grid of small boxes. A single box keeps the full
 * translation together and leaves the photo readable underneath.
 */
export function buildWholeImageOverlay(
  source: OcrOverlaySource,
): OverlayLine | null {
  const { imageWidth, imageHeight, lines, blocks } = source;
  if (imageWidth <= 0 || imageHeight <= 0) return null;
  if (lines.length === 0 && blocks.length === 0) return null;

  const translated = (blocks.length > 0 ? blocks : lines)
    .map((part) => part.translated_text.trim())
    .filter(Boolean)
    .join(' ');

  // Font sizing scales from the number of source lines represented by the box,
  // so a dense page keeps the translation at or below the original text size.
  const lineCount = Math.max(
    lines.length,
    blocks.reduce((total, block) => total + block.line_indices.length, 0),
    1,
  );

  return {
    text: source.text,
    translated_text: translated,
    points: [
      [0, 0],
      [imageWidth, 0],
      [imageWidth, imageHeight],
      [0, imageHeight],
    ],
    left: 0,
    top: 0,
    right: imageWidth,
    bottom: imageHeight,
    line_indices: Array.from({ length: lineCount }, (_, index) => index),
  };
}
