import unittest
from datetime import date, time
from uuid import UUID

from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.enums import DecisionAction, HandoffReason
from shramii_voice_agent.domain.models import ServiceSlotRecord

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
