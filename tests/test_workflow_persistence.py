import unittest
from uuid import UUID

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.domain.enums import InteractionEventType
from shramii_voice_agent.persistence.workflow import WorkflowPersistence


class _PostgresRecorder:
    def __init__(self) -> None:
        self.responses = []

    def record_call_response(self, response) -> None:
        self.responses.append(response)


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
