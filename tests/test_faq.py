import unittest

from shramii_voice_agent.agents.faq import FaqAgent, FaqNextStep
from shramii_voice_agent.domain.enums import HandoffReason
from shramii_voice_agent.knowledge.retrieval import KnowledgeChunk, LocalKnowledgeIndex


class _BrokenRetriever:
    def retrieve(self, question: str):
        raise RuntimeError("index unavailable")


class FaqAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.index = LocalKnowledgeIndex([
            KnowledgeChunk("faq", "Visit changes", "A visit can be rescheduled by request."),
            KnowledgeChunk("pricing", "Repair price", "No verified repair price is currently available.", True),
        ])

    def test_supported_question_returns_source_text(self) -> None:
        result = FaqAgent(self.index).answer("Can I reschedule my visit?")
        self.assertEqual(result.next_step, FaqNextStep.ANSWER)
        self.assertIn("rescheduled", result.answer)

    def test_price_question_preserves_handoff(self) -> None:
        result = FaqAgent(self.index).answer("How much is the repair price?")
        self.assertEqual(result.next_step, FaqNextStep.ANSWER_AND_HANDOFF)
        self.assertEqual(result.handoff_reason, HandoffReason.UNKNOWN_FAQ_ANSWER)

    def test_missing_or_failed_retrieval_hands_off(self) -> None:
        missing = FaqAgent(self.index).answer("What is your warranty period?")
        failed = FaqAgent(_BrokenRetriever()).answer("Can I reschedule?")
        self.assertEqual(missing.next_step, FaqNextStep.HUMAN_HANDOFF)
        self.assertEqual(failed.handoff_reason, HandoffReason.TECHNICAL_FAILURE)
