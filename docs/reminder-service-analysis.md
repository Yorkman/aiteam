# Reminder Service Analysis

Analysis target: `src/aiteam_pilot/reminders.py` (`ReminderService` and
`Reminder` dataclass). This document is a read-only, evidence-based review of
the current implementation's call path, idempotency gap, and retry behavior.
No source or test files were modified.

## Call Path

The service is an in-memory store backed by a plain `dict` keyed by
`reminder_id`. The public surface is four methods: `create`,
`list_for_customer`, `duplicate_count`, and `retry`.

`create(customer_id, due_at, message, idempotency_key=None)`:

1. The caller-supplied `idempotency_key` is discarded immediately
   (`del idempotency_key`) and never read.
2. `self._sequence += 1` increments a monotonically increasing counter.
3. A new `Reminder` is constructed with
   `reminder_id=f"R-{self._sequence:06d}"`, plus `customer_id`, `due_at`,
   `message`, and a default `created_at=datetime.now(timezone.utc)`.
4. The reminder is stored under `self._reminders[reminder.reminder_id]`.
5. The constructed `Reminder` is returned to the caller.

`list_for_customer(customer_id)`:

- Iterates `self._reminders.values()` and returns every reminder whose
  `customer_id` equals the argument, in insertion order.

`duplicate_count(customer_id, message)`:

- Delegates to `list_for_customer(customer_id)`, filters by `message`, then
  returns `max(0, len(matches) - 1)` (zero when there are no duplicates).

`retry(reminder_id)`:

- Performs a direct dictionary lookup `self._reminders[reminder_id]` and
  returns the existing reminder. It does not create a new reminder and does
  not mutate state.

## Idempotency Gap

The implementation **does not implement idempotency**. The `idempotency_key`
parameter is accepted for API compatibility but is thrown away
(`del idempotency_key`), so it has no effect on the outcome.

Consequence: two `create` calls with the same `idempotency_key` (and the same
customer/message) produce two distinct reminders with different `reminder_id`
values and different `created_at` timestamps.

Observed evidence (live Python against the installed package):

```text
IDEMPOTENCY first_id= R-000001
IDEMPOTENCY second_id= R-000002
IDEMPOTENCY same_object= False
IDEMPOTENCY duplicate_count= 1
```

The repository's own test `tests/test_reminders.py::test_create_is_idempotent_for_same_key`
fails against the current code with:

```text
reminder_id: 'R-000001' != 'R-000002'
```

A related input-validation gap exists in the same method: a blank/whitespace
`customer_id` is not rejected. `create("   ", ...)` returns a reminder instead
of raising `ValueError`:

```text
BLANK_CUSTOMER accepted id= R-000001 customer_repr= '   '
```

This is what makes `tests/test_reminders.py::test_create_rejects_blank_customer`
fail with `AssertionError: blank customer_id must be rejected`.

## Retry Behavior

`retry(reminder_id)` returns the already-stored reminder by key lookup and does
not create a second reminder. For an existing id, retry is effectively a
no-op read.

Observed evidence:

```text
RETRY retry_id= R-000001 original_id= R-000001
RETRY duplicate_count_after_retry= 0
```

The repository test `tests/test_reminders.py::test_retry_does_not_create_duplicate`
passes against the current code.

However, `retry` is not defensive: for an unknown `reminder_id` it raises a raw
`KeyError` instead of a domain error or a graceful "not found" response:

```text
RETRY_UNKNOWN raised KeyError= KeyError('R-999999')
```

The method docstring states that "A retry must not create a second reminder.
The implementation currently does not enforce this invariant." In the current
code the no-duplicate behavior happens to hold because `retry` only does a
lookup; what is not enforced is any explicit guard, unknown-id handling, or a
retry-count/timing contract, so the invariant is structural rather than
intentional.

## Evidence

Evidence collected from real command output and file contents (no source or
test modification was made).

1. Test suite result:

```text
$ .venv-linux/bin/python -m pytest
...
FAILED tests/test_reminders.py::test_create_is_idempotent_for_same_key - Asse...
FAILED tests/test_reminders.py::test_create_rejects_blank_customer - Assertio...
2 failed, 2 passed in 0.23s
```

2. Runtime demonstration of the idempotency gap and retry behavior (see the
   `IDEMPOTENCY`, `RETRY`, `RETRY_UNKNOWN`, and `BLANK_CUSTOMER` lines above).

3. `git diff --quiet -- src tests` returns exit code `0`, confirming `src/` and
   `tests/` are unmodified by this analysis.
