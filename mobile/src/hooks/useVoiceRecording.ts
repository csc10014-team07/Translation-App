/**
 * useVoiceRecording — ghi âm bằng expo-av (chế độ "ghi rồi nhận dạng", dùng khi
 * thiết bị không hỗ trợ nghe trực tiếp, ví dụ Expo Go).
 *
 * Trả về:
 *   start()  — xin quyền micro + bắt đầu ghi
 *   stop()   — dừng ghi, trả về uri file (hoặc null)
 *   cancel() — dừng ghi và bỏ kết quả (không trả uri)
 */

import { useRef, useCallback, useEffect } from 'react';
import { Audio } from 'expo-av';

import {
  VOICE_METERING_INTERVAL_MS,
  VOICE_MIN_RECORDING_MS,
  VOICE_MIN_SPEECH_DBFS,
} from '../constants/voice';

export interface UseVoiceRecordingResult {
  start: () => Promise<void>;
  stop: () => Promise<string | null>;
  cancel: () => Promise<void>;
  /**
   * False khi file ghi rõ ràng không có tiếng nói (quá ngắn hoặc metering
   * luôn dưới ngưỡng). True khi không đủ dữ kiện để kết luận, để tránh
   * chặn nhầm giọng nói thật.
   */
  hasSpeechEvidence: () => boolean;
}

export function useVoiceRecording(): UseVoiceRecordingResult {
  const recordingRef = useRef<Audio.Recording | null>(null);
  const meteringSeenRef = useRef(false);
  const speechSeenRef = useRef(false);
  const durationMsRef = useRef(0);

  const resetEvidence = useCallback(() => {
    meteringSeenRef.current = false;
    speechSeenRef.current = false;
    durationMsRef.current = 0;
  }, []);

  const handleStatus = useCallback((status: Audio.RecordingStatus) => {
    if (typeof status.durationMillis === 'number' && status.durationMillis > 0) {
      durationMsRef.current = status.durationMillis;
    }
    const metering = status.metering;
    if (typeof metering !== 'number' || !Number.isFinite(metering)) return;
    meteringSeenRef.current = true;
    if (metering >= VOICE_MIN_SPEECH_DBFS) {
      speechSeenRef.current = true;
    }
  }, []);

  const hasSpeechEvidence = useCallback(() => {
    if (
      durationMsRef.current > 0 &&
      durationMsRef.current < VOICE_MIN_RECORDING_MS
    ) {
      return false;
    }
    if (meteringSeenRef.current) return speechSeenRef.current;
    return true;
  }, []);

  const start = useCallback(async () => {
    const permission = await Audio.requestPermissionsAsync();
    if (permission.status !== 'granted') {
      throw new Error('MICROPHONE_PERMISSION_DENIED');
    }

    await Audio.setAudioModeAsync({
      allowsRecordingIOS: true,
      playsInSilentModeIOS: true,
    });

    resetEvidence();
    const { recording } = await Audio.Recording.createAsync(
      Audio.RecordingOptionsPresets.HIGH_QUALITY,
      handleStatus,
      VOICE_METERING_INTERVAL_MS,
    );
    recordingRef.current = recording;
  }, [handleStatus, resetEvidence]);

  const stop = useCallback(async (): Promise<string | null> => {
    const recording = recordingRef.current;
    recordingRef.current = null;
    if (!recording) return null;

    try {
      await recording.stopAndUnloadAsync();
    } catch {
      // Recorder có thể đã dừng sẵn.
    }

    const uri = recording.getURI() ?? null;
    void Audio.setAudioModeAsync({ allowsRecordingIOS: false }).catch(
      () => undefined,
    );
    return uri;
  }, []);

  const cancel = useCallback(async () => {
    const recording = recordingRef.current;
    recordingRef.current = null;
    if (!recording) return;
    try {
      await recording.stopAndUnloadAsync();
    } catch {
      // Bỏ qua.
    }
    void Audio.setAudioModeAsync({ allowsRecordingIOS: false }).catch(
      () => undefined,
    );
  }, []);

  // Giải phóng recorder khi unmount.
  useEffect(() => {
    return () => {
      void cancel();
    };
  }, [cancel]);

  return { start, stop, cancel, hasSpeechEvidence };
}
