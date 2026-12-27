import unittest
from pathlib import Path

from shramii_voice_agent.agents.faq import FaqAgent, FaqNextStep
from shramii_voice_agent.domain.enums import HandoffReason
from shramii_voice_agent.knowledge.hybrid import HybridKnowledgeIndex
from shramii_voice_agent.knowledge.retrieval import KnowledgeChunk, LocalKnowledgeIndex


class _BrokenRetriever:
    def retrieve(self, question: str):
        raise RuntimeError("index unavailable")


class _AnswerSynthesizer:
    def __init__(self, answer: str = "A visit can be rescheduled by request.", error: bool = False):
        self.answer = answer
        self.error = error
        self.calls = []

    def synthesize(self, question, passage, *, requires_handoff):
        self.calls.append((question, passage, requires_handoff))
        if self.error:
            raise RuntimeError("Gemini unavailable")
        return self.answer


class _Embedder:
    def __init__(self, vectors, *, error: bool = False) -> None:
        self.vectors = vectors
        self.error = error

    def embed_documents(self, texts):
        if self.error:
            raise RuntimeError("embedding service unavailable")
        return self.vectors

    def embed_query(self, text):
        if self.error:
            raise RuntimeError("embedding service unavailable")
        return [1.0, 0.0]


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

    def test_synthesized_answer_uses_retrieved_passage_and_keeps_source_metadata(self) -> None:
        synthesizer = _AnswerSynthesizer("You can request a new visit time.")

        result = FaqAgent(self.index, synthesizer=synthesizer).answer(
            "Can I move my appointment?"
        )

        self.assertEqual(result.answer, "You can request a new visit time.")
        self.assertEqual(result.source_title, "Visit changes")
        self.assertEqual(synthesizer.calls[0][1], "A visit can be rescheduled by request.")
        self.assertFalse(synthesizer.calls[0][2])

    def test_synthesis_failure_falls_back_to_retrieved_source_text(self) -> None:
        result = FaqAgent(
            self.index,
            synthesizer=_AnswerSynthesizer(error=True),
        ).answer("Can I reschedule my visit?")

        self.assertEqual(result.answer, "A visit can be rescheduled by request.")
        self.assertEqual(result.next_step, FaqNextStep.ANSWER)

    def test_handoff_passage_stays_verbatim_instead_of_being_rephrased(self) -> None:
        synthesizer = _AnswerSynthesizer("The repair price is confirmed.")

        result = FaqAgent(self.index, synthesizer=synthesizer).answer(
            "How much is the repair price?"
        )

        self.assertEqual(result.next_step, FaqNextStep.ANSWER_AND_HANDOFF)
        self.assertEqual(result.answer, self.index.chunks[1].text)
        self.assertEqual(synthesizer.calls, [])

    def test_hindi_price_and_reschedule_queries_match_english_sources(self) -> None:
        knowledge_dir = Path(__file__).resolve().parents[1] / "data/knowledge"
        index = LocalKnowledgeIndex.from_files([
            knowledge_dir / "faq.md",
            knowledge_dir / "price-list.md",
        ])
        price = index.retrieve("मरम्मत की कीमत क्या है?")
        reschedule = index.retrieve("क्या मैं अपनी विज़िट का समय बदल सकता हूँ?")
        self.assertEqual(price.chunk.source_id, "price-list")
        self.assertEqual(reschedule.chunk.source_id, "faq")

    def test_price_question_preserves_handoff(self) -> None:
        result = FaqAgent(self.index).answer("How much is the repair price?")
        self.assertEqual(result.next_step, FaqNextStep.ANSWER_AND_HANDOFF)
        self.assertEqual(result.handoff_reason, HandoffReason.UNKNOWN_FAQ_ANSWER)

    def test_sample_inspection_fee_is_answered_without_repair_quote_handoff(self) -> None:
        knowledge_dir = Path(__file__).resolve().parents[1] / "data/knowledge"
        index = LocalKnowledgeIndex.from_files([
            knowledge_dir / "faq.md",
            knowledge_dir / "price-list.md",
        ])

        result = FaqAgent(index).answer("What is the visit and inspection fee?")

        self.assertEqual(result.next_step, FaqNextStep.ANSWER)
        self.assertIn("INR 199", result.answer)
        self.assertIn("fictional sample", result.answer)

    def test_repair_price_range_still_hands_off_for_verified_quote(self) -> None:
        knowledge_dir = Path(__file__).resolve().parents[1] / "data/knowledge"
        index = LocalKnowledgeIndex.from_files([
            knowledge_dir / "faq.md",
            knowledge_dir / "price-list.md",
        ])

        result = FaqAgent(index).answer("How much will refrigerator repair cost?")

        self.assertEqual(result.next_step, FaqNextStep.ANSWER_AND_HANDOFF)
        self.assertIn("INR 499", result.answer)

    def test_missing_or_failed_retrieval_hands_off(self) -> None:
        missing = FaqAgent(self.index).answer("What is your warranty period?")
        failed = FaqAgent(_BrokenRetriever()).answer("Can I reschedule?")
        self.assertEqual(missing.next_step, FaqNextStep.HUMAN_HANDOFF)
        self.assertEqual(failed.handoff_reason, HandoffReason.TECHNICAL_FAILURE)

    def test_semantic_match_can_retrieve_a_paraphrase(self) -> None:
        chunks = [
            KnowledgeChunk("faq", "Visit changes", "A visit can be rescheduled by request."),
            KnowledgeChunk("pricing", "Repair price", "No verified repair price is currently available.", True),
        ]
        index = HybridKnowledgeIndex(
            chunks,
            document_embedder=_Embedder([[1.0, 0.0], [0.0, 1.0]]),
            query_embedder=_Embedder([]),
        )
        result = index.retrieve("Can I adjust my booking?")
        self.assertEqual(result.chunk.source_id, "faq")
        self.assertGreaterEqual(result.score, 0.55)

    def test_embedding_failure_falls_back_to_local_index(self) -> None:
        chunks = [KnowledgeChunk("faq", "Visit changes", "A visit can be rescheduled by request.")]
        index = HybridKnowledgeIndex(
            chunks,
            document_embedder=_Embedder([], error=True),
            query_embedder=_Embedder([], error=True),
        )
        result = index.retrieve("Can I reschedule my visit?")
        self.assertEqual(result.chunk.source_id, "faq")

    def test_weak_semantic_match_falls_back_to_lexical_chunk(self) -> None:
        chunks = [
            KnowledgeChunk("other", "Unrelated", "Information about a different topic."),
            KnowledgeChunk("faq", "Visit changes", "A visit can be rescheduled by request."),
        ]
        index = HybridKnowledgeIndex(
            chunks,
            document_embedder=_Embedder([[0.1, 1.0], [0.0, 1.0]]),
            query_embedder=_Embedder([]),
        )

        result = index.retrieve("Can I reschedule my visit?")

        self.assertIsNotNone(result)
        self.assertEqual(result.chunk.source_id, "faq")

    def test_ambiguous_semantic_match_falls_back_to_lexical_chunk(self) -> None:
        chunks = [
            KnowledgeChunk("other", "Unrelated", "Information about a different topic."),
            KnowledgeChunk("faq", "Visit changes", "A visit can be rescheduled by request."),
        ]
        index = HybridKnowledgeIndex(
            chunks,
            document_embedder=_Embedder([[0.0, 1.0], [0.0, 1.0]]),
            query_embedder=_Embedder([]),
        )

        result = index.retrieve("Can I reschedule my visit?")

        self.assertIsNotNone(result)
        self.assertEqual(result.chunk.source_id, "faq")

    def test_chunk_terms_are_computed_once_when_index_is_built(self) -> None:
        class _CountingIndex(LocalKnowledgeIndex):
            term_calls = 0

            @classmethod
            def _terms(cls, text):
                cls.term_calls += 1
                return super()._terms(text)

        index = _CountingIndex([
            KnowledgeChunk("faq", "Visits", "Visit scheduling details."),
            KnowledgeChunk("faq", "Slots", "Available time slots."),
        ])
        calls_after_build = _CountingIndex.term_calls

        index.retrieve("available slots")
        index.retrieve("visit details")

        self.assertEqual(calls_after_build, 2)
        self.assertEqual(_CountingIndex.term_calls, calls_after_build + 2)
