import axios from 'axios';
import * as FileSystem from 'expo-file-system';
import { API_BASE_URL, WS_BASE_URL } from '../config/api';
import { DEFAULT_SOURCE_CODE } from '../constants/languages';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

/**
 * Resolves the real-time WebSocket streaming endpoint.
 * Automatically translates http(s) to ws(s) if needed.
 */
export function getStreamWebSocketUrl(): string {
  if (typeof WS_BASE_URL === 'string' && WS_BASE_URL.length > 0) {
    return WS_BASE_URL;
  }
  const isHttps = API_BASE_URL.startsWith('https://');
  const proto = isHttps ? 'wss://' : 'ws://';
  const cleanHost = API_BASE_URL.replace(/^https?:\/\//, '').replace(/\/+$/, '');
  return `${proto}${cleanHost}/ws/stream`;
}


// ──────────────────────────────────────────────
// Response interfaces
// ──────────────────────────────────────────────

export interface ASRResponse {
  text: string;
  language_detected: string;
}

export interface OCRBox {
  points: number[][];
  rect: number[][];
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface OCRLine {
  text: string;
  translated_text: string;
  points: number[][];
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/**
 * Một đoạn văn gồm nhiều dòng được dịch trọn câu.
 * `line_indices` trỏ tới các phần tử trong `lines`.
 */
export interface OCRBlock extends OCRLine {
  line_indices: number[];
}

export interface OCRResponse {
  vietnamese_text: string;
  extracted_text?: string;
  detected_language?: string;
  target_language?: string;
  translated_text?: string;
  boxes?: OCRBox[];
  lines?: OCRLine[];
  /** Đoạn văn đã gộp: mỗi khối là một chip dịch, tránh cắt câu qua 2 dòng. */
  blocks?: OCRBlock[];
  image_width?: number;
  image_height?: number;
  elapsed_ms?: number;
  /** Ảnh đã xoá chữ gốc và vẽ bản dịch tại chỗ (base64, không kèm tiền tố data URI). */
  translated_image_base64?: string;
  translated_image_format?: string;
}

export interface TranslateResponse {
  translated_text: string;
  source_language: string;
  target_language: string;
  engine_used?: string;
  elapsed_ms?: number;
}

export interface TTSResponse {
  audio_base64: string;
  sample_rate: number;
  format: string;
  engine?: string;
  voice_note?: string | null;
  voice_cloned?: boolean;
  reference_used?: boolean;
  elapsed_ms?: number;
}

export interface HealthResponse {
  status: string;
  device?: string;
  vram: Record<string, unknown>;
}

// ──────────────────────────────────────────────
// Helpers
// ──────────────────────────────────────────────

const AUDIO_MIME_MAP: Record<string, string> = {
  m4a: 'audio/mp4',
  mp4: 'audio/mp4',
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  flac: 'audio/flac',
  ogg: 'audio/ogg',
  webm: 'audio/webm',
};

export function getAudioFileInfo(
  uri: string,
  fallbackName: string,
): { fileName: string; mimeType: string } {
  const dotIndex = uri.lastIndexOf('.');
  const ext = dotIndex !== -1 ? uri.substring(dotIndex + 1).toLowerCase() : 'm4a';
  const mimeType = AUDIO_MIME_MAP[ext] ?? 'application/octet-stream';
  const lastPart = uri.split('/').pop()?.split('?')[0];
  const fileName = lastPart && lastPart.includes('.')
    ? lastPart
    : (fallbackName.includes('.') ? fallbackName : `${fallbackName}.${ext}`);
  return { fileName, mimeType };
}

/**
 * Read a local file URI and append it as a multipart field.
 * expo-file-system is used to convert the uri into a blob-compatible object
 * that React Native's FormData understands.
 */
function appendFileToForm(
  form: FormData,
  fieldName: string,
  uri: string,
  mimeType: string,
  fileName: string,
): void {
  // React Native FormData accepts { uri, name, type } objects directly
  form.append(fieldName, {
    uri,
    name: fileName,
    type: mimeType,
  } as unknown as Blob);
}

/**
 * Return the HTTP status of an axios error when the request reached the
 * server. Network failures and timeouts return `undefined`.
 */
export function getHttpStatus(error: unknown): number | undefined {
  if (
    typeof error === 'object' &&
    error !== null &&
    'isAxiosError' in error
  ) {
    const response = (error as { response?: { status?: number } }).response;
    return response?.status;
  }
  return undefined;
}

// ──────────────────────────────────────────────
// API functions
// ──────────────────────────────────────────────

/**
 * POST /api/asr — send an audio file and get back recognized text.
 * `sourceLanguage` (mã ISO) cho biết nguồn hiện tại; backend có thể bỏ qua.
 */
export async function transcribeAudio(
  audioUri: string,
  sourceLanguage?: string,
): Promise<ASRResponse> {
  const form = new FormData();
  const { fileName, mimeType } = getAudioFileInfo(audioUri, 'recording.m4a');
  appendFileToForm(form, 'audio', audioUri, mimeType, fileName);
  if (sourceLanguage) form.append('source_language', sourceLanguage);

  const response = await apiClient.post<ASRResponse>('/api/asr', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
}

/**
 * POST /api/ocr — send an image file and get back recognized text regions
 * with their translations.
 *
 * `sourceLanguage` must be the user's selected source language: the backend
 * falls back to its heuristic `detect_language`, which misreads unaccented
 * Vietnamese as English (and kanji-only Japanese as Chinese).
 */
export async function ocrImage(
  imageUri: string,
  targetLanguage?: string,
  contextPreset?: string,
  customContext?: string,
  sourceLanguage?: string,
): Promise<OCRResponse> {
  const form = new FormData();
  const fileName = imageUri.split('/').pop() ?? 'image.jpg';
  const ext = fileName.split('.').pop()?.toLowerCase() ?? 'jpg';
  const mimeType = ext === 'png' ? 'image/png' : 'image/jpeg';
  appendFileToForm(form, 'image', imageUri, mimeType, fileName);

  if (sourceLanguage) form.append('source_language', sourceLanguage);
  if (targetLanguage) form.append('target_language', targetLanguage);
  if (contextPreset) form.append('context_preset', contextPreset);
  if (customContext) form.append('custom_context', customContext);

  const response = await apiClient.post<OCRResponse>('/api/ocr', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
}

/**
 * POST /api/translate — translate text between supported languages.
 */
export async function translateText(
  text: string,
  targetLanguage: string,
  sourceLanguage: string = DEFAULT_SOURCE_CODE,
  context?: string,
  contextPreset?: string,
  customContext?: string,
): Promise<TranslateResponse> {
  const body: {
    text: string;
    target_language: string;
    source_language: string;
    context?: string;
    context_preset?: string;
    custom_context?: string;
  } = {
    text,
    target_language: targetLanguage,
    source_language: sourceLanguage,
  };
  if (context) body.context = context;
  if (contextPreset) body.context_preset = contextPreset;
  if (customContext) body.custom_context = customContext;

  const response = await apiClient.post<TranslateResponse>(
    '/api/translate',
    body,
  );
  return response.data;
}

/**
 * POST /api/tts — synthesize speech, optionally with a reference voice.
 */
export async function synthesizeSpeech(
  text: string,
  language: string,
  referenceAudioUri?: string,
): Promise<TTSResponse> {
  const form = new FormData();
  form.append('text', text);
  form.append('language', language);

  if (referenceAudioUri) {
    const { fileName, mimeType } = getAudioFileInfo(
      referenceAudioUri,
      'reference.m4a',
    );
    appendFileToForm(
      form,
      'reference_audio',
      referenceAudioUri,
      mimeType,
      fileName,
    );
  }

  const response = await apiClient.post<TTSResponse>('/api/tts', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
}

/**
 * GET /health — check backend availability.
 */
export async function checkHealth(): Promise<HealthResponse> {
  const response = await apiClient.get<HealthResponse>('/health');
  return response.data;
}

let lastTtsAudioUri: string | null = null;

/**
 * Decode a base64 audio string returned by TTS and save it to a temp file.
 * Cleans up the previously generated audio file to avoid leaking disk space.
 * Returns the local URI of the saved file.
 */
const TTS_CACHE_PREFIX = 'tts_output_';
const TTS_CACHE_TTL_MS = 5 * 60 * 1000;

async function cleanupStaleTtsFiles(
  cacheDir: string,
  currentUri: string,
  ext: string,
): Promise<void> {
  const files = await FileSystem.readDirectoryAsync(cacheDir);
  const now = Date.now();
  await Promise.all(
    files
      .filter(
        (file) => file.startsWith(TTS_CACHE_PREFIX) && file.endsWith(`.${ext}`),
      )
      .map(async (file) => {
        const fileUri = `${cacheDir}${file}`;
        // Never delete the file that was just written (it may be playing).
        if (fileUri === currentUri) return;
        try {
          const info = await FileSystem.getInfoAsync(fileUri);
          if (!info.exists) return;
          const ageMs = now - info.modificationTime * 1000;
          if (ageMs > TTS_CACHE_TTL_MS) {
            await FileSystem.deleteAsync(fileUri, { idempotent: true });
          }
        } catch {
          // Ignore per-file cleanup errors
        }
      }),
  );
}

export async function saveBase64Audio(
  base64: string,
  format: string,
  previousUri?: string | null,
): Promise<string> {
  const fileToDelete = previousUri || lastTtsAudioUri;
  if (fileToDelete) {
    try {
      const info = await FileSystem.getInfoAsync(fileToDelete);
      if (info.exists) {
        await FileSystem.deleteAsync(fileToDelete, { idempotent: true });
      }
    } catch {
      // Ignore cache cleanup failure
    }
  }

  const ext = format ?? 'wav';
  const timestamp = Date.now();
  const unique = Math.random().toString(36).slice(2, 8);
  const uri = `${FileSystem.cacheDirectory}tts_output_${timestamp}_${unique}.${ext}`;
  await FileSystem.writeAsStringAsync(uri, base64, {
    encoding: FileSystem.EncodingType.Base64,
  });

  // Cleanup: only remove stale files. Young files are kept because a player
  // (expo-av) may still be streaming the previous chunk.
  try {
    const cacheDir = FileSystem.cacheDirectory;
    if (cacheDir) {
      await cleanupStaleTtsFiles(cacheDir, uri, ext);
    }
  } catch (error) {
    // Ignore cleanup errors
  }

  return uri;
}
