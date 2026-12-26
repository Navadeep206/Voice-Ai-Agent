"""Answer customer questions only with retrieved project-owned source text."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from shramii_voice_agent.domain.enums import HandoffReason
from shramii_voice_agent.knowledge.retrieval import KnowledgeRetriever


class FaqNextStep(StrEnum):
    ANSWER = "answer"
    ANSWER_AND_HANDOFF = "answer_and_handoff"
    HUMAN_HANDOFF = "human_handoff"


@dataclass(frozen=True, slots=True)
class FaqAgentResult:
    question: str
    answer: str | None
    source_id: str | None
    source_title: str | None
    next_step: FaqNextStep
    handoff_reason: HandoffReason | None = None


class FaqAgent:
    """Return extractive answers; unsupported or failed retrievals go to a human."""

    def __init__(self, retriever: KnowledgeRetriever, *, minimum_score: float = 0.34) -> None:
        if not 0 <= minimum_score <= 1:
            raise ValueError("minimum_score must be between 0 and 1")
        self._retriever = retriever
        self._minimum_score = minimum_score

    def answer(self, question: str) -> FaqAgentResult:
        if not isinstance(question, str):
            raise TypeError("question must be a string")
        if not question.strip():
            return self._handoff(question, HandoffReason.UNKNOWN_FAQ_ANSWER)
        if len(question) > 5000:
            return self._handoff(question[:5000], HandoffReason.UNKNOWN_FAQ_ANSWER)
        try:
            match = self._retriever.retrieve(question)
        except Exception:
            return self._handoff(question, HandoffReason.TECHNICAL_FAILURE)
        if match is None or match.score < self._minimum_score:
            return self._handoff(question, HandoffReason.UNKNOWN_FAQ_ANSWER)
        return FaqAgentResult(
            question=question,
            answer=match.chunk.text,
            source_id=match.chunk.source_id,
            source_title=match.chunk.title,
            next_step=(
                FaqNextStep.ANSWER_AND_HANDOFF
                if match.chunk.requires_human_handoff
                else FaqNextStep.ANSWER
            ),
            handoff_reason=(
                HandoffReason.UNKNOWN_FAQ_ANSWER
                if match.chunk.requires_human_handoff
                else None
            ),
        )

    @staticmethod
    def _handoff(question: str, reason: HandoffReason) -> FaqAgentResult:
        return FaqAgentResult(
            question=question,
            answer=None,
            source_id=None,
            source_title=None,
            next_step=FaqNextStep.HUMAN_HANDOFF,
            handoff_reason=reason,
        )
