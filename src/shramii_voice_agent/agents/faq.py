"""Answer customer questions only with retrieved project-owned source text."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from shramii_voice_agent.domain.enums import HandoffReason
from shramii_voice_agent.knowledge.retrieval import KnowledgeRetriever
from shramii_voice_agent.safety import (
    URGENT_SAFETY_MESSAGE, is_do_not_call, is_urgent, redact_pii, unsafe_input,
)


class FaqNextStep(StrEnum):
    ANSWER = "answer"
    ANSWER_AND_HANDOFF = "answer_and_handoff"
    HUMAN_HANDOFF = "human_handoff"
    DO_NOT_CALL = "do_not_call"
    URGENT_ISSUE = "urgent_issue"


@dataclass(frozen=True, slots=True)
class FaqAgentResult:
    question: str
    answer: str | None
    source_id: str | None
    source_title: str | None
    next_step: FaqNextStep
    handoff_reason: HandoffReason | None = None


class FaqAnswerSynthesizer(Protocol):
    """Create a short answer using one retrieved, project-owned passage."""

    def synthesize(self, question: str, passage: str, *, requires_handoff: bool) -> str: ...


class FaqAgent:
    """Answer from retrieved sources; unsupported or failed retrievals go to a human."""

    def __init__(
        self,
        retriever: KnowledgeRetriever,
        *,
        minimum_score: float = 0.34,
        synthesizer: FaqAnswerSynthesizer | None = None,
    ) -> None:
        if not 0 <= minimum_score <= 1:
            raise ValueError("minimum_score must be between 0 and 1")
        self._retriever = retriever
        self._minimum_score = minimum_score
        self._synthesizer = synthesizer

    def answer(self, question: str) -> FaqAgentResult:
        if not isinstance(question, str):
            raise TypeError("question must be a string")
        if not question.strip():
            return self._handoff(question, HandoffReason.UNKNOWN_FAQ_ANSWER)
        if len(question) > 5000:
            return self._handoff(question[:5000], HandoffReason.UNKNOWN_FAQ_ANSWER)
        if is_urgent(question):
            return FaqAgentResult(
                question=question, answer=URGENT_SAFETY_MESSAGE, source_id=None, source_title=None,
                next_step=FaqNextStep.URGENT_ISSUE,
                handoff_reason=HandoffReason.URGENT_ISSUE,
            )
        if is_do_not_call(question):
            return FaqAgentResult(
                question=question, answer=None, source_id=None, source_title=None,
                next_step=FaqNextStep.DO_NOT_CALL,
            )
        if unsafe_input(question, context="faq") is not None:
            return self._handoff(question, HandoffReason.UNKNOWN_FAQ_ANSWER)
        question = redact_pii(question) or ""
        try:
            match = self._retriever.retrieve(question)
        except Exception:
            return self._handoff(question, HandoffReason.TECHNICAL_FAILURE)
        if match is None or match.score < self._minimum_score:
            return self._handoff(question, HandoffReason.UNKNOWN_FAQ_ANSWER)
        answer = match.chunk.text
        if self._synthesizer is not None and not match.chunk.requires_human_handoff:
            try:
                generated = self._synthesizer.synthesize(
                    question,
                    match.chunk.text,
                    requires_handoff=match.chunk.requires_human_handoff,
                ).strip()
                if generated and len(generated) <= 1200:
                    answer = generated
            except Exception:
                # Keep the retrieved source passage available if generation fails.
                pass
        return FaqAgentResult(
            question=question,
            answer=answer,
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
