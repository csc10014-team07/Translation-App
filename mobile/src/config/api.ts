// Served through Tailscale Funnel on the backend host.
// TODO(local dev): switch to the LAN backend when running against a phone on the
// same network (the Tailscale funnel is not reachable without Tailscale).
export const API_BASE_URL = 'http://172.20.10.2:8000';
export const WS_BASE_URL = 'ws://172.20.10.2:8000/ws/stream';
