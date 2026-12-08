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
