import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import {
  DEFAULT_SOURCE_CODE,
  getLanguage,
  LanguageCode,
} from '../constants/languages';

export type ThemeMode = 'light' | 'dark' | 'system';

/**
 * Kiểu kết quả người dùng muốn nhận sau khi quét ảnh:
 * - `text`: quay về màn Dịch với văn bản đã nhận dạng (hành vi cũ).
 * - `image`: giữ ảnh đã chụp kèm bản dịch phủ lên, xem được trong app.
 */
export type CameraOutput = 'text' | 'image';

interface SettingsState {
  // ── State ──
  /** Ngôn ngữ NGUỒN mặc định ("Dịch từ"), lưu bền và áp khi mở app. */
  defaultSourceLang: LanguageCode;
  themeMode: ThemeMode;
  /** Kiểu kết quả sau khi quét ảnh, lưu bền để lần sau giữ nguyên lựa chọn. */
  cameraOutput: CameraOutput;
  /** Đánh dấu đã đọc xong cấu hình từ bộ nhớ (true sau onRehydrateStorage). */
  hasHydrated: boolean;

  // ── Actions ──
  setDefaultSourceLang: (code: LanguageCode) => void;
  setThemeMode: (mode: ThemeMode) => void;
  setCameraOutput: (mode: CameraOutput) => void;
}

/** Phần thực sự được ghi xuống bộ nhớ. */
type PersistedSettings = {
  defaultSourceLang: LanguageCode;
  themeMode: ThemeMode;
  cameraOutput: CameraOutput;
};

/** Tăng khi đổi cấu trúc dữ liệu lưu (kích hoạt migrate). */
const PERSIST_VERSION = 2;

/**
 * Store cài đặt người dùng, lưu bền vào AsyncStorage.
 * Chỉ persist `defaultSourceLang` + `themeMode` (không persist hasHydrated).
 */
export const useSettingsStore = create<SettingsState>()(
  persist(
    (set) => ({
      defaultSourceLang: DEFAULT_SOURCE_CODE,
      themeMode: 'system',
      cameraOutput: 'text',
      hasHydrated: false,

      setDefaultSourceLang: (code) => {
        // Bỏ qua mã không có trong catalog.
        if (!getLanguage(code)) return;
        set({ defaultSourceLang: code });
      },
      setThemeMode: (mode) => set({ themeMode: mode }),
      setCameraOutput: (mode) => set({ cameraOutput: mode }),
    }),
    {
      name: 'translation-settings',
      version: PERSIST_VERSION,
      storage: createJSONStorage(() => AsyncStorage),
      partialize: (state): PersistedSettings => ({
        defaultSourceLang: state.defaultSourceLang,
        themeMode: state.themeMode,
        cameraOutput: state.cameraOutput,
      }),
      /**
       * Dữ liệu cũ (version 0/1) chưa có `cameraOutput` → mặc định 'text' để
       * giữ nguyên hành vi cũ. `defaultSourceLang` và `themeMode` được dựng lại
       * an toàn nếu thiếu hoặc sai kiểu.
       */
      migrate: (persistedState): PersistedSettings => {
        const old = (persistedState ?? {}) as {
          defaultSourceLang?: unknown;
          themeMode?: unknown;
          cameraOutput?: unknown;
        };
        const themeMode: ThemeMode =
          old.themeMode === 'light' ||
          old.themeMode === 'dark' ||
          old.themeMode === 'system'
            ? old.themeMode
            : 'system';
        const source =
          typeof old.defaultSourceLang === 'string' &&
          getLanguage(old.defaultSourceLang)
            ? (old.defaultSourceLang as LanguageCode)
            : DEFAULT_SOURCE_CODE;
        const cameraOutput: CameraOutput =
          old.cameraOutput === 'image' ? 'image' : 'text';
        return { defaultSourceLang: source, themeMode, cameraOutput };
      },
      onRehydrateStorage: () => () => {
        // Chạy sau khi đọc xong từ bộ nhớ (kể cả khi lỗi → dùng mặc định).
        useSettingsStore.setState({ hasHydrated: true });
      },
    },
  ),
);

/** Cờ truy cập nhanh (không cần hook) để kiểm tra đã hydrate chưa. */
export function isSettingsHydrated(): boolean {
  return useSettingsStore.getState().hasHydrated;
}
