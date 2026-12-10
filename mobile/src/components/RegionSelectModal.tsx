import React, { useEffect, useState } from 'react';
import { Modal, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import RegionSelector from './RegionSelector';
import PrimaryButton from './PrimaryButton';
import OutlineButton from './OutlineButton';
import ThemedText from '../theme/ThemedText';
import { cameraColors } from '../theme/colors';
import { strings } from '../constants/strings';
import { s, vs, ms } from '../utils/scale';
import { Region, defaultRegion } from '../utils/regionMath';

interface Props {
  visible: boolean;
  /** Ảnh đang chờ chọn vùng (null khi đóng). */
  uri: string | null;
  imageWidth?: number;
  imageHeight?: number;
  /** Nhãn nút huỷ — "Chụp lại" ở camera, "Chọn ảnh khác" khi lấy từ thư viện. */
  cancelLabel: string;
  onCancel: () => void;
  /** `null` = dịch cả ảnh, bỏ qua bước crop. */
  onConfirm: (region: Region | null) => void;
  busy?: boolean;
}

/**
 * Lớp phủ chọn vùng dùng chung: hiện ảnh vừa chụp, cho kéo khung, rồi trả về
 * vùng đã chọn (chuẩn hoá 0..1) hoặc `null` nếu người dùng muốn dịch cả ảnh.
 */
export default function RegionSelectModal({
  visible,
  uri,
  imageWidth,
  imageHeight,
  cancelLabel,
  onCancel,
  onConfirm,
  busy = false,
}: Props) {
  const insets = useSafeAreaInsets();
  const [region, setRegion] = useState<Region>(defaultRegion);

  // Mỗi ảnh mới bắt đầu với khung giữa ảnh, không giữ khung của ảnh trước.
  useEffect(() => {
    if (visible) setRegion(defaultRegion());
  }, [visible, uri]);

  return (
    <Modal
      visible={visible}
      animationType="slide"
      onRequestClose={onCancel}
      statusBarTranslucent
    >
      <View
        style={[
          styles.root,
          { paddingTop: insets.top + vs(14), paddingBottom: insets.bottom + vs(16) },
        ]}
      >
        <View style={styles.header}>
          <View style={styles.headerRow}>
            <Ionicons
              name="scan-outline"
              size={ms(20)}
              color={cameraColors.frameYellow}
            />
            <ThemedText style={styles.title}>
              {strings.regionSelect.title}
            </ThemedText>
          </View>
          <ThemedText style={styles.hint}>{strings.regionSelect.hint}</ThemedText>
        </View>

        <View style={styles.canvas}>
          {uri ? (
            <RegionSelector
              uri={uri}
              imageWidth={imageWidth}
              imageHeight={imageHeight}
              region={region}
              onChange={setRegion}
            />
          ) : null}
        </View>

        <View style={styles.actions}>
          <PrimaryButton
            label={strings.regionSelect.confirm}
            iconLeft="scan"
            onPress={() => onConfirm(region)}
            disabled={busy}
          />
          <View style={{ height: vs(10) }} />
          <OutlineButton
            label={strings.regionSelect.wholeImage}
            iconLeft="image-outline"
            tone="dark"
            onPress={() => onConfirm(null)}
            disabled={busy}
          />
          <View style={{ height: vs(10) }} />
          <OutlineButton
            label={cancelLabel}
            iconLeft="refresh"
            tone="dark"
            onPress={onCancel}
            disabled={busy}
          />
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: cameraColors.background,
  },
  header: {
    paddingHorizontal: s(21),
    paddingBottom: vs(12),
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
  },
  title: {
    marginLeft: s(8),
    fontSize: ms(19),
    fontWeight: '700',
    color: cameraColors.text,
  },
  hint: {
    marginTop: vs(6),
    fontSize: ms(14),
    lineHeight: ms(20),
    color: cameraColors.descText,
  },
  canvas: {
    flex: 1,
    marginHorizontal: s(12),
    marginBottom: vs(14),
    borderRadius: s(14),
    overflow: 'hidden',
  },
  actions: {
    paddingHorizontal: s(21),
  },
});
