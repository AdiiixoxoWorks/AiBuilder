#!/usr/bin/env bash
# Start the real controller (macOS PyAutoGUI backend) on loopback.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  echo "Missing .venv. Run: python3 -m venv .venv && .venv/bin/pip install -e './backend[dev]'" >&2
  exit 1
fi
if [ ! -f frontend/dist/index.html ]; then
  echo "Frontend is not built. Run: (cd frontend && npm install && npm run build)" >&2
  exit 1
fi

cd backend
exec ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${MCB_PORT:-8765}"
