#!/usr/bin/env bash
set -euo pipefail
BASE="${AITEAM_BASE_URL:-http://localhost:2026}"
cd "$(dirname "$0")/.."

echo "[smoke] health"
curl -fsS "$BASE/health/ready" >/tmp/aiteam-health.json
python3 -c 'import json; d=json.load(open("/tmp/aiteam-health.json")); print(json.dumps({k:d.get(k) for k in ("status","checks")}, ensure_ascii=False)[:1200])'

echo "[smoke] admin"
bash scripts/init_admin.sh

echo "[smoke] model run"
python3 scripts/deerflow_api.py \
  --prompt "Reply with exactly SMOKE_OK and nothing else." \
  --thread "smoke-$(date +%s)" \
  --out /tmp/aiteam-smoke-run.json >/tmp/aiteam-smoke-run.out
if grep -q 'SMOKE_OK' /tmp/aiteam-smoke-run.json; then
  echo "SMOKE_OK"
else
  echo "SMOKE_FAILED"
  tail -40 /tmp/aiteam-smoke-run.json
  exit 1
fi
