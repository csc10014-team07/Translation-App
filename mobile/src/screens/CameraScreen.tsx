import React, { useState, useCallback, useRef, useEffect } from 'react';
import {
  View,
  Image,
  Pressable,
  ActivityIndicator,
  AppState,
  Linking,
  LayoutChangeEvent,
  StyleSheet,
  ScrollView,
  AccessibilityInfo,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { CameraView, useCameraPermissions } from 'expo-camera';
import * as ImagePicker from 'expo-image-picker';
import * as Clipboard from 'expo-clipboard';
import { Ionicons } from '@expo/vector-icons';
import type { CameraScreenProps } from '../navigation/types';
import { useTheme } from '../theme/ThemeProvider';
import { cameraColors } from '../theme/colors';
import ThemedText from '../theme/ThemedText';
import IconCircleButton from '../components/IconCircleButton';
import CornerFrame from '../components/CornerFrame';
import PrimaryButton from '../components/PrimaryButton';
import OutlineButton from '../components/OutlineButton';
import { strings } from '../constants/strings';
import { useTranslationStore, isNetworkError } from '../store/translationStore';
import { s, vs, ms, SCREEN_HEIGHT } from '../utils/scale';

type CamState = 'ready' | 'processing' | 'result' | 'error' | 'noPermission';

/** Khoảng cách đáy khung ngắm theo từng trạng thái (dp). */
const FRAME_BOTTOM: Record<CamState, number> = {
  ready: 165,
  processing: 130,
  result: 220,
  error: 165,
  noPermission: 165,
};

/** Màu khung ngắm theo từng trạng thái. */
const FRAME_COLOR: Record<CamState, string> = {
  ready: cameraColors.frameWhite,
  processing: cameraColors.frameYellow,
  result: cameraColors.frameWhite,
  error: cameraColors.frameRed,
  noPermission: cameraColors.frameWhite,
};

export default function CameraScreen({ navigation }: CameraScreenProps) {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();

  // ── Quyền camera ──
  const [permission, requestPermission, getPermission] = useCameraPermissions();

  const [camState, setCamState] = useState<CamState>('ready');
  const [torchOn, setTorchOn] = useState(false);
  const [capturedUri, setCapturedUri] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string>(strings.camera.failHint);
  // Chiều cao thực tế của thanh/panel dưới (đo bằng onLayout) để khung ngắm
  // không chồng lên trên máy thấp hoặc khi chữ hệ thống phóng to.
  const [bottomOverlayHeight, setBottomOverlayHeight] = useState(0);
  const [imageLayout, setImageLayout] = useState<{ w: number; h: number } | null>(null);
  const [overlayMode, setOverlayMode] = useState<'translated' | 'original' | 'off'>('translated');
  const [copiedHint, setCopiedHint] = useState(false);

  const scanImage = useTranslationStore((st) => st.scanImage);

  const setOcrImageSize = useCallback((w: number, h: number) => {
    useTranslationStore.setState({ ocrImageSize: { width: w, height: h } });
  }, []);
  // Ngôn ngữ NGUỒN hiện tại. OCR KHÔNG tự đổi nguồn theo kết quả nhận dạng
  // (detect_language của backend dễ nhầm) — chỉ giữ nguyên lựa chọn của người dùng.
  const inputLanguage = useTranslationStore((st) => st.inputLanguage);
  const ocrItems = useTranslationStore((st) => st.ocrItems);
  const ocrImageSize = useTranslationStore((st) => st.ocrImageSize);
  const ocrTranslatedText = useTranslationStore((st) => st.translatedText);
  const ocrExtractedText = useTranslationStore((st) => st.vietnameseText);

  const cameraRef = useRef<CameraView | null>(null);
  const capturingRef = useRef(false);
  // Phiên OCR: tăng mỗi lần bắt đầu/chụp lại/huỷ để bỏ kết quả về muộn.
  const ocrSessionRef = useRef(0);
  // Ngôn ngữ dùng cho phiên OCR hiện tại — để bỏ kết quả nếu nguồn đổi giữa chừng.
  const ocrLanguageRef = useRef(inputLanguage);
  // Cờ mounted để không set state / điều hướng sau khi màn đã đóng.
  const mountedRef = useRef(true);

  // Giữ tham chiếu mới nhất của getPermission để listener không cần re-subscribe.
  const getPermissionRef = useRef(getPermission);
  useEffect(() => {
    getPermissionRef.current = getPermission;
  }, [getPermission]);

  // ── Tắt đèn pin helper ──
  const turnOffTorch = useCallback(() => setTorchOn(false), []);

  // ── Trạng thái hiển thị ──
  // Chưa xác định quyền (permission === null): coi như đang chờ, chưa hiện noPermission.
  const showNoPermission = permission !== null && !permission.granted;
  const isCameraState = !showNoPermission;

  const handleCopyResult = useCallback(async () => {
    const text = (ocrTranslatedText || ocrExtractedText || '').trim();
    if (!text) return;
    try {
      await Clipboard.setStringAsync(text);
      setCopiedHint(true);
      AccessibilityInfo.announceForAccessibility?.('Đã sao chép bản dịch');
      setTimeout(() => {
        if (mountedRef.current) setCopiedHint(false);
      }, 1200);
    } catch {
      // ignore
    }
  }, [ocrTranslatedText, ocrExtractedText]);

  const statusBarStyle = isCameraState ? 'light' : 'auto';

  // ── Xin quyền khi mount (chỉ tự động hỏi 1 lần) ──
  const didAutoRequestRef = useRef(false);
  useEffect(() => {
    if (permission === null) return; // đang tải
    if (didAutoRequestRef.current) return;
    if (!permission.granted && permission.canAskAgain) {
      didAutoRequestRef.current = true;
      void requestPermission();
    }
  }, [permission, requestPermission]);

  // ── Khi quay lại app từ Cài đặt: kiểm tra lại quyền ──
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') {
        void getPermissionRef.current?.();
      }
    });
    return () => sub.remove();
  }, []);

  // ── Dọn dẹp: tắt đèn, không giữ ref camera, đánh dấu đã unmount ──
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      ocrSessionRef.current += 1; // bỏ mọi kết quả OCR đang chờ
      turnOffTorch();
      cameraRef.current = null;
    };
  }, [turnOffTorch]);

  // Khi rời khỏi trạng thái camera (noPermission) → tắt đèn
  useEffect(() => {
    if (!isCameraState && torchOn) turnOffTorch();
  }, [isCameraState, torchOn, turnOffTorch]);

  // ── Nguồn đổi trong lúc đang OCR → bỏ kết quả cũ (huỷ phiên hiện tại) ──
  useEffect(() => {
    if (ocrLanguageRef.current === inputLanguage) return;
    ocrLanguageRef.current = inputLanguage;
    if (camState === 'processing') {
      ocrSessionRef.current += 1; // bỏ kết quả OCR đang chờ
      setCapturedUri(null);
      setErrorMessage(strings.camera.failHint);
      setCamState('ready');
    }
  }, [inputLanguage, camState]);

  // ── Nhận ảnh (chụp/thư viện) → chạy OCR + dịch (kiểu Lens) ──
  const handleImagePicked = useCallback(
    (uri: string, width?: number, height?: number) => {
      const session = ocrSessionRef.current + 1;
      ocrSessionRef.current = session;
      ocrLanguageRef.current = inputLanguage;

      if (width && height) {
        setOcrImageSize(width, height);
      } else {
        Image.getSize(
          uri,
          (w, h) => {
            if (mountedRef.current && w > 0 && h > 0) setOcrImageSize(w, h);
          },
          () => {
            // best effort only
          },
        );
      }
      setCapturedUri(uri);
      setErrorMessage(strings.camera.failHint);
      setCamState('processing');
      turnOffTorch();

      void (async () => {
        try {
          const result = await scanImage(uri);
          if (!mountedRef.current || session !== ocrSessionRef.current) return;
          const extracted = (result.extracted_text ?? result.vietnamese_text ?? '').trim();
          if (extracted.length >= 1) {
            setCamState('result');
            return;
          }
          setErrorMessage(strings.camera.failHint);
          setCamState('error');
        } catch (e) {
          if (!mountedRef.current || session !== ocrSessionRef.current) return;
          setErrorMessage(
            isNetworkError(e) ? strings.error.network : strings.camera.failHint,
          );
          setCamState('error');
        }
      })();
    },
    [scanImage, turnOffTorch, inputLanguage, setOcrImageSize],
  );

  // ── Nút "Chụp lại": quay lại xem trước ──
  const handleRetake = useCallback(() => {
    ocrSessionRef.current += 1; // bỏ kết quả OCR đang chờ
    setCapturedUri(null);
    setCopiedHint(false);
    setErrorMessage(strings.camera.failHint);
    setCamState('ready');
  }, []);

  const handleDone = useCallback(() => {
    navigation.goBack();
  }, [navigation]);

  // ── Nút chụp ──
  const handleCapture = useCallback(async () => {
    if (capturingRef.current) return; // chống bấm nhiều lần
    if (!cameraRef.current) return;
    capturingRef.current = true;
    try {
      const photo = await cameraRef.current.takePictureAsync({
        quality: 0.85,
        skipProcessing: false,
      });
      if (photo?.uri) {
        if (photo.width && photo.height) setOcrImageSize(photo.width, photo.height);
        handleImagePicked(photo.uri);
      }
    } catch {
      // Bỏ qua lỗi chụp.
    } finally {
      capturingRef.current = false;
    }
  }, [handleImagePicked, setOcrImageSize]);

  // ── Nút thư viện ──
  const handlePickFromLibrary = useCallback(async () => {
    try {
      const result = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ImagePicker.MediaTypeOptions.Images,
        quality: 0.9,
      });
      if (result.canceled) return;
      const asset = result.assets[0];
      if (asset?.uri) handleImagePicked(asset.uri, asset.width, asset.height);
    } catch {
      // Bỏ qua lỗi chọn ảnh.
    }
  }, [handleImagePicked]);

  // ── Nút đóng: huỷ phiên hiện tại rồi quay lại ──
  const handleClose = useCallback(() => {
    ocrSessionRef.current += 1; // bỏ kết quả OCR của phiên này
    turnOffTorch();
    navigation.goBack();
  }, [turnOffTorch, navigation]);

  // ── noPermission: mở Cài đặt ──
  const handleOpenSettings = useCallback(() => {
    void Linking.openSettings();
  }, []);

  // ── Đo chiều cao thanh/panel dưới để khung ngắm bám theo ──
  const handleBottomOverlayLayout = useCallback(
    (e: LayoutChangeEvent) => {
      setBottomOverlayHeight(e.nativeEvent.layout.height);
    },
    [],
  );

  // Mép dưới khung ngắm: giữ khoảng cách thiết kế (vs + inset) làm mức tối
  // thiểu, chỉ nâng lên khi thanh/panel dưới thực tế cao hơn (máy thấp, chữ
  // hệ thống phóng to) để khung không chồng lên nội dung. Kẹp lại để khung
  // luôn còn chiều cao dương trên màn rất thấp.
  const designFrameBottom = vs(FRAME_BOTTOM[camState]) + insets.bottom;
  const maxFrameBottom = Math.max(
    SCREEN_HEIGHT - (vs(93) + insets.top) - vs(60),
    designFrameBottom,
  );
  const frameBottom = Math.min(
    Math.max(designFrameBottom, bottomOverlayHeight),
    maxFrameBottom,
  );

  // Tính layout box overlay theo resizeMode="contain"
  const renderBoxesOverlay = () => {
    if (overlayMode === 'off' || camState !== 'result' || !imageLayout || !ocrImageSize || ocrImageSize.width <= 0 || ocrImageSize.height <= 0) {
      return null;
    }
    const cw = imageLayout.w;
    const ch = imageLayout.h;
    const iw = ocrImageSize.width;
    const ih = ocrImageSize.height;
    const scale = Math.min(cw / iw, ch / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    const ox = (cw - dw) / 2;
    const oy = (ch - dh) / 2;

    const toRect = (box: unknown) => {
      const pts = Array.isArray(box) ? box : [];
      const xs: number[] = [];
      const ys: number[] = [];
      for (const p of pts) {
        if (Array.isArray(p) && p.length >= 2) {
          const x = Number(p[0]);
          const y = Number(p[1]);
          if (Number.isFinite(x) && Number.isFinite(y)) { xs.push(x); ys.push(y); }
        }
      }
      if (!xs.length || !ys.length) return null;
      const x1 = Math.min(...xs), x2 = Math.max(...xs);
      const y1 = Math.min(...ys), y2 = Math.max(...ys);
      return {
        left: ox + x1 * scale,
        top: oy + y1 * scale,
        width: Math.max(2, (x2 - x1) * scale),
        height: Math.max(2, (y2 - y1) * scale),
      };
    };

    return (
      <View pointerEvents="none" style={StyleSheet.absoluteFill}>
        {ocrItems.map((it: any, idx: number) => {
          const rect = toRect(it?.box);
          if (!rect) return null;
          const label = String(
            overlayMode === 'original'
              ? (it?.text || '')
              : (it?.translated_text || it?.text || '')
          ).trim();
          const fontSize = Math.max(9, Math.min(14, rect.height * 0.55));
          return (
            <View
              key={`${idx}-${Math.round(rect.left)}-${Math.round(rect.top)}`}
              style={[styles.ocrBox, rect]}
            >
              {!!label && rect.width > 24 && rect.height > 12 && (
                <ThemedText
                  numberOfLines={Math.max(1, Math.floor(rect.height / Math.max(10, fontSize + 2)))}
                  style={[styles.ocrBoxText, { fontSize, lineHeight: fontSize + 2 }]}
                >
                  {label}
                </ThemedText>
              )}
            </View>
          );
        })}
      </View>
    );
  };

  return (
    <View style={styles.root}>
      <StatusBar style={statusBarStyle} />

      {isCameraState ? (
        /* ═══════════ TRẠNG THÁI CAMERA (ready / processing / result / error) ═══════════ */
        <>
          {/* Nền xem trước: ảnh đã chụp (processing/result/error) hoặc camera (ready) */}
          <View style={[StyleSheet.absoluteFill, { backgroundColor: cameraColors.background }]}>
            {capturedUri !== null ? (
              <>
                <View
                  style={StyleSheet.absoluteFill}
                  onLayout={(e) => {
                    const { width, height } = e.nativeEvent.layout;
                    setImageLayout({ w: width, h: height });
                  }}
                >
                  <Image
                    source={{ uri: capturedUri }}
                    style={StyleSheet.absoluteFill}
                    resizeMode={camState === 'result' ? 'contain' : 'cover'}
                  />
                  {renderBoxesOverlay()}
                </View>
                {/* Lớp phủ đen mờ nhẹ khi đang xử lý/lỗi (không che khi hiển thị kết quả) */}
                {camState !== 'result' && (
                  <View style={[StyleSheet.absoluteFill, styles.dimOverlay]} />
                )}
              </>
            ) : (
              <CameraView
                ref={cameraRef}
                style={StyleSheet.absoluteFill}
                facing="back"
                enableTorch={torchOn}
              />
            )}
          </View>

          {/* Khung ngắm — chỉ hiện khi chưa có kết quả */}
          {camState !== 'result' && (
            <CornerFrame
              color={FRAME_COLOR[camState]}
              top={93}
              topExtra={insets.top}
              bottomOverride={frameBottom}
            />
          )}

          {/* Nút đóng — góc trên-trái */}
          <View style={[styles.closeButtonWrap, { top: insets.top + vs(12) }]}>
            <IconCircleButton
              icon="close"
              size="small"
              variant="cameraClose"
              accessibilityLabel={strings.accessibility.close}
              onPress={handleClose}
            />
          </View>

          {/* Viên thuốc gợi ý — giữa phía trên */}
          <View style={[styles.pillWrap, { top: insets.top + vs(16) }]} pointerEvents="none">
            <View style={[styles.pill, { backgroundColor: cameraColors.pill }]}>
              <ThemedText style={styles.pillText}>{strings.camera.pill}</ThemedText>
            </View>
          </View>

          {/* Thanh dưới */}
          {camState === 'ready' && (
            <View
              onLayout={handleBottomOverlayLayout}
              style={[
                styles.bottomBar,
                styles.readyRow,
                {
                  height: vs(140) + insets.bottom,
                  paddingBottom: insets.bottom,
                  backgroundColor: cameraColors.bottomBar,
                },
              ]}
            >
              <IconCircleButton
                icon="image-outline"
                size="large"
                variant="cameraDark"
                accessibilityLabel={strings.accessibility.gallery}
                onPress={handlePickFromLibrary}
              />

              {/* Nút chụp */}
              <Pressable
                onPress={handleCapture}
                accessibilityRole="button"
                accessibilityLabel={strings.accessibility.shutter}
                style={({ pressed }) => [
                  styles.shutterOuter,
                  { opacity: pressed ? 0.85 : 1 },
                ]}
              >
                <View style={[styles.shutterInner, { backgroundColor: colors.primary }]} />
              </Pressable>

              <IconCircleButton
                icon={torchOn ? 'flashlight' : 'flashlight-outline'}
                size="large"
                variant="cameraDark"
                accessibilityLabel={strings.accessibility.torch}
                onPress={() => setTorchOn((prev) => !prev)}
              />
            </View>
          )}

          {camState === 'processing' && (
            <View
              onLayout={handleBottomOverlayLayout}
              style={[
                styles.bottomBar,
                styles.processingRow,
                {
                  minHeight: vs(104) + insets.bottom,
                  paddingBottom: insets.bottom,
                  backgroundColor: cameraColors.bottomBar,
                },
              ]}
            >
              <ActivityIndicator size={s(28)} color={cameraColors.text} />
              <ThemedText
                style={[
                  styles.processingLabel,
                  { marginLeft: s(14), flexShrink: 1 },
                ]}
              >
                {strings.camera.recognizing}
              </ThemedText>
              <ThemedText
                style={[
                  styles.processingHint,
                  { marginLeft: s(10), color: cameraColors.hintText, flexShrink: 1 },
                ]}
              >
                {strings.camera.recognizingHint}
              </ThemedText>
            </View>
          )}

          {camState === 'result' && (
            <View
              onLayout={handleBottomOverlayLayout}
              style={[
                styles.resultPanel,
                {
                  paddingBottom: s(16) + insets.bottom,
                  backgroundColor: cameraColors.bottomBar,
                },
              ]}
            >
              <View style={styles.resultHeaderRow}>
                <ThemedText style={[styles.resultTitle, { color: cameraColors.text }]}>
                  Bản dịch từ ảnh
                </ThemedText>
                <View style={styles.resultHeaderRight}>
                  <Pressable
                    onPress={() =>
                      setOverlayMode((m) =>
                        m === 'translated' ? 'original' : m === 'original' ? 'off' : 'translated'
                      )
                    }
                    accessibilityRole="button"
                    accessibilityLabel="Đổi chế độ overlay"
                    style={styles.toggleBoxesBtn}
                  >
                    <ThemedText style={[styles.toggleBoxesText, { color: cameraColors.hintText }]}>
                      {overlayMode === 'translated' ? 'Overlay: Dịch' : overlayMode === 'original' ? 'Overlay: Gốc' : 'Overlay: Tắt'}
                    </ThemedText>
                  </Pressable>
                  <ThemedText style={[styles.resultCount, { color: cameraColors.hintText }]}>
                    {ocrItems.length > 0 ? `${ocrItems.length} vùng chữ` : 'Đã nhận dạng'}
                  </ThemedText>
                </View>
              </View>

              <ScrollView style={styles.resultScroll} contentContainerStyle={{ paddingBottom: vs(8) }}>
                {!!ocrExtractedText && (
                  <View style={styles.resultBlock}>
                    <ThemedText style={[styles.resultLabel, { color: cameraColors.descText }]}>
                      Văn bản gốc
                    </ThemedText>
                    <ThemedText style={[styles.resultBody, { color: cameraColors.text }]}>
                      {ocrExtractedText}
                    </ThemedText>
                  </View>
                )}
                {!!ocrTranslatedText && (
                  <View style={styles.resultBlock}>
                    <ThemedText style={[styles.resultLabel, { color: cameraColors.hintText }]}>
                      Bản dịch
                    </ThemedText>
                    <ThemedText style={[styles.resultBody, { color: cameraColors.text }]}>
                      {ocrTranslatedText}
                    </ThemedText>
                  </View>
                )}
              </ScrollView>

              <View style={styles.resultActions}>
                <View style={{ flex: 1, marginRight: s(8) }}>
                  <OutlineButton
                    label={strings.camera.retake}
                    iconLeft="refresh"
                    tone="dark"
                    onPress={handleRetake}
                  />
                </View>
                <View style={{ flex: 1, marginRight: s(8) }}>
                  <OutlineButton
                    label={copiedHint ? "Đã chép" : "Sao chép"}
                    iconLeft="copy-outline"
                    tone="dark"
                    onPress={handleCopyResult}
                  />
                </View>
                <View style={{ flex: 1 }}>
                  <PrimaryButton label="Xong" onPress={handleDone} />
                </View>
              </View>
            </View>
          )}

          {camState === 'error' && (
            <View
              onLayout={handleBottomOverlayLayout}
              style={[
                styles.errorPanel,
                {
                  paddingBottom: s(21) + insets.bottom,
                  backgroundColor: cameraColors.bottomBar,
                },
              ]}
            >
              <View style={styles.errorHeader}>
                <Ionicons
                  name="alert-circle-outline"
                  size={ms(24)}
                  color={cameraColors.frameRed}
                  style={styles.errorIcon}
                />
                <View style={styles.errorTextCol}>
                  <ThemedText style={[styles.errorTitle, { color: cameraColors.text }]}>
                    {strings.camera.failTitle}
                  </ThemedText>
                  <ThemedText
                    style={[styles.errorBody, { color: cameraColors.descText, marginTop: vs(4) }]}
                  >
                    {errorMessage}
                  </ThemedText>
                </View>
              </View>

              <View style={{ marginTop: vs(14) }}>
                <OutlineButton
                  label={strings.camera.retake}
                  iconLeft="refresh"
                  tone="dark"
                  onPress={handleRetake}
                />
              </View>
            </View>
          )}
        </>
      ) : (
        /* ═══════════ TRẠNG THÁI noPermission ═══════════ */
        <View style={[styles.permissionSafe, { backgroundColor: colors.background }]}>
          {/* Nút đóng — góc trên-phải */}
          <View style={[styles.permissionCloseRow, { paddingTop: insets.top + vs(8) }]}>
            <IconCircleButton
              icon="close"
              size="small"
              variant="neutral"
              accessibilityLabel={strings.accessibility.close}
              onPress={handleClose}
            />
          </View>

          {/* Khối giữa màn */}
          <View style={styles.permissionBody}>
            <View style={[styles.permissionIconCircle, { backgroundColor: colors.primarySoft }]}>
              <Ionicons name="camera-outline" size={ms(32)} color={colors.primary} />
            </View>

            <ThemedText
              style={[styles.permissionTitle, { color: colors.textPrimary, marginTop: vs(18) }]}
            >
              {strings.camera.permissionTitle}
            </ThemedText>

            <ThemedText
              style={[styles.permissionDescription, { color: colors.textSecondary, marginTop: vs(12) }]}
            >
              {strings.camera.permissionBody}
            </ThemedText>
          </View>

          {/* Hai nút dưới cùng */}
          <View style={[styles.permissionActions, { paddingBottom: vs(30) + insets.bottom }]}>
            <PrimaryButton
              label={strings.camera.openSettings}
              onPress={handleOpenSettings}
            />
            <View style={{ height: vs(14) }} />
            <OutlineButton
              label={strings.camera.typeInstead}
              size="lg"
              onPress={handleClose}
            />
          </View>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: cameraColors.background,
  },

  // ── Camera: nút đóng + viên thuốc ──
  closeButtonWrap: {
    position: 'absolute',
    left: s(21),
  },
  pillWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
  },
  pill: {
    minHeight: vs(37),
    borderRadius: vs(37) / 2,
    paddingHorizontal: s(26),
    paddingVertical: vs(6),
    alignItems: 'center',
    justifyContent: 'center',
  },
  pillText: {
    color: cameraColors.text,
    fontSize: ms(16),
    fontWeight: '700',
  },

  // ── Thanh dưới ──
  bottomBar: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
  },

  // Ready: 3 phần space-around
  readyRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-around',
    paddingHorizontal: s(30),
  },

  // Nút chụp
  shutterOuter: {
    width: s(80),
    height: s(80),
    borderRadius: s(80) / 2,
    borderWidth: s(5),
    borderColor: cameraColors.frameWhite,
    alignItems: 'center',
    justifyContent: 'center',
  },
  shutterInner: {
    width: s(70),
    height: s(70),
    borderRadius: s(70) / 2,
  },

  // Processing
  processingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingLeft: s(30),
  },
  processingLabel: {
    color: cameraColors.text,
    fontSize: ms(19),
    fontWeight: '700',
  },
  processingHint: {
    fontSize: ms(14),
    fontWeight: '400',
  },

  // Error
  errorPanel: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: s(21),
    paddingTop: s(21),
  },
  errorHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
  },
  errorIcon: {
    marginRight: s(12),
    marginTop: vs(2),
  },
  errorTextCol: {
    flex: 1,
  },
  errorTitle: {
    fontSize: ms(17),
    fontWeight: '700',
  },
  errorBody: {
    fontSize: ms(14),
    lineHeight: ms(20),
    fontWeight: '400',
  },

  // ── noPermission ──
  permissionSafe: {
    flex: 1,
  },
  permissionCloseRow: {
    alignItems: 'flex-end',
    paddingHorizontal: s(21),
  },
  permissionBody: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: s(21),
    paddingBottom: vs(120),
  },
  permissionIconCircle: {
    width: s(76),
    height: s(76),
    borderRadius: s(76) / 2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  permissionTitle: {
    fontSize: ms(23),
    fontWeight: '700',
    textAlign: 'center',
  },
  permissionDescription: {
    fontSize: ms(15),
    lineHeight: ms(22),
    fontWeight: '400',
    textAlign: 'center',
    maxWidth: s(330),
  },
  permissionActions: {
    paddingHorizontal: s(21),
  },

  // ── Lớp phủ đen mờ trên ảnh đã chụp (40%) ──
  dimOverlay: {
    backgroundColor: cameraColors.imageOverlay,
  },

  // ── Result panel (Lens-like) ──
  resultPanel: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: s(16),
    paddingTop: s(14),
    borderTopLeftRadius: s(16),
    borderTopRightRadius: s(16),
    maxHeight: '52%',
  },
  resultHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: vs(8),
  },
  resultTitle: {
    fontSize: ms(16),
    fontWeight: '700',
  },
  resultCount: {
    fontSize: ms(12),
    fontWeight: '500',
  },
  resultHeaderRight: {
    flexDirection: 'row',
    alignItems: 'center',
  },
  toggleBoxesBtn: {
    marginRight: s(10),
    paddingVertical: vs(4),
    paddingHorizontal: s(8),
  },
  toggleBoxesText: {
    fontSize: ms(12),
    fontWeight: '600',
    textDecorationLine: 'underline',
  },
  resultScroll: {
    maxHeight: vs(170),
  },
  resultBlock: {
    marginBottom: vs(10),
  },
  resultLabel: {
    fontSize: ms(12),
    fontWeight: '600',
    marginBottom: vs(4),
  },
  resultBody: {
    fontSize: ms(14),
    lineHeight: ms(20),
    fontWeight: '400',
  },
  resultActions: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: vs(6),
  },
  ocrBox: {
    position: 'absolute',
    borderWidth: 1,
    borderColor: '#22C55E',
    backgroundColor: 'rgba(236, 253, 245, 0.92)',
    borderRadius: 2,
    overflow: 'hidden',
    justifyContent: 'center',
  },
  ocrBoxText: {
    color: '#052e16',
    paddingHorizontal: 2,
    paddingVertical: 1,
    fontWeight: '700',
  },
});
