import unittest
from datetime import date
from uuid import UUID

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.enums import InteractionEventType
from shramii_voice_agent.persistence.workflow import WorkflowPersistence


class _PostgresRecorder:
    def __init__(self) -> None:
        self.responses = []

    def record_call_response(self, response) -> None:
        self.responses.append(response)

    def persist_schedule(self, entries) -> None:
        self.schedule_entries = entries


class _MongoRecorder:
    def __init__(self) -> None:
        self.events = []

    def record_event(self, event) -> bool:
        self.events.append(event)
        return True


class WorkflowPersistenceTests(unittest.TestCase):
    def test_repeated_invalid_call_writes_one_handoff_event(self) -> None:
        caller = CallingAgent(
            interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
            customer_id=UUID("10000000-0000-4000-8000-000000000001"),
            visit_id=UUID("30000000-0000-4000-8000-000000000001"),
        )
        caller.handle_menu_response("7")
        result = caller.handle_menu_response("7")
        postgres = _PostgresRecorder()
        mongo = _MongoRecorder()

        WorkflowPersistence(postgres, mongo).record_call(result)

        self.assertEqual(len(postgres.responses), 1)
        handoffs = [event for event in mongo.events if event.event_type == InteractionEventType.HUMAN_HANDOFF]
        self.assertEqual(len(handoffs), 1)

    def test_schedule_handoff_is_recorded_once_as_handoff_event(self) -> None:
        service_date = date(2027, 1, 5)
        visit_id = UUID("30000000-0000-4000-8000-000000000001")
        entries = SchedulePlanner().plan(
            service_date=service_date,
            requests=[ScheduleRequest(visit_id, service_date)],
            slots=[],
        )
        mongo = _MongoRecorder()

        WorkflowPersistence(_PostgresRecorder(), mongo).record_schedule(
            UUID("90000000-0000-4000-8000-000000000001"),
            UUID("10000000-0000-4000-8000-000000000001"),
            entries,
        )

        handoffs = [
            event
            for event in mongo.events
            if event.decision and event.decision.handoff_required
        ]
        self.assertEqual(len(handoffs), 1)
        self.assertEqual(handoffs[0].event_type, InteractionEventType.HUMAN_HANDOFF)
