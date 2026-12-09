import React, { useState } from 'react';
import {
  Image,
  LayoutChangeEvent,
  Pressable,
  StyleSheet,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import type { CapturedImage } from '../store/translationStore';
import { strings } from '../constants/strings';
import { useTheme } from '../theme/ThemeProvider';
import { cameraColors } from '../theme/colors';
import ThemedText from '../theme/ThemedText';
import TranslatedTextOverlay from './TranslatedTextOverlay';
import { buildWholeImageOverlay } from '../utils/ocrOverlay';
import { s, vs, ms } from '../utils/scale';

/** Chiều cao tối đa vùng ảnh để thẻ kết quả không chiếm hết màn hình. */
const MAX_IMAGE_HEIGHT = 420;

interface Props {
  image: CapturedImage;
  /** Chuyển sang xem bản dịch dạng văn bản. */
  onShowText: () => void;
}

/**
 * Thẻ kết quả dạng ảnh: ảnh đã chụp + một khung bản dịch phủ toàn ảnh.
 * Dùng ở màn Dịch khi người dùng chọn kết quả quét ảnh = "Ảnh".
 */
export default function ImageResultCard({ image, onShowText }: Props) {
  const { colors } = useTheme();
  const [width, setWidth] = useState(0);
  // One box for the whole photo instead of one chip per recognized line.
  const wholeImageLine = buildWholeImageOverlay(image);

  const ratio =
    image.imageWidth > 0 && image.imageHeight > 0
      ? image.imageWidth / image.imageHeight
      : 4 / 3;
  const maxHeight = vs(MAX_IMAGE_HEIGHT);
  const height = width > 0 ? Math.min(width / ratio, maxHeight) : maxHeight / 2;

  const handleLayout = (e: LayoutChangeEvent) => {
    const next = e.nativeEvent.layout.width;
    setWidth((prev) => (prev === next ? prev : next));
  };

  return (
    <View
      style={[
        styles.card,
        { backgroundColor: colors.surface, borderColor: colors.border },
      ]}
    >
      <View style={styles.headerRow}>
        <ThemedText style={[styles.title, { color: colors.primary }]}>
          {strings.home.imageResultTitle}
        </ThemedText>
        <Pressable
          onPress={onShowText}
          accessibilityRole="button"
          accessibilityLabel={strings.accessibility.toggleResultView}
          hitSlop={s(6)}
          style={({ pressed }) => [styles.toggle, { opacity: pressed ? 0.7 : 1 }]}
        >
          <Ionicons name="text-outline" size={ms(18)} color={colors.primary} />
          <ThemedText style={[styles.toggleLabel, { color: colors.primary }]}>
            {strings.home.showTextResult}
          </ThemedText>
        </Pressable>
      </View>

      <View
        onLayout={handleLayout}
        style={[styles.imageWrap, { height, marginTop: vs(12) }]}
      >
        <Image
          source={{ uri: image.uri }}
          style={StyleSheet.absoluteFill}
          resizeMode="contain"
        />
        {wholeImageLine ? (
          <TranslatedTextOverlay
            lines={[wholeImageLine]}
            imageWidth={image.imageWidth}
            imageHeight={image.imageHeight}
            containerWidth={width}
            containerHeight={height}
          />
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderRadius: s(24),
    borderWidth: 1,
    padding: s(22),
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  title: {
    fontSize: ms(13),
    fontWeight: '700',
  },
  toggle: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: s(6),
    paddingVertical: vs(4),
    paddingLeft: s(8),
  },
  toggleLabel: {
    fontSize: ms(14),
    fontWeight: '700',
  },
  imageWrap: {
    width: '100%',
    borderRadius: s(14),
    overflow: 'hidden',
    backgroundColor: cameraColors.background,
  },
});
