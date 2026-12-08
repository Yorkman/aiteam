# AI Team Pilot

This repository is the P0 pilot target for the **AMAO AI CEO** closed loop.

## Purpose

The repository contains a small, deliberately constrained Python service used to validate:

- task contracts with executable acceptance checks;
- independent acceptance outside the executing agent's conversation;
- evidence, hashes, approval gates, rework, and emergency stop;
- a single DeerFlow Lead that owns planning, delegation, and rework.

## Layout

```text
.aiteam/                  task contracts, policies, acceptance records
src/aiteam_pilot/         small reminder domain used by pilot tasks
tests/                    deterministic tests used by the acceptance runner
scripts/                  acceptance, gate, and stop helpers
```

## Local checks

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
```

## Safety

Production deployment, external messaging, payments, destructive data changes,
credential changes, and connector installation are denied in P0.

The `init` branch is the baseline. Pilot work must happen on `aiteam/p0-*`
branches and must be accepted by the independent runner before delivery.
