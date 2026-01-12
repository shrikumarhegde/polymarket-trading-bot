#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="/Users/shrikumar/Documents/github/adaptive-bot-trading-system/polymarket/backend"
VENV_BIN="$ROOT_DIR/venv_live/bin"

if [[ ! -x "$VENV_BIN/uvicorn" ]]; then
  echo "uvicorn not found in $VENV_BIN" >&2
  exit 1
fi

cd "$ROOT_DIR"
export ARB_DRY_RUN=false
exec "$VENV_BIN/uvicorn" main:app --port 8000
