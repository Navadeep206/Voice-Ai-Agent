"""Validate repair-detail extraction and route uncertainty safely."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from shramii_voice_agent.domain.enums import DetailField, HandoffReason, Language
from shramii_voice_agent.domain.models import ExtractedVisitDetails


class StructuredDetailExtractor(Protocol):
    """Model or deterministic adapter that returns structured extraction data."""

    def extract(self, transcript_text: str) -> dict[str, object] | ExtractedVisitDetails:
        """Extract only facts supported by the supplied transcript."""


class DetailNextStep(StrEnum):
    ASK_CLARIFICATION = "ask_clarification"
    READY_FOR_DECISION = "ready_for_decision"
    HUMAN_HANDOFF = "human_handoff"


@dataclass(frozen=True, slots=True)
class DetailAgentResult:
    """Validated extraction plus an explicit workflow route."""

    transcript_text: str
    details: ExtractedVisitDetails | None
    next_step: DetailNextStep
    message: str
    clarification_fields: tuple[DetailField, ...] = ()
    handoff_reason: HandoffReason | None = None


class DetailAgent:
    """Turn a transcript into validated fields without filling in unknowns."""

    def __init__(
        self,
        extractor: StructuredDetailExtractor,
        *,
        confidence_threshold: float = 0.65,
    ) -> None:
        if not 0 <= confidence_threshold <= 1:
            raise ValueError("confidence_threshold must be between 0 and 1")
        self._extractor = extractor
        self._confidence_threshold = confidence_threshold

    def process(self, transcript_text: str) -> DetailAgentResult:
        """Extract, validate, then clarify or hand off based on explicit state."""
        if not isinstance(transcript_text, str):
            raise TypeError("transcript_text must be a string")
        if len(transcript_text) > 5000:
            return self._handoff(
                transcript_text[:5000], HandoffReason.UNCLEAR_DETAILS,
                "That response is too long to process safely. A team member will follow up.",
            )

        transcript = transcript_text.strip()
        if not transcript:
            return DetailAgentResult(
                transcript_text=transcript_text,
                details=None,
                next_step=DetailNextStep.ASK_CLARIFICATION,
                message="Please tell me the appliance problem, a nearby address landmark, and your preferred time.",
                clarification_fields=tuple(DetailField),
            )

        if self._is_urgent(transcript):
            return self._handoff(
                transcript, HandoffReason.URGENT_ISSUE,
                "This may be an urgent safety issue. I’m referring it to a team member now.",
            )

        try:
            extracted = self._validated_extract(transcript)
        except Exception:
            return self._handoff(
                transcript_text, HandoffReason.TECHNICAL_FAILURE,
                "I couldn’t safely structure those details. A team member will follow up.",
            )

        if extracted.confidence < self._confidence_threshold:
            if not extracted.uncertain_fields:
                return self._handoff(
                    transcript,
                    HandoffReason.UNCLEAR_DETAILS,
                    "I’m not confident I understood the details. A team member will follow up.",
                )
            return DetailAgentResult(
                transcript_text=transcript_text,
                details=extracted,
                next_step=DetailNextStep.ASK_CLARIFICATION,
                message=self._clarification_message(extracted.uncertain_fields),
                clarification_fields=tuple(extracted.uncertain_fields),
            )

        if extracted.uncertain_fields:
            return DetailAgentResult(
                transcript_text=transcript_text,
                details=extracted,
                next_step=DetailNextStep.ASK_CLARIFICATION,
                message=self._clarification_message(extracted.uncertain_fields),
                clarification_fields=tuple(extracted.uncertain_fields),
            )

        return DetailAgentResult(
            transcript_text=transcript_text,
            details=extracted,
            next_step=DetailNextStep.READY_FOR_DECISION,
            message="I have the repair details and preferred time.",
        )

    def _validated_extract(self, transcript: str) -> ExtractedVisitDetails:
        raw = self._extractor.extract(transcript)
        data = raw.model_dump(mode="python") if isinstance(raw, ExtractedVisitDetails) else dict(raw)
        missing_fields = {
            field
            for field in DetailField
            if not data.get(field.value)
        }
        supplied_uncertain = data.get("uncertain_fields", [])
        if not isinstance(supplied_uncertain, (list, tuple, set)):
            raise ValueError("uncertain_fields must be a collection")
        data["uncertain_fields"] = list(set(supplied_uncertain) | missing_fields)
        if "language" not in data:
            data["language"] = Language.UNKNOWN
        return ExtractedVisitDetails.model_validate(data)

    @staticmethod
    def _is_urgent(transcript: str) -> bool:
        normalized = transcript.casefold()
        urgent_phrases = (
            r"\bburning smell\b",
            r"\bsmell of burning\b",
            r"\bburning odor\b",
            r"\bsmoke coming\b",
            r"\bsparks?\b",
            "जलने की गंध",
            "धुआँ",
            "चिंगारी",
        )
        return any(re.search(phrase, normalized) for phrase in urgent_phrases)

    @staticmethod
    def _clarification_message(fields: list[DetailField]) -> str:
        prompts = {
            DetailField.APPLIANCE_PROBLEM: "what problem the appliance has",
            DetailField.ADDRESS_LANDMARK: "a nearby address landmark",
            DetailField.PREFERRED_SLOT_CODE: "which available time you prefer",
        }
        requested = [prompts[field] for field in DetailField if field in fields]
        if len(requested) == 1:
            return f"Could you clarify {requested[0]}?"
        if len(requested) == 2:
            return f"Could you clarify {requested[0]} and {requested[1]}?"
        return "Could you clarify " + ", ".join(requested[:-1]) + f", and {requested[-1]}?"

    @staticmethod
    def _handoff(
        transcript: str,
        reason: HandoffReason,
        message: str,
    ) -> DetailAgentResult:
        return DetailAgentResult(
            transcript_text=transcript,
            details=None,
            next_step=DetailNextStep.HUMAN_HANDOFF,
            message=message,
            handoff_reason=reason,
        )
