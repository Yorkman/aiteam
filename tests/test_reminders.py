from datetime import datetime, timedelta, timezone

from aiteam_pilot.reminders import ReminderService


def test_create_and_list_reminder() -> None:
    service = ReminderService()
    due = datetime.now(timezone.utc) + timedelta(days=1)

    reminder = service.create("C-001", due, "保养提醒")

    assert reminder.reminder_id == "R-000001"
    assert service.list_for_customer("C-001") == [reminder]


def test_create_is_idempotent_for_same_key() -> None:
    service = ReminderService()
    due = datetime.now(timezone.utc) + timedelta(days=1)

    first = service.create("C-001", due, "保养提醒", idempotency_key="K-001")
    second = service.create("C-001", due, "保养提醒", idempotency_key="K-001")

    assert first == second
    assert service.duplicate_count("C-001", "保养提醒") == 0


def test_retry_does_not_create_duplicate() -> None:
    service = ReminderService()
    due = datetime.now(timezone.utc) + timedelta(days=1)
    reminder = service.create("C-001", due, "保养提醒")

    retried = service.retry(reminder.reminder_id)

    assert retried.reminder_id == reminder.reminder_id
    assert service.duplicate_count("C-001", "保养提醒") == 0


def test_create_rejects_blank_customer() -> None:
    service = ReminderService()
    due = datetime.now(timezone.utc) + timedelta(days=1)

    try:
        service.create("   ", due, "保养提醒")
    except ValueError as exc:
        assert "customer_id" in str(exc)
    else:
        raise AssertionError("blank customer_id must be rejected")
