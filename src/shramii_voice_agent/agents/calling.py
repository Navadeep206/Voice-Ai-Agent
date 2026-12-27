"""Deterministic calling-menu behavior for the text simulation and workflow graph."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Callable
from uuid import UUID, uuid4

from shramii_voice_agent.domain.enums import CallOutcome, HandoffReason
from shramii_voice_agent.domain.models import CallResponseRecord
from shramii_voice_agent.safety import is_do_not_call, is_urgent, unsafe_input


CALL_MENU = "Press 1 to confirm your scheduled visit, 2 to cancel, 3 to reschedule."
_NEGATED_CANCEL = re.compile(
    r"\b(?:don't|do not|never|no longer|cannot|can't|won't|will not|wouldn't|would not|"
    r"not going to|not planning to|not intending to|no need to)\s+"
    r"(?:(?:want|need|wish|plan|intend)\s+to\s+)?cancel\w*\b|"
    r"(?:रद्द|कैंसिल|निरस्त).{0,12}(?:नहीं|मत)|"
    r"(?:नहीं|मत).{0,12}(?:रद्द|कैंसिल|निरस्त)",
    re.I,
)
_CANCEL_INTENT = re.compile(r"\b(?:cancel\w*|call it off)\b|रद्द|कैंसिल|निरस्त", re.I)
_NEGATED_RESCHEDULE = re.compile(
    r"\b(?:don't|do not|never|no longer|cannot|can't|won't|will not|wouldn't|would not|"
    r"not going to|not planning to|not intending to|no need to)\s+"
    r"(?:(?:want|need|wish)\s+to\s+)?reschedul\w*\b",
    re.I,
)
_RESCHEDULE_INTENT = re.compile(
    r"\b(reschedul\w*|not be home|won't be home|will not be home|can't make it|cannot make it)\b|"
    r"घर\s+पर\s+नहीं\s+रह(?:ूँगा|ूंगा|ूँगी|ूंगी|ेंगे|ेगा|ेगी)|समय\s+बदल|रीशेड्यूल",
    re.I,
)


class CallingNextStep(StrEnum):
    RETRY_MENU = "retry_menu"
    COLLECT_DETAILS = "collect_details"
    END = "end"
    HUMAN_HANDOFF = "human_handoff"


class _SessionState(StrEnum):
    MENU = "menu"
    DETAILS = "details"
    ENDED = "ended"


@dataclass(frozen=True, slots=True)
class CallingAgentResult:
    """One observable response plus its persistence-ready relational record."""

    response: CallResponseRecord
    transcript_text: str | None
    message: str
    next_step: CallingNextStep
    suppress_future_calls: bool = False
    handoff_reason: HandoffReason | None = None


class CallingAgent:
    """Handle one visit-confirmation interaction without I/O or model calls.

    Create one instance per interaction. The graph owns sequencing and adapters
    own persistence; each returned response is ready for those boundaries.
    """

    def __init__(
        self,
        *,
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None = None,
        max_invalid_attempts: int = 2,
        clock: Callable[[], datetime] | None = None,
        id_factory: Callable[[], UUID] = uuid4,
    ) -> None:
        if max_invalid_attempts < 1:
            raise ValueError("max_invalid_attempts must be at least 1")
        self.interaction_id = interaction_id
        self.customer_id = customer_id
        self.visit_id = visit_id
        self.max_invalid_attempts = max_invalid_attempts
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._id_factory = id_factory
        self._attempt_number = 0
        self._invalid_attempts = 0
        self._state = _SessionState.MENU

    def handle_menu_response(self, text: str | None) -> CallingAgentResult:
        """Record one menu turn, including no-answer and malformed input."""
        self._require_state(_SessionState.MENU)

        if text is None:
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.NO_ANSWER,
                None,
                "No answer was recorded. The visit is not confirmed.",
                CallingNextStep.END,
            )

        normalized = self._normalize(text)
        if is_urgent(normalized):
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.INVALID_INPUT, None,
                "This may be an urgent safety issue. I’m referring it to a team member now.",
                CallingNextStep.HUMAN_HANDOFF, transcript_text=text,
                handoff_reason=HandoffReason.URGENT_ISSUE,
            )
        if is_do_not_call(normalized):
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.DO_NOT_CALL, None,
                "Understood. We will not place further automated calls.",
                CallingNextStep.END, transcript_text=text, suppress_future_calls=True,
            )

        option = normalized if normalized in {"1", "2", "3"} else None
        if option == "1":
            self._state = _SessionState.DETAILS
            return self._finish(
                CallOutcome.CONFIRMED,
                option,
                "Your visit is confirmed. Please share any visit details we should know.",
                CallingNextStep.COLLECT_DETAILS,
                transcript_text=text,
            )
        if option == "2":
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.CANCELLED,
                option,
                "Your visit cancellation is recorded.",
                CallingNextStep.END,
                transcript_text=text,
            )
        if option == "3":
            self._state = _SessionState.DETAILS
            return self._finish(
                CallOutcome.RESCHEDULE_REQUESTED,
                option,
                "We’ll follow up about rescheduling. Please share a preferred time if you have one.",
                CallingNextStep.COLLECT_DETAILS,
                transcript_text=text,
            )

        if unsafe_input(normalized, context="calling") is not None:
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.INVALID_INPUT, None,
                "I’m referring this response to a team member.",
                CallingNextStep.HUMAN_HANDOFF, transcript_text=text,
                handoff_reason=HandoffReason.UNCLEAR_DETAILS,
            )

        self._invalid_attempts += 1
        if self._invalid_attempts >= self.max_invalid_attempts:
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.INVALID_INPUT, None,
                "I couldn’t confirm your choice. A team member will follow up.",
                CallingNextStep.HUMAN_HANDOFF,
                transcript_text=text,
                handoff_reason=HandoffReason.REPEATED_INVALID_INPUT,
            )
        return self._finish(
            CallOutcome.INVALID_INPUT, None,
            f"Sorry, that wasn’t one of the options. {CALL_MENU}",
            CallingNextStep.RETRY_MENU,
            transcript_text=text,
        )

    def handle_follow_up_text(self, text: str) -> CallingAgentResult:
        """Apply later spoken corrections, which take precedence over the key."""
        self._require_state(_SessionState.DETAILS)
        normalized = self._normalize(text)

        if is_urgent(normalized):
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.INVALID_INPUT, None,
                "This may be an urgent safety issue. I’m referring it to a team member now.",
                CallingNextStep.HUMAN_HANDOFF, transcript_text=text,
                handoff_reason=HandoffReason.URGENT_ISSUE,
            )
        if is_do_not_call(normalized):
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.DO_NOT_CALL, None,
                "Understood. We will not place further automated calls.",
                CallingNextStep.END, transcript_text=text, suppress_future_calls=True,
            )

        if not normalized:
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.INVALID_INPUT, None,
                "I didn’t catch that. A team member will follow up about your visit.",
                CallingNextStep.HUMAN_HANDOFF, transcript_text=text,
                handoff_reason=HandoffReason.UNCLEAR_DETAILS,
            )

        if self._expresses_cancel(normalized):
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.CANCELLED, None, "Your cancellation request is recorded.",
                CallingNextStep.END, transcript_text=text,
            )

        if self._expresses_reschedule(normalized):
            self._state = _SessionState.ENDED
            return self._finish(
                CallOutcome.RESCHEDULE_REQUESTED, None,
                "Your visit needs to be rescheduled. We’ll follow up for a suitable time.",
                CallingNextStep.END, transcript_text=text,
            )

        self._state = _SessionState.ENDED
        return self._finish(
            CallOutcome.CONFIRMED, None,
            "Thanks. Your visit remains confirmed, and we’ve recorded your note.",
            CallingNextStep.END, transcript_text=text,
        )

    def _finish(
        self,
        outcome: CallOutcome,
        selected_option: str | None,
        message: str,
        next_step: CallingNextStep,
        *,
        transcript_text: str | None = None,
        suppress_future_calls: bool = False,
        handoff_reason: HandoffReason | None = None,
    ) -> CallingAgentResult:
        self._attempt_number += 1
        response = CallResponseRecord(
            response_id=self._id_factory(),
            interaction_id=self.interaction_id,
            customer_id=self.customer_id,
            visit_id=self.visit_id,
            attempt_number=self._attempt_number,
            outcome=outcome,
            selected_option=selected_option,
            occurred_at=self._clock(),
        )
        return CallingAgentResult(
            response=response,
            transcript_text=transcript_text,
            message=message,
            next_step=next_step,
            suppress_future_calls=suppress_future_calls,
            handoff_reason=handoff_reason,
        )

    def handle_external_opt_out(self, text: str) -> CallingAgentResult:
        """Persist an opt-out detected by a later workflow agent."""
        self._state = _SessionState.ENDED
        return self._finish(
            CallOutcome.DO_NOT_CALL, None,
            "Understood. We will not place further automated calls.",
            CallingNextStep.END, transcript_text=text, suppress_future_calls=True,
        )

    @staticmethod
    def _normalize(text: str) -> str:
        return re.sub(r"\s+", " ", text.strip().lower().replace("’", "'").replace("‘", "'"))

    @staticmethod
    def _expresses_cancel(text: str) -> bool:
        return (
            _CANCEL_INTENT.search(text) is not None
            and _NEGATED_CANCEL.search(text) is None
        )

    @staticmethod
    def _expresses_reschedule(text: str) -> bool:
        return (
            _RESCHEDULE_INTENT.search(text) is not None
            and _NEGATED_RESCHEDULE.search(text) is None
        )

    def _require_state(self, expected: _SessionState) -> None:
        if self._state != expected:
            raise RuntimeError(f"calling interaction is {self._state.value}, expected {expected.value}")
