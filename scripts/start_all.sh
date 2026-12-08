#!/usr/bin/env bash
set -euo pipefail

RUNTIME_ROOT="${AITEAM_RUNTIME_ROOT:-/Users/yangpeng/WorkBuddy/aiteam-runtime}"
DEERFLOW_DIR="$RUNTIME_ROOT/deer-flow"
export PATH="$HOME/.local/bin:$PATH"

echo "[start] starting Colima VM"
colima start --runtime docker --cpu 4 --memory 6 --disk 40 --vm-type vz --mount "$HOME/WorkBuddy:w" --save-config

echo "[start] restoring Docker socket bridge used by the AIO sandbox"
colima ssh -- sudo rm -f /tmp/aiteam-docker.sock
colima ssh -- sudo touch /tmp/aiteam-docker.sock
colima ssh -- sudo mount --bind /var/run/docker.sock /tmp/aiteam-docker.sock
ln -sf "$HOME/.colima/default/docker.sock" /tmp/aiteam-docker.sock

echo "[start] starting DeerFlow"
cd "$DEERFLOW_DIR"
make up

echo "[start] URL: http://127.0.0.1:2026"
