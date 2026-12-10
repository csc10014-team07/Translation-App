import React, { useMemo, useRef, useState } from 'react';
import {
  Image,
  LayoutChangeEvent,
  PanResponder,
  StyleSheet,
  View,
} from 'react-native';
import { cameraColors } from '../theme/colors';
import { s } from '../utils/scale';
import {
  MIN_REGION_SIZE,
  Region,
  clampRegion,
  containedRect,
} from '../utils/regionMath';

type Handle = 'move' | 'tl' | 'tr' | 'bl' | 'br';

/** Vùng chạm của tay cầm (dp) — lớn hơn chấm hiển thị để dễ kéo. */
const HANDLE_HIT = 44;
/** Chấm hiển thị ở 4 góc (dp). */
const HANDLE_DOT = 16;
const MIN_PHOTO_SIZE = 1;

interface Props {
  /** Ảnh đã chụp / đã chọn. */
  uri: string;
  /** Kích thước thật của ảnh (px) — cần để map khung chọn sang toạ độ ảnh. */
  imageWidth?: number;
  imageHeight?: number;
  /** Vùng đang chọn, toạ độ chuẩn hoá 0..1. */
  region: Region;
  /** Gọi liên tục trong lúc kéo; giá trị đã được kẹp trong ảnh. */
  onChange: (region: Region) => void;
}

/**
 * Ảnh chụp + khung chọn vùng kéo được (PanResponder, không cần native module).
 *
 * Toạ độ trả ra luôn chuẩn hoá 0..1 theo ảnh GỐC, không theo khung hiển thị,
 * nên backend crop đúng dù ảnh được co giãn `contain` để vừa màn hình.
 */
export default function RegionSelector({
  uri,
  imageWidth = 0,
  imageHeight = 0,
  region,
  onChange,
}: Props) {
  const [container, setContainer] = useState({ width: 0, height: 0 });

  const regionRef = useRef(region);
  regionRef.current = region;
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const startRef = useRef<{ region: Region; handle: Handle } | null>(null);

  const hasPhotoSize =
    imageWidth >= MIN_PHOTO_SIZE && imageHeight >= MIN_PHOTO_SIZE;
  const rect = hasPhotoSize
    ? containedRect(container.width, container.height, imageWidth, imageHeight)
    : {
        left: 0,
        top: 0,
        width: container.width,
        height: container.height,
      };

  // dùng trong gesture handler (đọc qua ref để PanResponder chỉ tạo 1 lần)
  const rectRef = useRef(rect);
  rectRef.current = rect;

  const responders = useMemo(() => {
    const apply = (handle: Handle, dx: number, dy: number): Region => {
      const start = startRef.current;
      const layout = rectRef.current;
      if (!start || layout.width <= 0 || layout.height <= 0) {
        return regionRef.current;
      }

      // px kéo → tỉ lệ so với ảnh hiển thị
      const ddx = dx / layout.width;
      const ddy = dy / layout.height;
      const base = start.region;

      if (handle === 'move') {
        const width = base.x1 - base.x0;
        const height = base.y1 - base.y0;
        const x0 = Math.min(Math.max(base.x0 + ddx, 0), 1 - width);
        const y0 = Math.min(Math.max(base.y0 + ddy, 0), 1 - height);
        return { x0, y0, x1: x0 + width, y1: y0 + height };
      }

      let { x0, y0, x1, y1 } = base;
      if (handle === 'tl' || handle === 'bl') {
        x0 = Math.min(Math.max(base.x0 + ddx, 0), base.x1 - MIN_REGION_SIZE);
      }
      if (handle === 'tr' || handle === 'br') {
        x1 = Math.min(Math.max(base.x1 + ddx, base.x0 + MIN_REGION_SIZE), 1);
      }
      if (handle === 'tl' || handle === 'tr') {
        y0 = Math.min(Math.max(base.y0 + ddy, 0), base.y1 - MIN_REGION_SIZE);
      }
      if (handle === 'bl' || handle === 'br') {
        y1 = Math.min(Math.max(base.y1 + ddy, base.y0 + MIN_REGION_SIZE), 1);
      }
      return clampRegion({ x0, y0, x1, y1 });
    };

    const make = (handle: Handle) =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: () => true,
        onPanResponderTerminationRequest: () => false,
        onPanResponderGrant: () => {
          startRef.current = { region: regionRef.current, handle };
        },
        onPanResponderMove: (_event, gesture) => {
          onChangeRef.current(apply(handle, gesture.dx, gesture.dy));
        },
        onPanResponderRelease: () => {
          startRef.current = null;
        },
        onPanResponderTerminate: () => {
          startRef.current = null;
        },
      });

    return {
      move: make('move'),
      tl: make('tl'),
      tr: make('tr'),
      bl: make('bl'),
      br: make('br'),
    };
  }, []);

  const handleLayout = (event: LayoutChangeEvent) => {
    const { width, height } = event.nativeEvent.layout;
    setContainer({ width, height });
  };

  const left = rect.left + region.x0 * rect.width;
  const top = rect.top + region.y0 * rect.height;
  const boxWidth = (region.x1 - region.x0) * rect.width;
  const boxHeight = (region.y1 - region.y0) * rect.height;
  const hidden = rect.width <= 0 || rect.height <= 0;

  return (
    <View style={styles.root} onLayout={handleLayout}>
      {!hidden && (
        <>
          <Image
            source={{ uri }}
            style={{
              position: 'absolute',
              left: rect.left,
              top: rect.top,
              width: rect.width,
              height: rect.height,
            }}
            resizeMode="contain"
          />

          {/* Làm mờ phần ngoài vùng chọn để mắt tập trung vào vùng đang chọn. */}
          <View
            pointerEvents="none"
            style={[styles.dim, { left: rect.left, top: rect.top, width: rect.width, height: top - rect.top }]}
          />
          <View
            pointerEvents="none"
            style={[
              styles.dim,
              {
                left: rect.left,
                top: top + boxHeight,
                width: rect.width,
                height: rect.top + rect.height - (top + boxHeight),
              },
            ]}
          />
          <View
            pointerEvents="none"
            style={[styles.dim, { left: rect.left, top, width: left - rect.left, height: boxHeight }]}
          />
          <View
            pointerEvents="none"
            style={[
              styles.dim,
              {
                left: left + boxWidth,
                top,
                width: rect.left + rect.width - (left + boxWidth),
                height: boxHeight,
              },
            ]}
          />

          {/* Vùng kéo để di chuyển cả khung. */}
          <View
            {...responders.move.panHandlers}
            style={[styles.moveArea, { left, top, width: boxWidth, height: boxHeight }]}
            accessible
            accessibilityRole="adjustable"
            accessibilityLabel="Vùng chọn để dịch"
            accessibilityValue={{
              text: `${Math.round((region.x1 - region.x0) * 100)}% x ${Math.round(
                (region.y1 - region.y0) * 100,
              )}% khung hình`,
            }}
          />

          <View
            pointerEvents="none"
            style={[styles.frame, { left, top, width: boxWidth, height: boxHeight }]}
          />

          {(
            [
              ['tl', left, top],
              ['tr', left + boxWidth, top],
              ['bl', left, top + boxHeight],
              ['br', left + boxWidth, top + boxHeight],
            ] as const
          ).map(([handle, hx, hy]) => (
            <View
              key={handle}
              {...responders[handle].panHandlers}
              style={[
                styles.handleHit,
                { left: hx - s(HANDLE_HIT) / 2, top: hy - s(HANDLE_HIT) / 2 },
              ]}
              accessible={false}
            >
              <View style={styles.handleDot} />
            </View>
          ))}
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: cameraColors.background,
  },
  dim: {
    position: 'absolute',
    backgroundColor: cameraColors.imageOverlay,
  },
  moveArea: {
    position: 'absolute',
  },
  frame: {
    position: 'absolute',
    borderWidth: 2,
    borderColor: cameraColors.frameYellow,
    borderRadius: s(6),
  },
  handleHit: {
    position: 'absolute',
    width: s(HANDLE_HIT),
    height: s(HANDLE_HIT),
    alignItems: 'center',
    justifyContent: 'center',
  },
  handleDot: {
    width: s(HANDLE_DOT),
    height: s(HANDLE_DOT),
    borderRadius: s(HANDLE_DOT) / 2,
    backgroundColor: cameraColors.frameYellow,
    borderWidth: 2,
    borderColor: cameraColors.frameWhite,
  },
});
