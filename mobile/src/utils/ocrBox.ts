import type { OCRBox, OCRLine } from '../services/api';

export interface OcrBoxLayout {
  left: number;
  top: number;
  width: number;
  height: number;
  angle: number;
}

type OcrBoxLike = Pick<OCRBox | OCRLine, 'points' | 'left' | 'top' | 'right' | 'bottom'>;

function isValidPoint(point: unknown): point is number[] {
  return (
    Array.isArray(point) &&
    point.length >= 2 &&
    Number.isFinite(point[0]) &&
    Number.isFinite(point[1])
  );
}

/**
 * Fit an overlay rectangle to a (possibly rotated) OCR quadrilateral.
 *
 * RapidOCR returns four corners in reading order. The axis-aligned
 * `left/top/right/bottom` bounds of a tilted line are much taller than the
 * line itself, so using them makes translation chips huge and overlapping.
 * This uses the TL→TR / TL→BL edge lengths and the quadrilateral centre
 * instead, then rotates around that centre.
 */
export function getOcrBoxLayout(
  box: OcrBoxLike,
  scale: number,
  offsetX: number,
  offsetY: number,
): OcrBoxLayout {
  const fallback: OcrBoxLayout = {
    left: offsetX + box.left * scale,
    top: offsetY + box.top * scale,
    width: (box.right - box.left) * scale,
    height: (box.bottom - box.top) * scale,
    angle: 0,
  };

  const points = box.points;
  if (!Array.isArray(points) || points.length < 4) return fallback;
  const [topLeft, topRight, bottomRight, bottomLeft] = points;
  if (
    !isValidPoint(topLeft) ||
    !isValidPoint(topRight) ||
    !isValidPoint(bottomRight) ||
    !isValidPoint(bottomLeft)
  ) {
    return fallback;
  }

  const width = Math.hypot(topRight[0] - topLeft[0], topRight[1] - topLeft[1]) * scale;
  const height = Math.hypot(bottomLeft[0] - topLeft[0], bottomLeft[1] - topLeft[1]) * scale;
  if (width <= 0 || height <= 0) return fallback;

  const centerX =
    (topLeft[0] + topRight[0] + bottomRight[0] + bottomLeft[0]) / 4;
  const centerY =
    (topLeft[1] + topRight[1] + bottomRight[1] + bottomLeft[1]) / 4;
  const rawAngle =
    (Math.atan2(
      topRight[1] - topLeft[1],
      topRight[0] - topLeft[0],
    ) *
      180) /
    Math.PI;

  return {
    left: offsetX + centerX * scale - width / 2,
    top: offsetY + centerY * scale - height / 2,
    width,
    height,
    angle: Math.abs(rawAngle) >= 2 ? rawAngle : 0,
  };
}
