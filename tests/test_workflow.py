from uuid import UUID
import unittest

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.details import DetailAgent
from shramii_voice_agent.agents.faq import FaqAgent
from shramii_voice_agent.agents.scheduling import SchedulePlanner
from shramii_voice_agent.graph.workflow import WorkflowServices, build_voice_graph
from shramii_voice_agent.knowledge.retrieval import KnowledgeChunk, LocalKnowledgeIndex


class _Extractor:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def extract(self, transcript_text: str) -> dict[str, object]:
        self.calls.append(transcript_text)
        return {
            "language": "en",
            "appliance_problem": "refrigerator cooling issue",
            "address_landmark": "Lotus Park",
            "preferred_slot_code": "morning-1",
            "confidence": 0.95,
            "uncertain_fields": [],
        }


def _services(extractor: _Extractor) -> WorkflowServices:
    caller = CallingAgent(
        interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
        customer_id=UUID("10000000-0000-4000-8000-000000000001"),
        visit_id=UUID("30000000-0000-4000-8000-000000000001"),
    )
    faq = FaqAgent(LocalKnowledgeIndex([
        KnowledgeChunk("faq", "Visits", "A visit can be rescheduled by request.")
    ]))
    return WorkflowServices(caller, DetailAgent(extractor), faq, SchedulePlanner())


class WorkflowRoutingTests(unittest.TestCase):
    def test_call_follow_up_reschedule_does_not_fall_through_to_details(self) -> None:
        extractor = _Extractor()
        services = _services(extractor)
        services.calling.handle_menu_response("1")
        graph = build_voice_graph(services)

        result = graph.invoke({
            "operation": "call_follow_up",
            "follow_up_text": "Actually, I will not be home tomorrow.",
            # This field used to make the outcome-based route invoke details again.
            "detail_transcript": "Actually, I will not be home tomorrow.",
        })

        self.assertEqual(result["call_result"].response.outcome.value, "reschedule_requested")
        self.assertNotIn("detail_result", result)
        self.assertEqual(extractor.calls, [])


    def test_confirming_menu_response_can_enter_details(self) -> None:
        extractor = _Extractor()
        graph = build_voice_graph(_services(extractor))

        result = graph.invoke({
            "operation": "call_menu",
            "menu_response": "1",
            "detail_transcript": "Refrigerator issue near Lotus Park, morning-1.",
        })

        self.assertEqual(result["detail_result"].next_step.value, "ready_for_decision")
        self.assertEqual(extractor.calls, ["Refrigerator issue near Lotus Park, morning-1."])
