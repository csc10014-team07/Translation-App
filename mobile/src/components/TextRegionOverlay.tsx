import React from 'react';
import { StyleSheet, View } from 'react-native';
import type { OCRBox } from '../services/api';
import { cameraColors } from '../theme/colors';
import { s } from '../utils/scale';

interface Props {
  boxes: OCRBox[];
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
        const left = offsetX + box.left * scale;
        const top = offsetY + box.top * scale;
        const boxWidth = (box.right - box.left) * scale;
        const boxHeight = (box.bottom - box.top) * scale;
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
