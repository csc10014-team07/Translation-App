/**
 * WebSocket client for real-time speech recognition, translation, and TTS streaming.
 * Connects to /ws/stream over local LAN or Tailscale Funnel.
 */
import { getStreamWebSocketUrl } from './api';
import {
  DEFAULT_SOURCE_CODE,
  DEFAULT_TARGET_CODE,
} from '../constants/languages';

const STOP_DRAIN_TIMEOUT_MS = 5000;
const HEARTBEAT_INTERVAL_MS = 1500;

export interface StreamCloseInfo {
  code: number;
  reason: string;
  /** True when the client itself called disconnect(). */
  intentional: boolean;
  /** App-supplied label for an intentional close. */
  intentionalReason: string;
}

export interface StreamEvent {
  event: 'asr_interim' | 'asr_final' | 'trans_delta' | 'trans_final' | 'tts_audio' | 'error';
  text?: string;
  token?: string;
  error?: string;
  message?: string;
  audio?: string;
  audio_b64?: string;
}

export interface StreamOptions {
  sourceLang?: string;
  targetLang?: string;
  contextPreset?: string;
  customContext?: string;
  cloneVoice?: boolean;
  onAsrInterim?: (text: string) => void;
  onAsrFinal?: (text: string) => void;
  onTransDelta?: (token: string) => void;
  onTransFinal?: (text: string) => void;
  onError?: (err: string) => void;
  onAudioChunk?: (base64Audio: string) => void;
  onClose?: (info: StreamCloseInfo) => void;
  /** The server finished draining after a stop request. */
  onStopped?: () => void;
}

export class StreamClient {
  private ws: WebSocket | null = null;
  private options: StreamOptions;
  private stopTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  private intentionalClose = false;
  private intentionalReason = '';
  private pendingAudio: ArrayBuffer[] = [];
  private static readonly MAX_PENDING_AUDIO_BYTES = 512 * 1024;

  constructor(options: StreamOptions = {}) {
    this.options = options;
  }

  connect(customUrl?: string): Promise<void> {
    const wsUrl = customUrl || getStreamWebSocketUrl();
    return new Promise((resolve, reject) => {
      let settled = false;
      const settle = (action: () => void) => {
        if (settled) return;
        settled = true;
        action();
      };

      try {
        this.ws = new WebSocket(wsUrl);

        this.ws.onopen = () => {
          // Handshake payload as per spec.md contract
          const handshake = {
            action: 'start',
            source_lang: this.options.sourceLang || DEFAULT_SOURCE_CODE,
            target_lang: this.options.targetLang || DEFAULT_TARGET_CODE,
            context_preset: this.options.contextPreset || 'General',
            custom_context: this.options.customContext || '',
            clone_voice: this.options.cloneVoice ?? false,
          };
          this.ws?.send(JSON.stringify(handshake));
          this.intentionalClose = false;
          this.startHeartbeat();
          this.flushPendingAudio();
          settle(() => resolve());
        };

        this.ws.onmessage = (event: WebSocketMessageEvent) => {
          try {
            if (typeof event.data === 'string') {
              const data = JSON.parse(event.data);
              if (data.type === 'stopped') {
                this.options.onStopped?.();
                this.disconnect('server-stopped');
                return;
              }
              switch (data.event) {
                case 'asr_interim':
                  this.options.onAsrInterim?.(data.text);
                  break;
                case 'asr_final':
                  this.options.onAsrFinal?.(data.text);
                  break;
                case 'trans_delta':
                  this.options.onTransDelta?.(data.token || data.delta);
                  break;
                case 'trans_final':
                  this.options.onTransFinal?.(data.text);
                  break;
                case 'tts_audio':
                  if (data.audio_b64 || data.audio) {
                    this.options.onAudioChunk?.(data.audio_b64 || data.audio);
                  }
                  break;
                case 'error':
                  this.options.onError?.(data.error || data.message);
                  break;
              }
              const audioPayload = data.audio_b64 || data.audio;
              if (audioPayload && data.event !== 'tts_audio') {
                this.options.onAudioChunk?.(audioPayload);
              }
            }
          } catch {
            // Non-JSON or binary messages handled silently
          }
        };

        this.ws.onerror = (err) => {
          this.options.onError?.('WebSocket connection error');
          settle(() => reject(err));
        };

        this.ws.onclose = (event: WebSocketCloseEvent) => {
          this.stopHeartbeat();
          const info: StreamCloseInfo = {
            code: event.code ?? 0,
            reason: event.reason ?? '',
            intentional: this.intentionalClose,
            intentionalReason: this.intentionalReason,
          };
          this.intentionalClose = false;
          this.intentionalReason = '';
          this.options.onClose?.(info);
          settle(() => reject(new Error('WebSocket closed before opening')));
        };
      } catch (err) {
        settle(() => reject(err));
      }
    });
  }

  finish(timeoutMs: number = STOP_DRAIN_TIMEOUT_MS): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ action: 'stop' }));
      if (this.stopTimer) clearTimeout(this.stopTimer);
      this.stopTimer = setTimeout(() => this.disconnect(), timeoutMs);
      return;
    }
    this.disconnect();
  }

  private flushPendingAudio(): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    const queued = this.pendingAudio;
    this.pendingAudio = [];
    for (const chunk of queued) {
      try {
        this.ws.send(chunk);
      } catch {
        // Ignore send errors during close/race.
      }
    }
  }

  sendAudioChunk(chunk: ArrayBuffer | Uint8Array): void {
    if (!this.ws) return;
    if (this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(chunk);
      return;
    }
    if (this.ws.readyState === WebSocket.CONNECTING) {
      const bytes = chunk instanceof Uint8Array
        ? chunk.buffer.slice(chunk.byteOffset, chunk.byteOffset + chunk.byteLength)
        : chunk.slice(0);
      const pendingBytes = this.pendingAudio.reduce((sum, item) => sum + item.byteLength, 0);
      if (pendingBytes + bytes.byteLength <= StreamClient.MAX_PENDING_AUDIO_BYTES) {
        this.pendingAudio.push(bytes as ArrayBuffer);
      }
    }
  }

  sendTextMessage(text: string): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(
        JSON.stringify({
          action: 'translate_text',
          text,
        }),
      );
    }
  }

  private startHeartbeat(): void {
    this.stopHeartbeat();
    this.heartbeatTimer = setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        // Keeps mobile NAT/tunnel idle timers from dropping the socket while
        // the microphone is between chunks.
        this.ws.send(JSON.stringify({ action: 'heartbeat' }));
      }
    }, HEARTBEAT_INTERVAL_MS);
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  disconnect(reason = 'client-disconnect'): void {
    this.stopHeartbeat();
    if (this.stopTimer) {
      clearTimeout(this.stopTimer);
      this.stopTimer = null;
    }
    this.pendingAudio = [];
    if (this.ws) {
      this.intentionalClose = true;
      this.intentionalReason = reason;
      this.ws.close();
      this.ws = null;
    }
  }
}
