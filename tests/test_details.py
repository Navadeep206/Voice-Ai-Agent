import unittest

from shramii_voice_agent.agents.details import DetailAgent, DetailNextStep
from shramii_voice_agent.domain.enums import DetailField, HandoffReason
from shramii_voice_agent.domain.models import ExtractedVisitDetails


class _Extractor:
    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    def extract(self, transcript_text: str):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def _details(**overrides):
    values = {
        "language": "en",
        "appliance_problem": "refrigerator cooling issue",
        "address_landmark": "Lotus Park",
        "preferred_slot_code": "morning-1",
        "confidence": 0.95,
        "uncertain_fields": [],
    }
    values.update(overrides)
    return ExtractedVisitDetails.model_validate(values)


class DetailAgentTests(unittest.TestCase):
    def test_complete_details_are_ready(self) -> None:
        result = DetailAgent(_Extractor(_details())).process("refrigerator issue near Lotus Park, morning-1")
        self.assertEqual(result.next_step, DetailNextStep.READY_FOR_DECISION)

    def test_uncertain_slot_requests_clarification(self) -> None:
        extractor = _Extractor(_details(preferred_slot_code=None, uncertain_fields=[DetailField.PREFERRED_SLOT_CODE]))
        result = DetailAgent(extractor).process("Come sometime after lunch, maybe.")
        self.assertEqual(result.next_step, DetailNextStep.ASK_CLARIFICATION)
        self.assertEqual(result.clarification_fields, (DetailField.PREFERRED_SLOT_CODE,))

    def test_urgent_issue_bypasses_extractor(self) -> None:
        extractor = _Extractor(_details())
        result = DetailAgent(extractor).process("There are sparks and a burning smell.")
        self.assertEqual(result.next_step, DetailNextStep.HUMAN_HANDOFF)
        self.assertEqual(result.handoff_reason, HandoffReason.URGENT_ISSUE)
        self.assertEqual(extractor.calls, 0)

    def test_extractor_failure_hands_off(self) -> None:
        result = DetailAgent(_Extractor(error=RuntimeError("model unavailable"))).process("refrigerator issue")
        self.assertEqual(result.next_step, DetailNextStep.HUMAN_HANDOFF)
        self.assertEqual(result.handoff_reason, HandoffReason.TECHNICAL_FAILURE)
