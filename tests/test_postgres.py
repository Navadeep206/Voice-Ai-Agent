from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import UUID
import unittest

from shramii_voice_agent.agents.scheduling import SchedulePlanEntry
from shramii_voice_agent.domain.enums import CallOutcome, DecisionAction, HandoffReason, Urgency
from shramii_voice_agent.domain.models import (
    CallResponseRecord,
    DecisionRecord,
    ScheduleAssignmentRecord,
)
from shramii_voice_agent.persistence.postgres import PostgresRepository


def _response() -> CallResponseRecord:
    return CallResponseRecord(
        response_id=UUID("80000000-0000-4000-8000-000000000001"),
        interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
        customer_id=UUID("10000000-0000-4000-8000-000000000001"),
        visit_id=UUID("30000000-0000-4000-8000-000000000001"),
        attempt_number=1,
        outcome=CallOutcome.CONFIRMED,
        selected_option="1",
        occurred_at=datetime(2027, 1, 4, tzinfo=timezone.utc),
    )


def _repository_for(connection):
    pool = MagicMock()
    pool.connection.return_value.__enter__.return_value = connection
    return PostgresRepository("postgresql://example", pool=pool)


class PostgresRepositoryTests(unittest.TestCase):
    def test_close_releases_the_injected_connection_pool(self) -> None:
        pool = MagicMock()

        PostgresRepository("postgresql://example", pool=pool).close()

        pool.close.assert_called_once_with()

    def test_schedule_handoff_marks_visit_needs_human_and_cancels_old_booking(self) -> None:
        connection = MagicMock()
        connection.__enter__.return_value = connection
        entry = SchedulePlanEntry(
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
            waiting_entry_id=None,
            decision=DecisionRecord(
                action=DecisionAction.HUMAN_HANDOFF,
                reason="Urgent safety issue needs a person.",
                handoff_required=True,
                handoff_reason=HandoffReason.URGENT_ISSUE,
                urgency=Urgency.URGENT,
            ),
        )
        connection.execute.return_value.fetchall.return_value = [(entry.visit_id,)]
        _repository_for(connection).persist_schedule((entry,))

        self.assertEqual(connection.execute.call_count, 1)
        self.assertIn("status = 'cancelled'", connection.execute.call_args.args[0])
        self.assertIn("status = 'needs_human'", connection.execute.call_args.args[0])

    def test_duplicate_attempt_is_checked_when_insert_returning_has_no_row(self) -> None:
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.side_effect = [
            None,
            (
                UUID("10000000-0000-4000-8000-000000000001"),
                UUID("30000000-0000-4000-8000-000000000001"),
                "confirmed",
                "1",
            ),
        ]
        _repository_for(connection).record_call_response(_response())

        self.assertEqual(connection.execute.call_count, 2)

    def test_duplicate_attempt_with_different_payload_is_rejected(self) -> None:
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.side_effect = [None, (UUID(int=1), None, "cancelled", "2")]
        with self.assertRaisesRegex(ValueError, "different response data"):
            _repository_for(connection).record_call_response(_response())

    def test_schedule_assignments_use_one_bulk_insert_and_set_updates(self) -> None:
        service_date = _response().occurred_at.date()
        visit_ids = [UUID(f"30000000-0000-4000-8000-{number:012d}") for number in (1, 2)]
        slot_ids = [UUID(f"40000000-0000-4000-8000-{number:012d}") for number in (1, 2)]
        assignments = [
            ScheduleAssignmentRecord(
                assignment_id=UUID(f"50000000-0000-4000-8000-{number:012d}"),
                visit_id=visit_ids[number - 1],
                service_slot_id=slot_ids[number - 1],
                service_date=service_date,
            )
            for number in (1, 2)
        ]
        entries = tuple(
            SchedulePlanEntry(
                visit_id=assignment.visit_id,
                waiting_entry_id=None,
                assignment=assignment,
                decision=DecisionRecord(action=DecisionAction.SCHEDULED, reason="assigned"),
            )
            for assignment in assignments
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.side_effect = [
            MagicMock(fetchall=MagicMock(return_value=[
                (item.visit_id, item.service_slot_id, item.service_date) for item in assignments
            ])),
            MagicMock(fetchall=MagicMock(return_value=[(visit_id,) for visit_id in visit_ids])),
        ]
        connection.cursor.return_value.__enter__.return_value = MagicMock()

        _repository_for(connection).persist_schedule(entries)

        self.assertEqual(connection.cursor.return_value.__enter__.return_value.executemany.call_count, 1)
        self.assertEqual(connection.execute.call_count, 2)
