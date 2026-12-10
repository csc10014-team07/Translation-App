/**
 * Toán học cho bước chọn vùng ảnh trước khi OCR.
 *
 * Mọi toạ độ đều CHUẨN HOÁ trong khoảng 0..1 so với cạnh ảnh gốc, nhờ vậy
 * cùng một `Region` dùng được cho cả ảnh xem trước (co giãn) lẫn ảnh thật gửi
 * lên backend — backend nhân lại với kích thước thật để crop.
 */

export interface Region {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** Cạnh nhỏ nhất của vùng chọn (5% cạnh ảnh) — chặn kéo khung về 0. */
export const MIN_REGION_SIZE = 0.05;

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

/** Vùng mặc định: khung giữa ảnh, rộng 80% và cao 70%. */
export function defaultRegion(): Region {
  return { x0: 0.1, y0: 0.15, x1: 0.9, y1: 0.85 };
}

/** Kẹp vùng vào trong ảnh và giữ cạnh tối thiểu. */
export function clampRegion(region: Region): Region {
  const x0 = clamp(region.x0, 0, 1 - MIN_REGION_SIZE);
  const y0 = clamp(region.y0, 0, 1 - MIN_REGION_SIZE);
  const x1 = clamp(region.x1, x0 + MIN_REGION_SIZE, 1);
  const y1 = clamp(region.y1, y0 + MIN_REGION_SIZE, 1);
  return { x0, y0, x1, y1 };
}

/** True khi vùng phủ gần kín ảnh — lúc đó gửi "dịch cả ảnh" sẽ gọn hơn. */
export function isWholeImage(region: Region): boolean {
  return (
    region.x0 <= 0.001 &&
    region.y0 <= 0.001 &&
    region.x1 >= 0.999 &&
    region.y1 >= 0.999
  );
}

/**
 * Chuỗi gửi backend: `x0,y0,x1,y1` với 4 chữ số thập phân. Backend
 * (`/api/ocr`) parse lại rồi crop bằng PIL.
 */
export function regionToParam(region: Region): string {
  const r = clampRegion(region);
  return [r.x0, r.y0, r.x1, r.y1].map((v) => v.toFixed(4)).join(',');
}

/**
 * Kích thước ảnh hiển thị theo kiểu `contain` trong khung `container`.
 * Ảnh giữ đúng tỉ lệ và được căn giữa; phần thừa là viền.
 */
export interface ContainedRect {
  width: number;
  height: number;
  left: number;
  top: number;
}

export function containedRect(
  containerWidth: number,
  containerHeight: number,
  imageWidth: number,
  imageHeight: number,
): ContainedRect {
  if (
    containerWidth <= 0 ||
    containerHeight <= 0 ||
    imageWidth <= 0 ||
    imageHeight <= 0
  ) {
    return { width: 0, height: 0, left: 0, top: 0 };
  }

  const scale = Math.min(
    containerWidth / imageWidth,
    containerHeight / imageHeight,
  );
  const width = imageWidth * scale;
  const height = imageHeight * scale;
  return {
    width,
    height,
    left: (containerWidth - width) / 2,
    top: (containerHeight - height) / 2,
  };
}
