# Reminder Idempotency

This document describes how the reminder service makes reminder creation
idempotent for the same idempotency key.

## Behavior

- The first call to `ReminderService.create` with a given `idempotency_key`
  creates a new reminder and stores the reminder in the idempotency map.
- The second call with the same `idempotency_key` returns the original
  reminder instead of creating a duplicate.
- The idempotent replay path sends no external notification.

## Guarantees

- Idempotent replay does not create a duplicate reminder.
- Idempotent replay does not send any external notification.
