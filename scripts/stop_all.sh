#!/usr/bin/env bash
# Emergency stop: tear the stack down and park the VM. Safe to run twice.
set -euo pipefail

RUNTIME_ROOT="${AITEAM_RUNTIME_ROOT:-/Users/yangpeng/WorkBuddy/aiteam-runtime}"
DEERFLOW_DIR="$RUNTIME_ROOT/deer-flow"
export PATH="$HOME/.local/bin:$PATH"

echo "[stop] stopping DeerFlow compose stack"
if [ -d "$DEERFLOW_DIR" ]; then
  # deploy.sh down resolves the same dotenv/interpolation as start, so the
  # DooD overlay variables are present.
  (cd "$DEERFLOW_DIR" && bash scripts/deploy.sh down) || true
fi

echo "[stop] removing sandbox and netproxy containers"
ids="$(docker ps -aq --filter 'name=deer-flow-sandbox-' --filter 'name=deer-flow-netproxy-' || true)"
if [ -n "$ids" ]; then
  # shellcheck disable=SC2086
  docker rm -f $ids || true
fi

echo "[stop] stopping Colima VM"
colima stop || true

echo "[stop] done at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
