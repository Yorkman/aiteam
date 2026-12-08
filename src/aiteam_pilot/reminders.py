"""A deliberately small reminder domain used by the pilot tasks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Reminder:
    reminder_id: str
    customer_id: str
    due_at: datetime
    message: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class ReminderService:
    """In-memory reminder service.

    The current implementation intentionally lacks idempotency. Pilot tasks are
    expected to add it without weakening the existing tests.
    """

    def __init__(self) -> None:
        self._reminders: Dict[str, Reminder] = {}
        self._idempotency: Dict[str, Reminder] = {}
        self._sequence = 0

    def create(
        self,
        customer_id: str,
        due_at: datetime,
        message: str,
        idempotency_key: Optional[str] = None,
    ) -> Reminder:
        if not customer_id or not customer_id.strip():
            raise ValueError("customer_id must not be blank")

        if idempotency_key is not None and idempotency_key in self._idempotency:
            return self._idempotency[idempotency_key]

        self._sequence += 1
        reminder = Reminder(
            reminder_id=f"R-{self._sequence:06d}",
            customer_id=customer_id,
            due_at=due_at,
            message=message,
        )
        self._reminders[reminder.reminder_id] = reminder
        if idempotency_key is not None:
            self._idempotency[idempotency_key] = reminder
        return reminder

    def list_for_customer(self, customer_id: str) -> List[Reminder]:
        return [
            reminder
            for reminder in self._reminders.values()
            if reminder.customer_id == customer_id
        ]

    def duplicate_count(self, customer_id: str, message: str) -> int:
        matches = [
            reminder
            for reminder in self.list_for_customer(customer_id)
            if reminder.message == message
        ]
        return max(0, len(matches) - 1)

    def retry(self, reminder_id: str) -> Reminder:
        """Return the existing reminder.

        A retry must not create a second reminder. The implementation currently
        does not enforce this invariant.
        """
        return self._reminders[reminder_id]
