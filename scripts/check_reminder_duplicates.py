#!/usr/bin/env python3
"""Deterministic duplicate-audit CLI for the reminder service.

Usage:
    ./scripts/check_reminder_duplicates.py --fixture demo

This command exercises the idempotent creation path and reports how many
duplicate reminders exist for a (customer_id, message) pair. After the
idempotency fix, replaying the same idempotency key must yield
``duplicate_count=0``.

The script is self-contained: it uses only the standard library and adds the
repository ``src`` directory to ``sys.path`` so it runs with a plain python3
that has not installed the aiteam-pilot package.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow `./scripts/check_reminder_duplicates.py ...` to run with a system
# Python that has not installed this package.
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from aiteam_pilot.reminders import ReminderService  # noqa: E402


def audit_duplicates(
    service: ReminderService,
    customer_id: str,
    message: str,
    idempotency_key: str,
    due_at: datetime,
) -> int:
    """Create once, replay once, then report the duplicate count.

    Returns the duplicate count. ``0`` means the replay reused the original
    reminder instead of inserting a duplicate.
    """
    first = service.create(customer_id, due_at, message, idempotency_key=idempotency_key)
    replay = service.create(customer_id, due_at, message, idempotency_key=idempotency_key)
    count = service.duplicate_count(customer_id, message)
    print(f"customer_id={customer_id}")
    print(f"message={message}")
    print(f"first_reminder_id={first.reminder_id}")
    print(f"replay_reminder_id={replay.reminder_id}")
    print(f"replay_returned_same_reminder={first == replay}")
    print(f"duplicate_count={count}")
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fixture",
        choices=["demo"],
        help="run a named deterministic fixture (currently: demo)",
    )
    parser.add_argument("--customer-id", default="C-001")
    parser.add_argument("--message", default="demo reminder")
    parser.add_argument("--idempotency-key", default="K-001")
    args = parser.parse_args(argv)

    service = ReminderService()
    due_at = datetime.now(timezone.utc) + timedelta(days=1)

    if args.fixture == "demo":
        # Deterministic fixture: fixed customer, message, and key on every run.
        customer_id, message, idempotency_key = "C-DEMO", "demo reminder", "K-DEMO"
    else:
        customer_id, message, idempotency_key = (
            args.customer_id,
            args.message,
            args.idempotency_key,
        )

    count = audit_duplicates(service, customer_id, message, idempotency_key, due_at)
    return 0 if count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
