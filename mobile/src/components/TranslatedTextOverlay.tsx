import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { OCRLine } from '../services/api';
import { strings } from '../constants/strings';
import { cameraColors } from '../theme/colors';
import { s } from '../utils/scale';

interface Props {
  lines: OCRLine[];
  imageWidth: number;
  imageHeight: number;
  containerWidth: number;
  containerHeight: number;
  onPressLine: (line: OCRLine) => void;
}

/** Rotation of the first text edge, so tilted signs stay readable. */
function boxAngle(points: number[][]): number {
  if (!Array.isArray(points) || points.length < 2) return 0;
  const [topLeft, topRight] = points;
  if (!Array.isArray(topLeft) || !Array.isArray(topRight)) return 0;
  const angle = (Math.atan2(topRight[1] - topLeft[1], topRight[0] - topLeft[0]) * 180) / Math.PI;
  return Math.abs(angle) >= 2 ? angle : 0;
}

export default function TranslatedTextOverlay({
  lines,
  imageWidth,
  imageHeight,
  containerWidth,
  containerHeight,
  onPressLine,
}: Props) {
  if (
    !imageWidth ||
    !imageHeight ||
    !containerWidth ||
    !containerHeight ||
    lines.length === 0
  ) {
    return null;
  }

  const scale = Math.min(containerWidth / imageWidth, containerHeight / imageHeight);
  const offsetX = (containerWidth - imageWidth * scale) / 2;
  const offsetY = (containerHeight - imageHeight * scale) / 2;

  return (
    <View pointerEvents="box-none" style={StyleSheet.absoluteFill}>
      {lines.map((line, index) => {
        const left = offsetX + line.left * scale;
        const top = offsetY + line.top * scale;
        const boxWidth = (line.right - line.left) * scale;
        const boxHeight = (line.bottom - line.top) * scale;
        if (boxWidth <= 0 || boxHeight <= 0) return null;

        const translated = line.translated_text.trim();
        const angle = boxAngle(line.points);
        const fontSize = Math.max(9, Math.min(boxHeight * 0.52, 26));
        const lineHeight = fontSize * 1.18;
        const maxLines = Math.max(1, Math.floor((boxHeight - s(4)) / lineHeight));

        return (
          <Pressable
            key={`ocr-line-${index}`}
            onPress={() => onPressLine(line)}
            accessibilityRole="button"
            accessibilityLabel={`${strings.accessibility.ocrLine} ${line.text}`}
            style={[
              styles.hitArea,
              {
                left,
                top,
                width: boxWidth,
                height: boxHeight,
                transform: angle ? [{ rotate: `${angle}deg` }] : undefined,
              },
            ]}
          >
            {translated.length > 0 ? (
              <View style={styles.translationChip}>
                <Text
                  style={[styles.translationText, { fontSize, lineHeight }]}
                  numberOfLines={maxLines}
                  ellipsizeMode="tail"
                >
                  {translated}
                </Text>
              </View>
            ) : (
              <View style={styles.outline} />
            )}
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  hitArea: {
    position: 'absolute',
    justifyContent: 'center',
    overflow: 'hidden',
    borderRadius: s(3),
  },
  translationChip: {
    flex: 1,
    justifyContent: 'center',
    paddingHorizontal: s(4),
    borderRadius: s(4),
    borderWidth: s(1),
    borderColor: cameraColors.translationBorder,
    backgroundColor: cameraColors.translationBg,
    overflow: 'hidden',
  },
  translationText: {
    color: cameraColors.translationText,
    fontWeight: '700',
  },
  outline: {
    flex: 1,
    borderWidth: s(2),
    borderRadius: s(4),
    borderColor: cameraColors.ocrBoxBorder,
    backgroundColor: cameraColors.ocrBoxFill,
  },
});
