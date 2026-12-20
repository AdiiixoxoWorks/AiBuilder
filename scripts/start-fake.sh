#!/usr/bin/env bash
# Start the controller with the watermarked simulated backend (no real Minecraft input).
set -euo pipefail
cd "$(dirname "$0")/.."
export MCB_BACKEND=fake
exec ./scripts/start.sh
