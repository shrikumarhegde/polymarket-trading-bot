#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="/Users/shrikumar/Documents/github/adaptive-bot-trading-system/polymarket/backend"
VENV_BIN="$ROOT_DIR/venv_live/bin"

if [[ ! -x "$VENV_BIN/python" ]]; then
  echo "python not found in $VENV_BIN" >&2
  exit 1
fi

PROFILE="${FOLLOW_PROFILE:-@0x8dxd}"
USER_ADDRESS="${FOLLOW_USER:-}"
WS_HOST="${FOLLOW_WS_HOST:-127.0.0.1}"
WS_PORT="${FOLLOW_WS_PORT:-8765}"
DURATION_SECONDS="${FOLLOW_DURATION_SECONDS:-3600}"
POLL_SECONDS="${FOLLOW_POLL_SECONDS:-5}"
INCLUDE_HISTORY="${FOLLOW_INCLUDE_HISTORY:-false}"

timestamp="$(date +%s)"
base_name="follow_${PROFILE#@}_${timestamp}.csv"
OUT_PATH="${FOLLOW_OUT:-$ROOT_DIR/$base_name}"

args=(--duration-seconds "$DURATION_SECONDS" --poll-seconds "$POLL_SECONDS" --out "$OUT_PATH" --ws-host "$WS_HOST" --ws-port "$WS_PORT")
if [[ -n "$USER_ADDRESS" ]]; then
  args+=(--user "$USER_ADDRESS")
else
  args+=(--profile "$PROFILE")
fi
if [[ "$INCLUDE_HISTORY" == "true" ]]; then
  args+=(--include-history)
fi

echo "Writing CSV to: $OUT_PATH"
echo "Follow view: http://localhost:5174/?view=follow"
cd "$ROOT_DIR"
exec "$VENV_BIN/python" -m follow.follow_activity "${args[@]}"
