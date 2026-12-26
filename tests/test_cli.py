import unittest
from datetime import date, time
from uuid import UUID

from shramii_voice_agent.cli import _schedule_state
from shramii_voice_agent.domain.enums import AssignmentStatus, VisitStatus, WaitingListStatus
from shramii_voice_agent.domain.models import (
    ScheduleAssignmentRecord,
    ServiceSlotRecord,
    VisitRecord,
    WaitingListEntryRecord,
)
from shramii_voice_agent.persistence.postgres import ScheduleSnapshot


class CliBatchTests(unittest.TestCase):
    def test_batch_state_maps_ten_visits_and_four_waitlist_entries(self) -> None:
        service_date = date(2027, 1, 5)
        visits = tuple(
            VisitRecord(
                visit_id=UUID(f"30000000-0000-4000-8000-{number:012d}"),
                customer_id=UUID(f"10000000-0000-4000-8000-{number:012d}"),
                service_date=service_date,
                status=VisitStatus.SCHEDULED,
            )
            for number in range(1, 11)
        )
        slots = tuple(
            ServiceSlotRecord(
                service_slot_id=UUID(f"40000000-0000-4000-8000-{number:012d}"),
                technician_id=UUID("20000000-0000-4000-8000-000000000001"),
                service_date=service_date,
                slot_code=f"slot-{number}",
                starts_at=time(8 + number),
                ends_at=time(9 + number),
            )
            for number in range(1, 7)
        )
        assignments = tuple(
            ScheduleAssignmentRecord(
                assignment_id=UUID(f"50000000-0000-4000-8000-{number:012d}"),
                visit_id=visits[number - 1].visit_id,
                service_slot_id=slots[number - 1].service_slot_id,
                service_date=service_date,
                status=AssignmentStatus.BOOKED,
            )
            for number in range(1, 7)
        )
        waiting = tuple(
            WaitingListEntryRecord(
                waiting_entry_id=UUID(f"60000000-0000-4000-8000-{number:012d}"),
                customer_id=visits[number + 5].customer_id,
                service_date=service_date,
                priority=number - 1,
                status=WaitingListStatus.WAITING,
            )
            for number in range(1, 5)
        )
        state = _schedule_state(
            ScheduleSnapshot(visits, slots, assignments, waiting), visits[0].visit_id
        )

        self.assertEqual(len(state["schedule_requests"]), 10)
        self.assertEqual(
            sum(request.waiting_entry_id is not None for request in state["schedule_requests"]),
            4,
        )
        self.assertEqual(len(state["existing_assignments"]), 6)
