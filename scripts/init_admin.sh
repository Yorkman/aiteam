#!/usr/bin/env bash
# Idempotent local admin bootstrap. Credentials come from macOS Keychain and are never echoed.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
import sys
sys.path.insert(0, "scripts")
from deerflow_api import Client

client = Client()
client.ensure_admin()
status, me = client.request("GET", "/api/v1/auth/me")
if status != 200 or not isinstance(me, dict):
    raise SystemExit(f"ADMIN_BOOTSTRAP_FAILED http={status} body={me}")
print("INITIALIZE_OK")
print({"email": me.get("email"), "system_role": me.get("system_role")})
PY
