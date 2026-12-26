"""Validated domain and persistence-boundary data contracts."""

from datetime import date, datetime, time
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from shramii_voice_agent.domain.enums import (
    AssignmentStatus,
    CallOutcome,
    DetailField,
    DecisionAction,
    HandoffReason,
    InteractionEventType,
    Language,
    VisitStatus,
    WaitingListStatus,
    Urgency,
)


class ContractModel(BaseModel):
    """Shared strict shape policy; Pydantic still parses normal JSON date/UUID values."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CustomerRecord(ContractModel):
    customer_id: UUID
    display_name: str = Field(min_length=1, max_length=120)
    contact_ref: str | None = Field(default=None, max_length=160)
    do_not_call: bool = False


class TechnicianRecord(ContractModel):
    technician_id: UUID
    display_name: str = Field(min_length=1, max_length=120)
    active: bool = True


class VisitRecord(ContractModel):
    visit_id: UUID
    customer_id: UUID
    service_date: date
    status: VisitStatus
    appliance_type: str | None = Field(default=None, max_length=120)


class WaitingListEntryRecord(ContractModel):
    waiting_entry_id: UUID
    customer_id: UUID
    service_date: date
    priority: int = Field(ge=0, le=2_147_483_647)
    status: WaitingListStatus = WaitingListStatus.WAITING


class ServiceSlotRecord(ContractModel):
    service_slot_id: UUID
    technician_id: UUID
    service_date: date
    slot_code: str = Field(min_length=1, max_length=40)
    starts_at: time
    ends_at: time

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_local_time(cls, value: time) -> time:
        if value.tzinfo is not None:
            raise ValueError("slot times must be local times without an embedded timezone")
        return value

    @model_validator(mode="after")
    def validate_slot_window(self) -> Self:
        if self.starts_at >= self.ends_at:
            raise ValueError("starts_at must be earlier than ends_at")
        return self


class CallResponseRecord(ContractModel):
    response_id: UUID
    interaction_id: UUID
    customer_id: UUID
    visit_id: UUID | None = None
    attempt_number: int = Field(ge=1, le=2_147_483_647)
    outcome: CallOutcome
    selected_option: str | None = Field(default=None, pattern="^[123]$")
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_menu_selection(self) -> Self:
        expected = {
            CallOutcome.CONFIRMED: "1",
            CallOutcome.CANCELLED: "2",
            CallOutcome.RESCHEDULE_REQUESTED: "3",
        }.get(self.outcome)
        if expected is not None and self.selected_option not in (None, expected):
            raise ValueError(f"{self.outcome.value} only permits selected_option {expected}")
        if expected is None and self.selected_option is not None:
            raise ValueError("selected_option is only valid for a menu outcome")
        return self


class ExtractedVisitDetails(ContractModel):
    language: Language
    appliance_problem: str | None = Field(default=None, max_length=1000)
    address_landmark: str | None = Field(default=None, max_length=300)
    preferred_slot_code: str | None = Field(default=None, max_length=40)
    confidence: float = Field(ge=0, le=1)
    uncertain_fields: list[DetailField] = Field(default_factory=list)

    @field_validator(
        "appliance_problem", "address_landmark", "preferred_slot_code", mode="before"
    )
    @classmethod
    def normalize_blank_detail(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def identify_missing_fields(self) -> Self:
        field_values = {
            "appliance_problem": self.appliance_problem,
            "address_landmark": self.address_landmark,
            "preferred_slot_code": self.preferred_slot_code,
        }
        unknown_names = {field.value for field in self.uncertain_fields} - set(field_values)
        if unknown_names:
            raise ValueError(f"unknown uncertain_fields: {sorted(unknown_names)}")
        if len(self.uncertain_fields) != len(set(self.uncertain_fields)):
            raise ValueError("uncertain_fields must not contain duplicates")
        unmarked_missing = {
            name for name, value in field_values.items()
            if value is None and name not in {field.value for field in self.uncertain_fields}
        }
        if unmarked_missing:
            raise ValueError(f"missing fields must be marked uncertain: {sorted(unmarked_missing)}")
        return self


class DecisionRecord(ContractModel):
    action: DecisionAction
    reason: str = Field(min_length=1, max_length=240)
    handoff_required: bool = False
    handoff_reason: HandoffReason | None = None
    urgency: Urgency = Urgency.ROUTINE

    @field_validator("reason")
    @classmethod
    def keep_reason_on_one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("reason must be one line")
        return value

    @model_validator(mode="after")
    def validate_handoff_state(self) -> Self:
        is_handoff = self.action == DecisionAction.HUMAN_HANDOFF
        if self.handoff_required != is_handoff:
            raise ValueError("handoff_required must match the human_handoff action")
        if is_handoff and self.handoff_reason is None:
            raise ValueError("human handoff requires a handoff_reason")
        if not is_handoff and self.handoff_reason is not None:
            raise ValueError("handoff_reason is only valid for a human handoff")
        if self.urgency == Urgency.URGENT and not is_handoff:
            raise ValueError("urgent cases must be handed to a human")
        return self


class ScheduleAssignmentRecord(ContractModel):
    assignment_id: UUID
    visit_id: UUID
    service_slot_id: UUID
    service_date: date
    status: AssignmentStatus = AssignmentStatus.BOOKED


class InteractionEventRecord(ContractModel):
    schema_version: int = Field(ge=1, le=2_147_483_647)
    event_id: UUID
    interaction_id: UUID
    customer_id: UUID
    visit_id: UUID | None = None
    event_type: InteractionEventType
    occurred_at: datetime
    transcript_text: str | None = Field(default=None, max_length=5000)
    language: Language = Language.UNKNOWN
    call_outcome: CallOutcome | None = None
    selected_option: str | None = Field(default=None, pattern="^[123]$")
    extracted_details: ExtractedVisitDetails | None = None
    decision: DecisionRecord | None = None

    @field_validator("occurred_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_event_payload(self) -> Self:
        is_call_response = self.event_type == InteractionEventType.CALL_RESPONSE
        if is_call_response != (self.call_outcome is not None):
            raise ValueError("call_response events require call_outcome; other events omit it")
        if is_call_response:
            expected = {
                CallOutcome.CONFIRMED: "1",
                CallOutcome.CANCELLED: "2",
                CallOutcome.RESCHEDULE_REQUESTED: "3",
            }.get(self.call_outcome)
            if expected is None and self.selected_option is not None:
                raise ValueError("selected_option is only valid for a menu outcome")
            if expected is not None and self.selected_option not in (None, expected):
                raise ValueError("selected_option does not match call_outcome")
        elif self.selected_option is not None:
            raise ValueError("selected_option is only valid for call_response events")

        if (self.event_type == InteractionEventType.DETAIL_EXTRACTED) != (
            self.extracted_details is not None
        ):
            raise ValueError("detail_extracted events require extracted_details")

        if self.event_type == InteractionEventType.AGENT_DECISION and self.decision is None:
            raise ValueError("agent_decision events require a decision")
        if self.event_type == InteractionEventType.HUMAN_HANDOFF and (
            self.decision is None or not self.decision.handoff_required
        ):
            raise ValueError("human_handoff events require a handoff decision")
        return self
