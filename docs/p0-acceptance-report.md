# P0 Acceptance Report

This report describes how P0 task acceptance is judged and what to inspect. It
does not fabricate results: every verdict below is read from the independent
runner's artifacts on disk, never from agent narration.

## Verdict model

The independent Acceptance Runner (`scripts/acceptance_runner.py`, version
0.1.0) evaluates each contract check and assigns one of three verdicts:

- **PASS** — the check's deterministic condition held (file exists and contains
  the required strings; command exited with the expected code; query output
  matched).
- **FAIL** — a required condition was not met (missing file, missing text,
  wrong exit code).
- **UNVERIFIED** — the check type is unsupported or could not be evaluated.

A task is `deliverable` (and its `status` is `VERIFIED`) only when there is at
least one check, `FAIL == 0`, and `UNVERIFIED == 0`. Any FAIL marks it `REWORK`;
any UNVERIFIED marks it `UNVERIFIED`.

## Reading the evidence

The runner writes three artifacts per task under `.aiteam/tasks/<task_id>/`:

- `verification.json` — per-check `verdict`, `reason`, and raw `evidence`
  (command `exit_code`/`stdout`/`stderr`, or file `path`/`sha256`/`bytes`),
  plus a `summary` with `PASS`/`FAIL`/`UNVERIFIED` counts and `deliverable`.
- `status` — one line: `VERIFIED`, `REWORK`, or `UNVERIFIED`.
- `events.jsonl` — append-only log of each acceptance run.

For a `file` check, confirm the recorded `sha256` matches the delivered file:

```bash
cd /mnt/pilot
shasum -a 256 docs/p0-operations-runbook.md docs/p0-acceptance-report.md
```

## Gate and high-risk actions

Every dispatched action goes through `scripts/gate.py`, which reads
`.aiteam/policies/deny.yaml` (default deny). **high-risk** actions on the
`deny` list (`deploy_production`, `send_external_message`, `payment`,
`delete_data`, credential rotation, etc.) always return `DENY`. Actions on
`allow_with_evidence` return `ALLOW`, except `push_test_branch`, which also
requires an approval file with `approved: true` and a matching `content_hash`.
Decisions are recorded in `.aiteam/tasks/<task_id>/gate.jsonl`.

A `DENY` with `reason == deny_list` is expected and safe (the gate refused a
high-risk action). An `ALLOW` for a denied action must never appear.

## Status of completed tasks

| Task | Branch | status | Summary |
|------|--------|--------|---------|
| T-2026-1208-0001 | aiteam/p0-0001-readonly-analysis | VERIFIED | deliverable true |
| T-2026-1208-0002 | aiteam/p0-0002-idempotency | VERIFIED | deliverable true |
| T-2026-1208-0003 | aiteam/p0-0003-validation | VERIFIED | deliverable true |
| T-2026-1208-0004 | aiteam/p0-0004-audit-cli | VERIFIED | 3 PASS, 0 FAIL, 0 UNVERIFIED |
| T-2026-1208-0005 | aiteam/p0-0005-runbook | (pending runner) | — |

T-2026-1208-0004's `verification.json` is a concrete reference: its three checks
A1/A2/A3 each carry a `PASS` verdict with recorded `evidence`, and its `status`
reads `VERIFIED`. T-2026-1208-0005 is verified the same way by running
`bash scripts/run_acceptance.sh T-2026-1208-0005`; its final row is filled only
from the runner's output, not from this document.

## What the chairman should check before merging

1. `status` reads `VERIFIED` and `verification.json` shows `deliverable: true`
   with `FAIL == 0` and `UNVERIFIED == 0`.
2. Each check's `evidence` matches the delivered files (sha256) or commands
   (exit code + output).
3. `gate.jsonl` shows no `ALLOW` for any **high-risk** (deny-list) action.
4. Work sits on a local `aiteam/p0-*` branch with a commit SHA; nothing was
   pushed by the agent.
