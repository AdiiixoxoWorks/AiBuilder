#!/usr/bin/env bash
# Development mode: FastAPI on 127.0.0.1:8765 (fake backend) + Vite dev server on 127.0.0.1:5173.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  echo "Missing .venv. Run: python3 -m venv .venv && .venv/bin/pip install -e './backend[dev]'" >&2
  exit 1
fi

export MCB_BACKEND="${MCB_BACKEND:-fake}"
export MCB_DEV=1
export MCB_DEV_ORIGINS="${MCB_DEV_ORIGINS:-http://127.0.0.1:5173}"

(
  cd backend
  exec ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${MCB_PORT:-8765}"
) &
BACKEND_PID=$!
trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT INT TERM

cd frontend
if [ ! -d node_modules ]; then
  npm install --no-audit --no-fund
fi
exec npm run dev
