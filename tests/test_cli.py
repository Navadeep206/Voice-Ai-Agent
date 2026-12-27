from contextlib import redirect_stdout
from datetime import date, time
from io import StringIO
import unittest
from unittest.mock import patch
from uuid import UUID

from shramii_voice_agent.cli import (
    _interactive,
    _knowledge_index,
    _run_detail_operation,
    _schedule_state,
    main,
)
from shramii_voice_agent.agents.details import DetailNextStep
from shramii_voice_agent.domain.enums import AssignmentStatus, VisitStatus, WaitingListStatus
from shramii_voice_agent.domain.models import (
    ScheduleAssignmentRecord,
    ServiceSlotRecord,
    VisitRecord,
    WaitingListEntryRecord,
)
from shramii_voice_agent.persistence.postgres import ScheduleSnapshot


class CliBatchTests(unittest.TestCase):
    def test_knowledge_index_is_cached_for_repeated_service_composition(self) -> None:
        _knowledge_index.cache_clear()
        try:
            first = _knowledge_index()
            second = _knowledge_index()
            self.assertIs(first, second)
        finally:
            _knowledge_index.cache_clear()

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

    def test_schedule_state_filters_inactive_visits_but_keeps_active_visit(self) -> None:
        service_date = date(2027, 1, 5)
        visits = tuple(
            VisitRecord(
                visit_id=UUID(f"30000000-0000-4000-8000-{number:012d}"),
                customer_id=UUID(f"10000000-0000-4000-8000-{number:012d}"),
                service_date=service_date,
                status=status,
            )
            for number, status in (
                (1, VisitStatus.CANCELLED),
                (2, VisitStatus.COMPLETED),
                (3, VisitStatus.NEEDS_HUMAN),
                (4, VisitStatus.SCHEDULED),
            )
        )
        snapshot = ScheduleSnapshot(visits, (), (), ())

        requests = _schedule_state(snapshot, visits[0].visit_id)["schedule_requests"]

        self.assertEqual(
            {request.visit_id for request in requests},
            {visits[0].visit_id, visits[3].visit_id},
        )

    def test_waitlist_schedule_state_does_not_keep_terminal_visit_as_active(self) -> None:
        visit = VisitRecord(
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
            customer_id=UUID("10000000-0000-4000-8000-000000000001"),
            service_date=date(2027, 1, 5),
            status=VisitStatus.CANCELLED,
        )

        state = _schedule_state(ScheduleSnapshot((visit,), (), (), ()), None)

        self.assertEqual(state["schedule_requests"], [])

    def test_reschedule_follow_up_correction_ends_cli_before_details(self) -> None:
        with patch(
            "builtins.input",
            side_effect=["1", "Actually, I will not be home"],
        ) as prompt:
            with redirect_stdout(StringIO()):
                result = _interactive(None)

        self.assertEqual(result, 0)
        self.assertEqual(prompt.call_count, 2)

    def test_detail_clarification_does_not_load_schedule_snapshot(self) -> None:
        class _Graph:
            def __init__(self):
                self.operations = []

            def invoke(self, state):
                self.operations.append(state["operation"])
                return {"detail_result": type("Detail", (), {"next_step": DetailNextStep.ASK_CLARIFICATION})()}

        class _Persistence:
            def load_schedule_snapshot(self, service_date):
                raise AssertionError("clarification should not read the schedule")

        graph = _Graph()
        result = _run_detail_operation(
            graph,
            _Persistence(),
            UUID("30000000-0000-4000-8000-000000000001"),
            "Need the exact preferred time.",
        )

        self.assertEqual(result["detail_result"].next_step, DetailNextStep.ASK_CLARIFICATION)
        self.assertEqual(graph.operations, ["details"])

    def test_ready_details_load_schedule_once_and_run_schedule_operation(self) -> None:
        service_date = date(2027, 1, 5)
        visit = VisitRecord(
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
            customer_id=UUID("10000000-0000-4000-8000-000000000001"),
            service_date=service_date,
            status=VisitStatus.CONFIRMED,
        )

        class _Graph:
            def __init__(self):
                self.operations = []

            def invoke(self, state):
                self.operations.append(state["operation"])
                if state["operation"] == "details":
                    return {"detail_result": type("Detail", (), {"next_step": DetailNextStep.READY_FOR_DECISION})()}
                return {"schedule_result": ("scheduled",)}

        class _Persistence:
            loads = 0

            def load_schedule_snapshot(self, requested_date):
                self.loads += 1
                return ScheduleSnapshot((visit,), (), (), ())

        graph = _Graph()
        persistence = _Persistence()
        result = _run_detail_operation(
            graph,
            persistence,
            visit.visit_id,
            "Fridge leak near Lotus Park, morning-1.",
        )

        self.assertEqual(persistence.loads, 1)
        self.assertEqual(graph.operations, ["details", "schedule"])
        self.assertEqual(result["schedule_result"], ("scheduled",))

    def test_persisted_schedule_can_be_inspected_from_cli(self) -> None:
        persistence = type("Persistence", (), {
            "list_schedule_by_technician": lambda self, service_date: [{"technician": "Ada"}],
            "close": lambda self: None,
        })()
        output = StringIO()
        with (
            patch("sys.argv", ["shramii-demo", "--persist", "--show-schedule"]),
            patch("shramii_voice_agent.cli.create_workflow_persistence", return_value=persistence),
            redirect_stdout(output),
        ):
            result = main()

        self.assertEqual(result, 0)
        self.assertIn('"technician": "Ada"', output.getvalue())

    def test_persisted_handoffs_can_be_inspected_from_cli(self) -> None:
        persistence = type("Persistence", (), {
            "find_handoffs": lambda self: [{"event_type": "human_handoff"}],
            "close": lambda self: None,
        })()
        output = StringIO()
        with (
            patch("sys.argv", ["shramii-demo", "--persist", "--show-handoffs"]),
            patch("shramii_voice_agent.cli.create_workflow_persistence", return_value=persistence),
            redirect_stdout(output),
        ):
            result = main()

        self.assertEqual(result, 0)
        self.assertIn('"event_type": "human_handoff"', output.getvalue())
