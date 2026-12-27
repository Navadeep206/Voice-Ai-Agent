import unittest
from datetime import date, time
from uuid import UUID

from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.enums import DecisionAction, HandoffReason
from shramii_voice_agent.domain.models import ServiceSlotRecord
from shramii_voice_agent.domain.models import ScheduleAssignmentRecord

SERVICE_DATE = date(2027, 1, 5)


def _slot(number: int, code: str, start: int) -> ServiceSlotRecord:
    return ServiceSlotRecord(
        service_slot_id=UUID(f"40000000-0000-4000-8000-{number:012d}"),
        technician_id=UUID("20000000-0000-4000-8000-000000000001"),
        service_date=SERVICE_DATE,
        slot_code=code,
        starts_at=time(start),
        ends_at=time(start + 1),
    )


class SchedulePlannerTests(unittest.TestCase):
    def test_waitlist_uses_earliest_open_slot(self) -> None:
        slots = [_slot(1, "morning-1", 9), _slot(2, "morning-2", 10)]
        request = ScheduleRequest(
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
            service_date=SERVICE_DATE,
            waiting_entry_id=UUID("60000000-0000-4000-8000-000000000001"),
        )
        result = SchedulePlanner().plan(service_date=SERVICE_DATE, requests=[request], slots=slots)
        self.assertEqual(result[0].decision.action, DecisionAction.WAITING_LIST_FILLED)
        self.assertEqual(result[0].assignment.service_slot_id, slots[0].service_slot_id)

    def test_waitlist_prefers_explicit_preferred_slot(self) -> None:
        slots = [_slot(1, "morning-1", 9), _slot(2, "morning-2", 10)]
        request = ScheduleRequest(
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
            service_date=SERVICE_DATE,
            preferred_slot_code="morning-2",
            waiting_entry_id=UUID("60000000-0000-4000-8000-000000000001"),
        )
        result = SchedulePlanner().plan(service_date=SERVICE_DATE, requests=[request], slots=slots)
        self.assertEqual(result[0].assignment.service_slot_id, slots[1].service_slot_id)

    def test_full_preferred_slot_hands_off_without_rebooking(self) -> None:
        slots = [_slot(1, "morning-1", 9), _slot(2, "afternoon-1", 13)]
        assigned = ScheduleRequest(
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
            service_date=SERVICE_DATE,
            preferred_slot_code="morning-1",
        )
        waiting = ScheduleRequest(
            visit_id=UUID("30000000-0000-4000-8000-000000000002"),
            service_date=SERVICE_DATE,
            preferred_slot_code="morning-1",
        )
        result = SchedulePlanner().plan(service_date=SERVICE_DATE, requests=[assigned, waiting], slots=slots)
        self.assertEqual(result[1].decision.handoff_reason, HandoffReason.SLOT_UNAVAILABLE)
        self.assertEqual(result[1].available_slot_codes, ("afternoon-1",))

    def test_duplicate_visit_in_batch_is_rejected(self) -> None:
        visit_id = UUID("30000000-0000-4000-8000-000000000001")
        requests = [ScheduleRequest(visit_id, SERVICE_DATE), ScheduleRequest(visit_id, SERVICE_DATE)]
        with self.assertRaisesRegex(ValueError, "each visit can appear only once"):
            SchedulePlanner().plan(service_date=SERVICE_DATE, requests=requests, slots=[])

    def test_urgent_existing_booking_is_handed_off_for_persistence_cancellation(self) -> None:
        visit_id = UUID("30000000-0000-4000-8000-000000000001")
        slot = _slot(1, "morning-1", 9)
        existing = ScheduleAssignmentRecord(
            assignment_id=UUID("50000000-0000-4000-8000-000000000001"),
            visit_id=visit_id,
            service_slot_id=slot.service_slot_id,
            service_date=SERVICE_DATE,
        )
        result = SchedulePlanner().plan(
            service_date=SERVICE_DATE,
            requests=[ScheduleRequest(visit_id, SERVICE_DATE, urgent=True)],
            slots=[slot],
            existing_assignments=[existing],
        )
        self.assertTrue(result[0].decision.handoff_required)
        self.assertIsNone(result[0].assignment)

    def test_overlap_index_preserves_nested_interval_guard(self) -> None:
        existing_slot = ServiceSlotRecord(
            service_slot_id=UUID("40000000-0000-4000-8000-000000000001"),
            technician_id=UUID("20000000-0000-4000-8000-000000000001"),
            service_date=SERVICE_DATE,
            slot_code="long-existing",
            starts_at=time(9),
            ends_at=time(14),
        )
        overlapping = ServiceSlotRecord(
            service_slot_id=UUID("40000000-0000-4000-8000-000000000002"),
            technician_id=existing_slot.technician_id,
            service_date=SERVICE_DATE,
            slot_code="midday",
            starts_at=time(10),
            ends_at=time(11),
        )
        available = ServiceSlotRecord(
            service_slot_id=UUID("40000000-0000-4000-8000-000000000003"),
            technician_id=existing_slot.technician_id,
            service_date=SERVICE_DATE,
            slot_code="afternoon",
            starts_at=time(15),
            ends_at=time(16),
        )
        existing_assignment = ScheduleAssignmentRecord(
            assignment_id=UUID("50000000-0000-4000-8000-000000000001"),
            visit_id=UUID("30000000-0000-4000-8000-000000000002"),
            service_slot_id=existing_slot.service_slot_id,
            service_date=SERVICE_DATE,
        )

        result = SchedulePlanner().plan(
            service_date=SERVICE_DATE,
            requests=[ScheduleRequest(
                UUID("30000000-0000-4000-8000-000000000001"),
                SERVICE_DATE,
                preferred_slot_code="midday",
            )],
            slots=[existing_slot, overlapping, available],
            existing_assignments=[existing_assignment],
        )[0]

        self.assertEqual(result.decision.handoff_reason, HandoffReason.SLOT_UNAVAILABLE)
        self.assertEqual(result.available_slot_codes, ("afternoon",))

    def test_overlap_index_does_not_include_later_intervals_in_earlier_prefix(self) -> None:
        early = _slot(1, "early", 9)
        middle = _slot(2, "middle", 11)
        late = _slot(3, "late", 14)
        existing = ScheduleAssignmentRecord(
            assignment_id=UUID("50000000-0000-4000-8000-000000000001"),
            visit_id=UUID("30000000-0000-4000-8000-000000000003"),
            service_slot_id=late.service_slot_id,
            service_date=SERVICE_DATE,
        )
        requests = [
            ScheduleRequest(
                UUID("30000000-0000-4000-8000-000000000001"),
                SERVICE_DATE,
                preferred_slot_code="early",
            ),
            ScheduleRequest(
                UUID("30000000-0000-4000-8000-000000000002"),
                SERVICE_DATE,
                preferred_slot_code="middle",
                waiting_entry_id=UUID("60000000-0000-4000-8000-000000000001"),
            ),
        ]

        result = SchedulePlanner().plan(
            service_date=SERVICE_DATE,
            requests=requests,
            slots=[early, middle, late],
            existing_assignments=[existing],
        )

        self.assertEqual(result[0].assignment.service_slot_id, early.service_slot_id)
        self.assertEqual(result[1].assignment.service_slot_id, middle.service_slot_id)
