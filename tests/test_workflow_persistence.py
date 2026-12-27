import unittest
from datetime import date
from uuid import UUID

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.faq import FaqAgentResult, FaqNextStep
from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.agents.details import DetailAgentResult, DetailNextStep
from shramii_voice_agent.domain.enums import DetailField, HandoffReason, InteractionEventType
from shramii_voice_agent.domain.models import ExtractedVisitDetails
from shramii_voice_agent.persistence.workflow import WorkflowPersistence


class _PostgresRecorder:
    def __init__(self) -> None:
        self.responses = []
        self.human_handoffs = []

    def record_call_response(self, response) -> None:
        self.responses.append(response)

    def persist_schedule(self, entries) -> None:
        self.schedule_entries = entries

    def mark_visit_needs_human(self, visit_id) -> None:
        self.human_handoffs.append(visit_id)


class _MongoRecorder:
    def __init__(self) -> None:
        self.events = []
        self.event_batches = []

    def record_event(self, event) -> bool:
        self.events.append(event)
        return True

    def record_events(self, events) -> int:
        self.event_batches.append(tuple(events))
        self.events.extend(events)
        return len(events)


class WorkflowPersistenceTests(unittest.TestCase):
    def test_detail_retries_reuse_attempt_id_and_new_attempts_get_new_ids(self) -> None:
        details = ExtractedVisitDetails.model_validate({
            "language": "en", "appliance_problem": "fridge leak",
            "address_landmark": "Lotus Park", "preferred_slot_code": "morning-1",
            "confidence": 0.8, "uncertain_fields": [DetailField.PREFERRED_SLOT_CODE],
        })
        result = DetailAgentResult(
            transcript_text="same clarification", details=details,
            next_step=DetailNextStep.ASK_CLARIFICATION,
            message="Could you clarify which time you prefer?",
        )
        mongo = _MongoRecorder()
        persistence = WorkflowPersistence(_PostgresRecorder(), mongo)
        interaction_id = UUID("90000000-0000-4000-8000-000000000001")
        customer_id = UUID("10000000-0000-4000-8000-000000000001")

        persistence.record_details(
            interaction_id, customer_id, None, result, attempt_number=1
        )
        persistence.record_details(
            interaction_id, customer_id, None, result, attempt_number=1
        )
        persistence.record_details(
            interaction_id, customer_id, None, result, attempt_number=2
        )

        self.assertEqual(len(mongo.events), 3)
        self.assertEqual(mongo.events[0].event_id, mongo.events[1].event_id)
        self.assertNotEqual(mongo.events[0].event_id, mongo.events[2].event_id)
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

    def test_unknown_faq_retry_keeps_event_id_and_does_not_cancel_visit(self) -> None:
        interaction_id = UUID("90000000-0000-4000-8000-000000000001")
        visit_id = UUID("30000000-0000-4000-8000-000000000001")
        result = FaqAgentResult(
            question="How much will the repair cost?",
            answer="A verified repair price is not available.",
            source_id=None,
            source_title=None,
            next_step=FaqNextStep.ANSWER_AND_HANDOFF,
            handoff_reason=HandoffReason.UNKNOWN_FAQ_ANSWER,
        )
        postgres = _PostgresRecorder()
        mongo = _MongoRecorder()
        persistence = WorkflowPersistence(postgres, mongo)

        persistence.record_faq(interaction_id, UUID(int=1), visit_id, result)
        persistence.record_faq(interaction_id, UUID(int=1), visit_id, result)
        persistence.record_faq(
            interaction_id, UUID(int=1), visit_id, result, attempt_number=2
        )

        faq_events = [event for event in mongo.events if event.event_type == InteractionEventType.FAQ_LOOKUP]
        self.assertEqual(faq_events[0].event_id, faq_events[1].event_id)
        self.assertNotEqual(faq_events[0].event_id, faq_events[2].event_id)
        self.assertEqual(postgres.human_handoffs, [])

    def test_urgent_faq_marks_visit_for_human_review(self) -> None:
        interaction_id = UUID("90000000-0000-4000-8000-000000000001")
        visit_id = UUID("30000000-0000-4000-8000-000000000001")
        result = FaqAgentResult(
            question="There is smoke from my fridge.",
            answer=None,
            source_id=None,
            source_title=None,
            next_step=FaqNextStep.URGENT_ISSUE,
            handoff_reason=HandoffReason.URGENT_ISSUE,
        )
        postgres = _PostgresRecorder()

        WorkflowPersistence(postgres, _MongoRecorder()).record_faq(
            interaction_id, UUID(int=1), visit_id, result
        )

        self.assertEqual(postgres.human_handoffs, [visit_id])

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
        self.assertEqual(len(mongo.event_batches), 1)
