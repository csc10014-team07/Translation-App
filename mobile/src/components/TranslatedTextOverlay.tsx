import React from 'react';
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type ViewStyle,
} from 'react-native';
import type { OCRLine } from '../services/api';
import { strings } from '../constants/strings';
import { cameraColors } from '../theme/colors';
import { getOcrBoxLayout } from '../utils/ocrBox';
import { s } from '../utils/scale';

/** A line, or a paragraph block that still carries its line indexes. */
type OverlayLine = OCRLine & { line_indices?: number[] };

interface Props {
  lines: OverlayLine[];
  imageWidth: number;
  imageHeight: number;
  containerWidth: number;
  containerHeight: number;
  /** Có thể bỏ trống khi lớp phủ chỉ để hiển thị (không cần chạm). */
  onPressLine?: (line: OverlayLine) => void;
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
        const { left, top, width: boxWidth, height: boxHeight, angle } =
          getOcrBoxLayout(line, scale, offsetX, offsetY);
        if (boxWidth <= 0 || boxHeight <= 0) return null;

        const translated = line.translated_text.trim();
        // A block is one sentence spread over several source lines; scale the
        // chip font from the source line count so the translation stays at or
        // below the original text size instead of growing with the union box.
        const sourceLines = line.line_indices?.length ?? 1;
        const fontSize = Math.max(9, Math.min((boxHeight / sourceLines) * 0.52, 26));
        const lineHeight = fontSize * 1.18;
        const maxLines = Math.max(1, Math.floor((boxHeight - s(4)) / lineHeight));

        const boxStyle: StyleProp<ViewStyle> = [
          styles.hitArea,
          {
            left,
            top,
            width: boxWidth,
            height: boxHeight,
            transform: angle ? [{ rotate: `${angle}deg` }] : undefined,
          },
        ];

        const content =
          translated.length > 0 ? (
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
          );

        if (!onPressLine) {
          return (
            <View key={`ocr-line-${index}`} style={boxStyle}>
              {content}
            </View>
          );
        }

        return (
          <Pressable
            key={`ocr-line-${index}`}
            onPress={() => onPressLine(line)}
            accessibilityRole="button"
            accessibilityLabel={`${strings.accessibility.ocrLine} ${line.text}`}
            style={boxStyle}
          >
            {content}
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
