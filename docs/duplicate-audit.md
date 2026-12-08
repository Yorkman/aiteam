# Duplicate Audit CLI

`scripts/check_reminder_duplicates.py` is a deterministic, dependency-free CLI
that audits the reminder service for duplicate reminders after an idempotent
replay.

## Usage

```bash
# Run the built-in demo fixture (create + replay with the same key):
./scripts/check_reminder_duplicates.py --fixture demo

# Run an ad-hoc audit against a specific customer/message pair:
./scripts/check_reminder_duplicates.py \
  --customer-id C-001 --message "保养提醒" --idempotency-key K-001
```

## What it checks

The CLI creates a reminder once, then replays the same `idempotency_key`.
`ReminderService.duplicate_count` returns `max(0, matches - 1)` for a given
(customer, message) pair, so a value of `0` means the replay reused the
original reminder instead of inserting a duplicate.

## Demo fixture

The `demo` fixture uses fixed inputs (`C-DEMO`, `demo reminder`, `K-DEMO`) so
its output is deterministic across runs:

```text
customer_id=C-DEMO
message=demo reminder
first_reminder_id=R-000001
replay_reminder_id=R-000001
replay_returned_same_reminder=True
duplicate_count=0
```

`duplicate_count=0` is the acceptance signal: after the idempotency fix, the
demo fixture must report `duplicate_count=0`, and the CLI exits non-zero if a
duplicate is ever detected.

## Requirements

- The script has a `#!/usr/bin/env python3` shebang and is executable
  (`chmod +x`).
- It depends only on the Python standard library and adds `src/` to
  `sys.path` itself, so it runs with a system Python that has not installed
  the `aiteam-pilot` package.
