# Reminder Validation

This document describes how the reminder service rejects invalid input while
preserving idempotency behavior.

## Behavior

- `ReminderService.create` rejects a blank `customer_id` (an empty string or
  whitespace-only string) by raising a `ValueError`.
- The `ValueError` message names the offending field so callers can react
  clearly: `customer_id must not be blank`.
- Validation runs before the idempotency lookup, so a blank `customer_id` is
  rejected even when an `idempotency_key` was supplied.

## Guarantees

- A blank `customer_id` never creates a reminder.
- Idempotent replay for the same `idempotency_key` is unchanged for valid
  `customer_id` values.
