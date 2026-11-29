#!/usr/bin/env bash
set -euo pipefail

SERVICE="${SERVICE:-translation-app.service}"
PORT="${PORT:-8000}"
HEALTH_URL="http://127.0.0.1:${PORT}/health"
HEALTH_TIMEOUT_S="${HEALTH_TIMEOUT_S:-180}"
TAILSCALE_BIN="${TAILSCALE_BIN:-}"

info() { printf '%s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

find_tailscale() {
  if [[ -n "$TAILSCALE_BIN" ]]; then
    [[ -x "$TAILSCALE_BIN" ]] || return 1
    printf '%s\n' "$TAILSCALE_BIN"
    return 0
  fi

  if command -v tailscale >/dev/null 2>&1; then
    command -v tailscale
    return 0
  fi

  local candidate
  for candidate in \
    "/mnt/c/Program Files/Tailscale/tailscale.exe" \
    "/mnt/c/Program Files (x86)/Tailscale/tailscale.exe"; do
    if [[ -x "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done

  return 1
}

require_service() {
  systemctl --user cat "$SERVICE" >/dev/null 2>&1 \
    || die "systemd user service not found: $SERVICE"
}

service_active() {
  systemctl --user is-active --quiet "$SERVICE"
}

wait_for_health() {
  local attempts="${1:-$HEALTH_TIMEOUT_S}"
  local i
  for ((i = 1; i <= attempts; i += 1)); do
    if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

public_url() {
  local ts="$1"
  "$ts" funnel status 2>/dev/null \
    | sed -n 's#.*\(https://[^ )]*\).*#\1#p' \
    | head -n 1
}

start_backend() {
  require_service
  systemctl --user start "$SERVICE"
  if ! wait_for_health; then
    warn "backend did not become healthy within ${HEALTH_TIMEOUT_S} seconds"
    systemctl --user status "$SERVICE" --no-pager || true
    return 1
  fi
  info "backend: $HEALTH_URL"
}

start_funnel() {
  local ts="$1"
  "$ts" funnel --bg --yes "$PORT"
  local url
  url="$(public_url "$ts")"
  [[ -n "$url" ]] || die "funnel is on but the public URL could not be read"
  info "public:  $url"
}

stop_funnel() {
  local ts
  if ts="$(find_tailscale)"; then
    if "$ts" funnel reset >/dev/null 2>&1; then
      info "funnel: off"
    else
      warn "could not reset the Tailscale Funnel"
    fi
  else
    warn "tailscale not found; the Funnel was not reset"
  fi
}

stop_backend() {
  require_service
  systemctl --user stop "$SERVICE"
  if service_active; then
    die "service is still active after stop"
  fi
  if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
    warn "backend still responds at $HEALTH_URL"
  fi
  info "backend: off"
}

cmd_on() {
  local ts
  ts="$(find_tailscale)" || die "tailscale not found; set TAILSCALE_BIN"
  start_backend
  start_funnel "$ts"
  info "server is ON"
}

cmd_off() {
  stop_funnel
  stop_backend
  info "server is OFF"
}

cmd_status() {
  require_service

  if service_active; then
    info "service:   active"
  else
    info "service:   inactive"
  fi

  info "autostart: $(systemctl --user is-enabled "$SERVICE" 2>/dev/null || true)"

  if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
    info "health:    200"
  else
    info "health:    unavailable"
  fi

  local ts
  if ts="$(find_tailscale)"; then
    "$ts" funnel status 2>&1 || true
  else
    info "funnel:    tailscale not found"
  fi
}

cmd_autostart() {
  require_service
  case "${1:-}" in
    on)
      systemctl --user enable "$SERVICE"
      info "autostart: enabled"
      ;;
    off)
      systemctl --user disable "$SERVICE"
      info "autostart: disabled"
      ;;
    *)
      die "usage: $0 autostart on|off"
      ;;
  esac
}

usage() {
  cat <<EOF
Usage: $0 <command>

Commands:
  on               Start the backend and enable Tailscale Funnel
  off              Disable Tailscale Funnel and stop the backend
  status           Show service, autostart, health, and Funnel status
  autostart on     Enable the service at login
  autostart off    Disable the service at login
  help             Show this message

Environment:
  PORT             Backend port (default: 8000)
  SERVICE          systemd user service (default: translation-app.service)
  HEALTH_TIMEOUT_S Health wait timeout in seconds (default: 180)
  TAILSCALE_BIN    Path to the Tailscale CLI
EOF
}

main() {
  local command="${1:-status}"
  case "$command" in
    on) cmd_on ;;
    off) cmd_off ;;
    status) cmd_status ;;
    autostart)
      shift
      cmd_autostart "${1:-}"
      ;;
    help | -h | --help) usage ;;
    *)
      usage
      exit 1
      ;;
  esac
}

main "$@"
