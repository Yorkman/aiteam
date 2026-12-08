#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$(uname -s)" = "Darwin" ]; then
  VENV=".venv"
else
  VENV=".venv-linux"
fi

if [ -x "$VENV/bin/python" ]; then
  exec "$VENV/bin/python" -m pytest -q "$@"
fi

exec python3 -m pytest -q "$@"
