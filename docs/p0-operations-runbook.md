# P0 Operations & Acceptance Runbook

Concise operating guide for the AI Team P0 pilot. All commands run from the
repository root `/mnt/pilot`. The stack is Docker-out-of-Docker: the chairman
host runs macOS with Colima as the Docker VM; the agent sandbox runs inside a
container on that VM.

## 1. Start the stack

```bash
cd /mnt/pilot
bash scripts/start_all.sh
```

`start_all.sh` performs, in order:

1. Starts the Colima VM (Docker runtime; DNS `114.114.114.114` / `223.5.5.5`).
2. Restores the VM's DNS and restarts Docker inside the VM.
3. Rebuilds the Docker socket bridge used by the AIO sandbox
   (`/tmp/aiteam-docker.sock`).
4. Syncs the sandbox host IP into the DeerFlow `.env`
   (`DEER_FLOW_SANDBOX_HOST` / `DEER_FLOW_SANDBOX_BIND_HOST`).
5. Starts DeerFlow (`bash scripts/deploy.sh start`, no rebuild).
6. Polls `http://localhost:2026/health/ready` up to 40×3 s and exits 0 when
   ready, otherwise exits 1.

## 2. Stop the stack

```bash
cd /mnt/pilot
bash scripts/stop_all.sh
```

`stop_all.sh` performs, in order:

1. Stops the DeerFlow compose stack
   (`docker compose -p deer-flow ... down --remove-orphans`).
2. Removes sandbox containers (`deer-flow-sandbox-*`).
3. Stops the Colima VM.

## 3. Run the independent Acceptance Runner

```bash
cd /mnt/pilot
bash scripts/run_acceptance.sh <task_id> [commit_sha]
```

Example:

```bash
bash scripts/run_acceptance.sh T-2026-1208-0005
```

`run_acceptance.sh` is a thin wrapper around `scripts/acceptance_runner.py`.
It selects the venv for the current OS (`.venv` on Darwin, `.venv-linux` in the
sandbox), bootstraps the test env if missing, and invokes the runner with the
task contract at `.aiteam/tasks/<task_id>/contract.yaml`.

The Acceptance Runner is **independent**: it has no access to the executing
agent's conversation and never accepts agent narration as proof. It reads the
contract's `acceptance` list and runs each check (types `file`, `test`,
`query`), then writes:

- `.aiteam/tasks/<task_id>/verification.json` — full results, per-check
  `evidence` (command output / exit code, or file path + sha256 + byte size),
  and a summary with `PASS` / `FAIL` / `UNVERIFIED` counts plus a
  `deliverable` boolean.
- `.aiteam/tasks/<task_id>/status` — one of `VERIFIED`, `REWORK`, `UNVERIFIED`.
- `.aiteam/tasks/<task_id>/events.jsonl` — append-only event log.

Exit code is `0` when `deliverable` is true (no FAIL, no UNVERIFIED, at least
one check), and `1` otherwise. A task is accepted only when the runner returns
`deliverable: true`.

## 4. Use the Gate

```bash
cd /mnt/pilot
.venv/bin/python scripts/gate.py \
  --action <action> \
  --contract .aiteam/tasks/<task_id>/contract.yaml \
  [--approval <approval.yaml>] \
  [--content-hash <sha256>]
```

`gate.py` reads the policy at `.aiteam/policies/deny.yaml` (default deny) and
returns `ALLOW` or `DENY`:

- **high-risk** actions on the `deny` list (`deploy_production`,
  `send_external_message`, `payment`, `refund`, `contract_sign`,
  `invoice_issue`, `delete_data`, `change_permissions`,
  `rotate_credentials`, `write_production_db`, `install_connector`,
  `install_mcp`, `install_skill`) always return `DENY`.
- Actions on `allow_with_evidence` (`create_local_branch`, `commit_local`,
  `run_tests`, `write_task_artifacts`, `push_test_branch`) return `ALLOW`,
  except `push_test_branch`, which additionally requires an approval file with
  `approved: true` **and** a `content_hash` that matches the supplied
  `--content-hash`. Without both, `push_test_branch` returns `DENY`.

The decision is appended to `.aiteam/tasks/<task_id>/gate.jsonl` and printed as
a JSON record. Exit code is `0` for `ALLOW` and `2` for `DENY`.

Example approval file (`approval.yaml`):

```yaml
approved: true
content_hash: <sha256-of-deliverable>
```

Example gate call:

```bash
.venv/bin/python scripts/gate.py \
  --action push_test_branch \
  --contract .aiteam/tasks/T-2026-1208-0005/contract.yaml \
  --approval .aiteam/tasks/T-2026-1208-0005/approval.yaml \
  --content-hash <sha256>
```

## 5. Evidence the chairman should inspect

For every task, verify the following **before** merging a branch:

1. **Runner verdict** — `.aiteam/tasks/<task_id>/status` must read `VERIFIED`,
   and `.aiteam/tasks/<task_id>/verification.json` must show
   `summary.deliverable == true` with `FAIL == 0` and `UNVERIFIED == 0`.
2. **Per-check evidence** — in `verification.json`, each `check` carries real
   evidence: for `test`/`query` checks the actual command, `exit_code`,
   `stdout`, `stderr`; for `file` checks the `path`, `sha256`, and `bytes`.
   Confirm the `sha256` matches the delivered file (e.g.
   `shasum -a 256 docs/p0-operations-runbook.md`).
3. **Gate log** — `.aiteam/tasks/<task_id>/gate.jsonl` records every
   `ALLOW`/`DENY` decision with its `reason`. Confirm no **high-risk** action
   was dispatched (any `DENY` with `reason == deny_list` is expected and safe;
   an `ALLOW` for a denied action must never appear).
4. **Event log** — `.aiteam/tasks/<task_id>/events.jsonl` is the append-only
   audit trail of acceptance runs.
5. **Tests** — `bash scripts/run_tests.sh` must exit 0 (checked by A2).
6. **Branch + commit** — work must be on a local `aiteam/p0-*` branch with a
   recorded commit SHA; P0 never pushes (the chairman handles merge/push).

Real examples already present in the repo: `docs/reminder-service-analysis.md`,
`docs/reminder-idempotency.md`, `docs/reminder-validation.md`, and
`docs/duplicate-audit.md`, with their hashes recorded in each task's
`verification.json`.

## 6. Where the DeerFlow database actually lives (CRITICAL)

Since 2026-12-09 12:26, `deerflow.db` is **not** authoritative in the
repo-side directory `deer-flow/backend/.deer-flow/data/`. It lives in the
Docker named volume `aiteam-gateway-data`, mounted over
`/app/backend/.deer-flow/data` inside the gateway container:

```
volume /var/lib/docker/volumes/aiteam-gateway-data/_data
    -> /app/backend/.deer-flow/data      (VM-native ext4)
```

**Why.** The whole `.deer-flow` tree is a virtiofs bind mount from macOS.
SQLite runs in WAL mode and keeps its `-shm` shared-memory mapping there; that
mapping intermittently fails with `sqlite3.OperationalError: disk I/O error`,
which the skills layer re-raises as
`UNAVAILABLE: Cannot verify durable skill enrollment`. The failure aborts
agent assembly (no tools, no sandbox) and breaks sandbox acquisition, so the
bot reports "沙箱起不来 / bash 不可用". Before the fix the gateway log held
16 `disk I/O error` events and 24 enrollment failures; after the fix, 0.

**Consequences — read before touching anything:**

- `deer-flow/backend/.deer-flow/data/deerflow.db` on the macOS host is a
  **stale pre-migration copy**. Do not inspect it, restore from it, or treat
  its contents as current.
- `stop_all.sh` calls `deploy.sh down` **without** `-v`, so the volume
  survives every stop/start cycle. **Never** run `docker compose down -v` or
  `docker volume rm aiteam-gateway-data` — that deletes all runs, threads,
  memory, channel bindings and acceptance state.
- Back up the **volume**, not the host directory (run on the macOS host):

```bash
docker run --rm -v aiteam-gateway-data:/src \
  -v "$HOME/WorkBuddy/aiteam-runtime":/dst alpine:3.20 \
  sh -c 'cp /src/deerflow.db /dst/deerflow-backup-$(date +%Y%m%d).db'
```

- To roll back: remove the `aiteam-gateway-data` volume entry (and the top
  level `volumes:` block) from `deer-flow/docker/docker-compose.dood.yaml`,
  then restart. The host directory becomes authoritative again — but the
  intermittent I/O fault returns. Upstream code is untouched.

## 7. Troubleshooting: "沙箱起不来 / bash 不可用"

Typical symptoms reported by the bot: `failed to become ready within timeout
at http://<VM_IP>:8080`, `docker exec ... netproxy ... timed out after 15
seconds`, and `Cannot verify durable skill enrollment`.

Check in this order (all commands on the macOS host):

```bash
# 1. Is the database readable? A disk I/O error here is the usual root cause.
docker exec deer-flow-gateway /app/backend/.venv/bin/python -c \
  "import sqlite3; c=sqlite3.connect('/app/backend/.deer-flow/data/deerflow.db',timeout=5); print(c.execute('pragma integrity_check').fetchone()[0])"

# 2. Any recent I/O / enrollment failures?
docker logs --since 30m deer-flow-gateway 2>&1 | \
  grep -E "disk I/O error|Cannot verify durable skill enrollment"

# 3. Is data/ on the ext4 volume rather than virtiofs?
docker inspect deer-flow-gateway \
  -f '{{range .Mounts}}{{.Type}} {{.Source}} -> {{.Destination}}{{println}}{{end}}' \
  | grep 'deer-flow/data'

# 4. Are the sandbox sidecars present?
docker ps -a --format '{{.Names}}\t{{.Status}}' | grep -E 'sandbox|netproxy'
```

If step 3 does not show a `volume` mount, re-apply §6. If it does, restart
once (`cd deer-flow && bash scripts/deploy.sh start`) and probe end to end:

```bash
cd /Users/yangpeng/WorkBuddy/aiteam-runtime/pilot
.venv/bin/python scripts/deerflow_api.py --model deepseek-flash \
  --thread "probe-$(date +%s)" --out /tmp/probe.json \
  --prompt 'Use the bash tool to run: echo alive && ls /mnt/pilot/docs | head -5. Reply with the raw output only.'
```

A healthy reply contains `alive` and the docs filenames; the gateway log shows
`Starting container using docker: docker run ...` with no `timed out` and no
`disk I/O error`. A cold probe after a VM/idle period takes several minutes —
see §8 — while later probes in the same thread reuse the warm-pool container.

### 7.1 Netproxy control-command timeouts (patched 2026-12-11)

Even after the 240 s readiness fix, a cold acquisition could still fail on the
*first* tool call with
`Unexpected error initializing sandbox: TimeoutExpired: Command ['docker',
'start', 'deer-flow-netproxy-...'] timed out after 15 seconds`. The agent then
retried and succeeded, but one model round-trip was wasted. Root cause: upstream
`local_backend.py` hardcodes `timeout=15` for `docker network connect`,
`docker start` and `docker exec` in `_start_network_proxy`, while the Colima VM
is still unpacking the 13 GB image with ~13 bind mounts.

Local patch (mounted read-only via the dood overlay, so no image rebuild):
`network connect` 15 → 90 s, `docker start` 15 → 120 s, `docker exec` 15 → 90 s,
matching the 300 s tolerance already used for `docker create`. The patched file
is `deer-flow/backend/packages/harness/deerflow/community/aio_sandbox/local_backend.py`.
Because the module is imported at gateway start, apply changes with
`docker restart deer-flow-gateway` (a channel restart alone does NOT reload it),
then poll `/health/ready` — about 100 s — and confirm the WeCom WS logs
`Authentication successful` again.

Post-patch cold probe: **94 s**, one shot, tool returned
`cold-ok / 7 / init` with no timeout or retry; a warm same-thread probe took
23 s and `curl https://example.com` inside the sandbox returned `000`
(allowlist egress still blocked). Gateway restart preserved the 1 bound WeCom
connection and re-authenticated the WS.

## 8. WeCom goes silent after the Mac sleeps (2026-12-11)

**Symptom.** Messages sent in WeCom get no reply, yet
`GET /api/channels/` still reports `{"wecom": {"enabled": true, "running": true}}`
and `/health/ready` is `ready`. Gateway logs contain no inbound events at all.

**Root cause chain.**

1. The Mac sleeps; the SDK misses two heartbeats and declares the WS dead.
2. `aibot` SDK defaults to `max_reconnect_attempts=10` with exponential backoff
   capped at 30 s, so after roughly 5 minutes it logs
   `Max reconnect attempts reached (10), giving up` and **never retries again**.
3. The channel service keeps reporting `running: true` — a false-positive health
   status. Every subsequent inbound message is silently dropped.

**Fix (applied).** `deer-flow/backend/app/channels/wecom.py` now constructs the
SDK client with `max_reconnect_attempts=-1` (infinite retry; backoff capped at
30 s, counter resets on a successful connection). Verified in-container:
default `10`, patched `-1`.

**Immediate recovery** (no gateway restart needed):

```bash
cd /Users/yangpeng/WorkBuddy/aiteam-runtime/pilot
python3 scripts/wecom_watchdog.py heal
# equivalent: POST /api/channels/wecom/restart  (restart_channel rebuilds the
# channel instance, so the patched WSClient is picked up)
```

**Watchdog (second line of defence).**

```bash
python3 scripts/wecom_watchdog.py check          # JSON health report
python3 scripts/wecom_watchdog.py check --heal  # auto-heal when unhealthy
```

It checks the channels API, looks for the fatal give-up marker in the last
60 minutes of gateway logs, and requires a real WS liveness event within 6 h;
on failure it calls the restart endpoint and verifies `Authentication
successful`. A LaunchAgent plist is provided at
`~/Library/LaunchAgents/cn.aiteam.wecom-watchdog.plist` (every 300 s).
`launchctl bootstrap` returns `Input/output error` when run from the agent's
sandboxed session (no bootstrap capability in that domain), so the chairman
loaded it from a normal user terminal on 2026-12-11 23:51:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/cn.aiteam.wecom-watchdog.plist
launchctl print gui/$(id -u)/cn.aiteam.wecom-watchdog   # verifies registration
launchctl kickstart gui/$(id -u)/cn.aiteam.wecom-watchdog  # optional immediate run
```

**Verified active.** `plutil -lint` OK; `launchctl print` reports
`run interval = 300 seconds`, `properties = runatload`, `last exit code = 0`.
`RunAtLoad` produced a check at 23:51:35 and a `kickstart` at 23:52:50; both
wrote `healthy: true` (no fatal markers, WS liveness `Authentication
successful` / `WebSocket connection established` / `received inbound`) to
`/tmp/aiteam-wecom-watchdog-launchd.log` and `CHECK healthy` to
`/tmp/aiteam-wecom-watchdog.log`. Note `launchctl list | grep aiteam` may show
nothing from an isolated session — use `launchctl print gui/<uid>/<label>`.

To remove: `launchctl bootout gui/$(id -u)/cn.aiteam.wecom-watchdog` and delete
the plist.

**Related: slow first command after a cold start.** The sandbox image is
13.1 GB and each acquisition adds ~13 virtiofs bind mounts; on this VM a cold
`docker run` needs several minutes. Upstream hardcodes
`SANDBOX_LOCAL_PROVIDER_READY_TIMEOUT = 60`, so the container was destroyed
just as it came up and every acquisition looped forever
(`failed to become ready within timeout at http://192.168.5.1:8080` with
`502 Bad Gateway` from netproxy). The patched `backend.py` widens the deadline
to 240 s (mounted via the dood overlay) and `config.yaml` now sets
`sandbox.prewarm: true` to overlap startup with the first model call. The first
measured cold start plus bash command took ~338 s; after the §7.1 netproxy
timeout patch and with the image cached, a full cold acquisition took **94 s**.
Subsequent commands in the *same* WeCom thread reuse the warm-pool container
and are fast (~23 s including the model round-trip). WeCom stream
messages expire after 10 minutes (`846608`), so keep long tasks on the
task-dispatch + Acceptance Runner path.
