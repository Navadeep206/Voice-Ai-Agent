"""Stable status values shared by the application and persistence adapters."""

from enum import StrEnum


class VisitStatus(StrEnum):
    """Visit states shared with the PostgreSQL status constraint."""

    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    NEEDS_HUMAN = "needs_human"
    COMPLETED = "completed"


class WaitingListStatus(StrEnum):
    """Persisted wait-list lifecycle, including states beyond the mock flow."""

    WAITING = "waiting"
    OFFERED = "offered"
    BOOKED = "booked"
    WITHDRAWN = "withdrawn"


class CallOutcome(StrEnum):
    """Call outcomes shared with persistence and future provider adapters."""

    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    NO_ANSWER = "no_answer"
    INVALID_INPUT = "invalid_input"
    DO_NOT_CALL = "do_not_call"
    CALL_FAILED = "call_failed"  # The text-only simulator has no telephony failure path.


class AssignmentStatus(StrEnum):
    BOOKED = "booked"
    CANCELLED = "cancelled"


class Language(StrEnum):
    ENGLISH = "en"
    HINDI = "hi"
    UNKNOWN = "unknown"


class DetailField(StrEnum):
    APPLIANCE_PROBLEM = "appliance_problem"
    ADDRESS_LANDMARK = "address_landmark"
    PREFERRED_SLOT_CODE = "preferred_slot_code"


class Urgency(StrEnum):
    ROUTINE = "routine"
    URGENT = "urgent"


class DecisionAction(StrEnum):
    SCHEDULED = "scheduled"
    WAITING_LIST_FILLED = "waiting_list_filled"
    NO_ACTION = "no_action"
    HUMAN_HANDOFF = "human_handoff"


class HandoffReason(StrEnum):
    UNCLEAR_DETAILS = "unclear_details"
    URGENT_ISSUE = "urgent_issue"
    UNKNOWN_FAQ_ANSWER = "unknown_faq_answer"
    SLOT_UNAVAILABLE = "slot_unavailable"
    REPEATED_INVALID_INPUT = "repeated_invalid_input"
    TECHNICAL_FAILURE = "technical_failure"


class InteractionEventType(StrEnum):
    CALL_RESPONSE = "call_response"
    DETAIL_EXTRACTED = "detail_extracted"
    AGENT_DECISION = "agent_decision"
    FAQ_LOOKUP = "faq_lookup"
    HUMAN_HANDOFF = "human_handoff"
