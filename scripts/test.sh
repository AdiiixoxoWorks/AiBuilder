#!/usr/bin/env bash
# Run backend tests (FakeBackend, temp data folders) and the frontend typecheck/build.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Backend tests =="
(cd backend && ../.venv/bin/python -m pytest tests -q)

echo "== Frontend build (tsc + vite) =="
(cd frontend && npm run build)
