import React from 'react';
import { StyleSheet, View } from 'react-native';
import type { OCRBox } from '../services/api';
import { cameraColors } from '../theme/colors';
import { getOcrBoxLayout } from '../utils/ocrBox';
import { s } from '../utils/scale';

/** Only the geometry is drawn, so a line or a whole-image region works too. */
type BoxLike = Pick<OCRBox, 'points' | 'left' | 'top' | 'right' | 'bottom'>;

interface Props {
  boxes: BoxLike[];
  imageWidth: number;
  imageHeight: number;
  containerWidth: number;
  containerHeight: number;
}

export default function TextRegionOverlay({
  boxes,
  imageWidth,
  imageHeight,
  containerWidth,
  containerHeight,
}: Props) {
  if (
    !imageWidth ||
    !imageHeight ||
    !containerWidth ||
    !containerHeight ||
    boxes.length === 0
  ) {
    return null;
  }

  const width = containerWidth;
  const height = containerHeight;

  const scale = Math.min(width / imageWidth, height / imageHeight);
  const offsetX = (width - imageWidth * scale) / 2;
  const offsetY = (height - imageHeight * scale) / 2;

  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {boxes.map((box, index) => {
        const { left, top, width: boxWidth, height: boxHeight, angle } =
          getOcrBoxLayout(box, scale, offsetX, offsetY);
        if (boxWidth <= 0 || boxHeight <= 0) {
          return null;
        }
        return (
          <View
            key={`ocr-box-${index}`}
            style={[
              styles.box,
              {
                left,
                top,
                width: boxWidth,
                height: boxHeight,
                transform: angle ? [{ rotate: `${angle}deg` }] : undefined,
              },
            ]}
          />
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  box: {
    position: 'absolute',
    borderWidth: s(2),
    borderRadius: s(4),
    borderColor: cameraColors.ocrBoxBorder,
    backgroundColor: cameraColors.ocrBoxFill,
  },
});
