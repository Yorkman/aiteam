#!/usr/bin/env bash
# One entry point for the independent acceptance runner.
# Usage: bash scripts/run_acceptance.sh <task_id> [commit_sha]
set -euo pipefail
cd "$(dirname "$0")/.."

TASK="${1:?usage: run_acceptance.sh <task_id> [commit_sha]}"
COMMIT="${2:-}"
CONTRACT=".aiteam/tasks/${TASK}/contract.yaml"

if [ ! -f "$CONTRACT" ]; then
  echo "CONTRACT_MISSING=$CONTRACT" >&2
  exit 2
fi

if [ "$(uname -s)" = "Darwin" ]; then VENV=".venv"; else VENV=".venv-linux"; fi
if [ ! -x "$VENV/bin/python" ]; then
  bash scripts/bootstrap_test_env.sh >/dev/null
fi

ARGS=(--contract "$CONTRACT" --repo .)
if [ -n "$COMMIT" ]; then ARGS+=(--commit "$COMMIT"); fi

exec "$VENV/bin/python" scripts/acceptance_runner.py "${ARGS[@]}"
