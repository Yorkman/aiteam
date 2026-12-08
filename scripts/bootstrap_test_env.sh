#!/usr/bin/env bash
# Prepare the test environment for the current OS.
#
# Darwin (chairman host)  -> .venv
# Linux  (agent sandbox)  -> .venv-linux
#
# The sandbox image ships python3.10 without ensurepip, so a plain
# `python3 -m venv` produces a venv with no pip. Prefer `uv` when present,
# and fall back to system pip when the venv has no pip of its own.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$(uname -s)" = "Darwin" ]; then
  VENV=".venv"
else
  VENV=".venv-linux"
fi

if [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import pytest, yaml" >/dev/null 2>&1; then
  echo "TEST_ENV_READY=$VENV (cached)"
  exit 0
fi

install_with_uv() {
  command -v uv >/dev/null 2>&1 || return 1
  rm -rf "$VENV"
  uv venv --seed "$VENV" >/dev/null 2>&1 || uv venv "$VENV" >/dev/null 2>&1 || return 1
  VIRTUAL_ENV="$VENV" uv pip install -q -e ".[dev]" || return 1
  return 0
}

install_with_venv() {
  rm -rf "$VENV"
  python3 -m venv --without-pip "$VENV" >/dev/null 2>&1 || true
  if [ ! -x "$VENV/bin/python" ]; then
    return 1
  fi
  if [ ! -x "$VENV/bin/pip" ]; then
    "$VENV/bin/python" -m ensurepip --upgrade >/dev/null 2>&1 || true
  fi
  if [ -x "$VENV/bin/pip" ]; then
    "$VENV/bin/pip" install -q -e ".[dev]"
    return 0
  fi
  # Last resort: reuse the system pip resolver and drop packages into the venv.
  python3 -m pip install -q --upgrade \
    --target="$VENV/lib/python$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')/site-packages" \
    -e ".[dev]"
}

if install_with_uv || install_with_venv; then
  "$VENV/bin/python" -c "import pytest, yaml; print('TEST_ENV_READY=$VENV', pytest.__version__, yaml.__version__)"
else
  echo "TEST_ENV_FAILED=$VENV" >&2
  exit 1
fi
