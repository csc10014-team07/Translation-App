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
 * One overlay box per translated paragraph.
 *
 * A block already carries the union box of its source lines and the translation
 * of the whole sentence, so drawing the block keeps a wrapped paragraph
 * together instead of cutting it into one chip per line. Older responses have
 * no ``blocks``; those fall back to the detected lines.
 */
export function buildParagraphOverlays(source: OcrOverlaySource): OverlayLine[] {
  const { lines, blocks } = source;
  if (blocks.length > 0) {
    return blocks.map((block) => ({
      text: block.text,
      translated_text: block.translated_text,
      points: block.points,
      left: block.left,
      top: block.top,
      right: block.right,
      bottom: block.bottom,
      line_indices: block.line_indices,
    }));
  }
  return lines;
}
