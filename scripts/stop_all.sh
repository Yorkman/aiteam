#!/usr/bin/env bash
set -euo pipefail

RUNTIME_ROOT="${AITEAM_RUNTIME_ROOT:-/Users/yangpeng/WorkBuddy/aiteam-runtime}"
DEERFLOW_DIR="$RUNTIME_ROOT/deer-flow"
export PATH="$HOME/.local/bin:$PATH"

echo "[stop] stopping DeerFlow compose stack"
if [ -d "$DEERFLOW_DIR" ]; then
  (cd "$DEERFLOW_DIR" && docker compose -p deer-flow -f docker/docker-compose.yaml -f docker/docker-compose.dood.yaml down --remove-orphans) || true
fi

echo "[stop] removing sandbox containers"
ids="$(docker ps -aq --filter 'name=deer-flow-sandbox-' || true)"
if [ -n "$ids" ]; then
  docker rm -f $ids || true
fi

echo "[stop] stopping Colima VM"
colima stop || true

echo "[stop] done at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
