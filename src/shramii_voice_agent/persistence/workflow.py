"""Persist workflow outcomes across PostgreSQL and MongoDB boundaries."""

from __future__ import annotations

from datetime import date, datetime, timezone
from threading import Lock
from uuid import UUID, uuid5

from shramii_voice_agent.agents.calling import CallingAgentResult
from shramii_voice_agent.agents.details import DetailAgentResult, DetailNextStep
from shramii_voice_agent.agents.faq import FaqAgentResult, FaqNextStep
from shramii_voice_agent.agents.scheduling import SchedulePlanEntry
from shramii_voice_agent.domain.enums import (
    DecisionAction,
    HandoffReason,
    InteractionEventType,
    Urgency,
)
from shramii_voice_agent.domain.models import DecisionRecord, InteractionEventRecord
from shramii_voice_agent.persistence.mongodb import MongoEventRepository
from shramii_voice_agent.persistence.postgres import PostgresRepository, ScheduleSnapshot
from shramii_voice_agent.safety import redact_pii


class WorkflowPersistence:
    """Write relational outcomes and validated audit events for each graph node."""

    def __init__(
        self,
        postgres: PostgresRepository,
        mongo: MongoEventRepository,
    ) -> None:
        self._postgres = postgres
        self._mongo = mongo
        self._faq_attempts: dict[UUID, int] = {}
        self._faq_attempts_lock = Lock()

    def is_do_not_call(self, customer_id: UUID) -> bool:
        """Return the durable opt-out state before a new automated interaction."""
        return self._postgres.is_do_not_call(customer_id)

    def load_schedule_snapshot(self, service_date: date) -> ScheduleSnapshot:
        """Read the batch context needed by the CLI's end-to-end schedule demo."""
        return self._postgres.load_schedule_snapshot(service_date)

    def list_schedule_by_technician(self, service_date: date) -> list[dict[str, object]]:
        """Return the required relational schedule view for a service date."""
        return self._postgres.list_schedule_by_technician(service_date)

    def find_handoffs(self, *, limit: int = 100) -> list[dict[str, object]]:
        """Return recent MongoDB interaction events requiring human follow-up."""
        return self._mongo.find_handoffs(limit=limit)

    def close(self) -> None:
        """Release PostgreSQL pool and MongoDB client resources."""
        self._postgres.close()
        self._mongo.close()

    def record_call(self, result: CallingAgentResult) -> None:
        response = result.response
        self._postgres.record_call_response(response)
        event = InteractionEventRecord(
            schema_version=1,
            event_id=_event_id(response.interaction_id, f"call:{response.attempt_number}"),
            interaction_id=response.interaction_id,
            customer_id=response.customer_id,
            visit_id=response.visit_id,
            event_type=InteractionEventType.CALL_RESPONSE,
            occurred_at=response.occurred_at,
            transcript_text=redact_pii(result.transcript_text),
            call_outcome=response.outcome,
            selected_option=response.selected_option,
        )
        if result.handoff_reason is not None and response.visit_id is not None:
            self._postgres.mark_visit_needs_human(response.visit_id)
        self._mongo.record_event(event)
        if result.handoff_reason is not None:
            self._record_handoff(
                response.interaction_id,
                response.customer_id,
                response.visit_id,
                f"call:{response.attempt_number}",
                result.handoff_reason,
                result.message,
                urgency=_urgency_for_reason(result.handoff_reason),
            )

    def record_details(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None,
        result: DetailAgentResult,
        *,
        attempt_number: int = 1,
    ) -> None:
        if attempt_number < 1:
            raise ValueError("attempt_number must be at least 1")
        detail_event_id = _event_id(
            interaction_id,
            f"details:{visit_id or 'none'}:{attempt_number}",
        )
        if result.details is not None:
            event = InteractionEventRecord(
                schema_version=1,
                event_id=detail_event_id,
                interaction_id=interaction_id,
                customer_id=customer_id,
                visit_id=visit_id,
                event_type=InteractionEventType.DETAIL_EXTRACTED,
                occurred_at=datetime.now(timezone.utc),
                transcript_text=redact_pii(result.transcript_text),
                language=result.details.language,
                extracted_details=_redact_details(result.details),
            )
            self._mongo.record_event(event)
        elif result.next_step == DetailNextStep.HUMAN_HANDOFF:
            if visit_id is not None:
                self._postgres.mark_visit_needs_human(visit_id)
            self._record_handoff(
                interaction_id,
                customer_id,
                visit_id,
                f"details:{detail_event_id}",
                result.handoff_reason or HandoffReason.UNCLEAR_DETAILS,
                result.message,
                transcript_text=redact_pii(result.transcript_text),
                urgency=(
                    Urgency.URGENT
                    if result.handoff_reason == HandoffReason.URGENT_ISSUE
                    else Urgency.ROUTINE
                ),
            )
        else:
            decision = DecisionRecord(
                action=DecisionAction.NO_ACTION,
                reason=result.message,
            )
            self._mongo.record_event(InteractionEventRecord(
                schema_version=1,
                event_id=detail_event_id,
                interaction_id=interaction_id,
                customer_id=customer_id,
                visit_id=visit_id,
                event_type=InteractionEventType.AGENT_DECISION,
                occurred_at=datetime.now(timezone.utc),
                transcript_text=redact_pii(result.transcript_text),
                decision=decision,
            ))

    def record_faq(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None,
        result: FaqAgentResult,
        *,
        attempt_number: int | None = None,
    ) -> None:
        if attempt_number is not None and attempt_number < 1:
            raise ValueError("attempt_number must be at least 1")
        with self._faq_attempts_lock:
            next_attempt = self._faq_attempts.get(interaction_id, 0) + 1
            attempt_number = attempt_number or next_attempt
            self._faq_attempts[interaction_id] = max(next_attempt, attempt_number)
        event_key = f"faq:{attempt_number}"
        if result.next_step != FaqNextStep.ANSWER and visit_id is not None:
            self._postgres.mark_visit_needs_human(visit_id)
        self._mongo.record_event(InteractionEventRecord(
            schema_version=1,
            event_id=_event_id(interaction_id, event_key),
            interaction_id=interaction_id,
            customer_id=customer_id,
            visit_id=visit_id,
            event_type=InteractionEventType.FAQ_LOOKUP,
            occurred_at=datetime.now(timezone.utc),
            transcript_text=redact_pii(result.question),
        ))
        if result.next_step != FaqNextStep.ANSWER:
            self._record_handoff(
                interaction_id,
                customer_id,
                visit_id,
                f"faq:{attempt_number}",
                result.handoff_reason or HandoffReason.UNKNOWN_FAQ_ANSWER,
                result.answer or "A team member will follow up about this question.",
                transcript_text=redact_pii(result.question),
                urgency=_urgency_for_reason(result.handoff_reason),
            )

    def record_schedule(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        entries: tuple[SchedulePlanEntry, ...],
    ) -> None:
        self._postgres.persist_schedule(entries)
        events: list[InteractionEventRecord] = []
        for entry in entries:
            decision = entry.decision
            if entry.assignment is not None:
                slot_id = entry.assignment.service_slot_id
                key = f"schedule:{entry.visit_id}:{decision.action.value}:{slot_id}"
                decision = DecisionRecord(
                    action=decision.action,
                    reason=f"Visit assignment uses service slot {slot_id}.",
                )
            else:
                handoff_reason = decision.handoff_reason.value if decision.handoff_reason else "none"
                key = (
                    f"schedule:{entry.visit_id}:{decision.action.value}:"
                    f"{handoff_reason}:{decision.reason}"
                )
            if decision.handoff_required:
                events.append(
                    self._handoff_event(
                        interaction_id,
                        customer_id,
                        entry.visit_id,
                        key,
                        decision.handoff_reason or HandoffReason.TECHNICAL_FAILURE,
                        decision.reason,
                        urgency=decision.urgency,
                    )
                )
            else:
                events.append(InteractionEventRecord(
                    schema_version=1,
                    event_id=_event_id(interaction_id, key),
                    interaction_id=interaction_id,
                    customer_id=customer_id,
                    visit_id=entry.visit_id,
                    event_type=InteractionEventType.AGENT_DECISION,
                    occurred_at=datetime.now(timezone.utc),
                    decision=decision,
                ))
        self._mongo.record_events(events)

    def _record_handoff(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None,
        key: str,
        reason: HandoffReason,
        message: str,
        *,
        transcript_text: str | None = None,
        urgency: Urgency = Urgency.ROUTINE,
    ) -> None:
        self._mongo.record_event(
            self._handoff_event(
                interaction_id,
                customer_id,
                visit_id,
                key,
                reason,
                message,
                transcript_text=transcript_text,
                urgency=urgency,
            )
        )

    @staticmethod
    def _handoff_event(
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None,
        key: str,
        reason: HandoffReason,
        message: str,
        *,
        transcript_text: str | None = None,
        urgency: Urgency = Urgency.ROUTINE,
    ) -> InteractionEventRecord:
        decision = DecisionRecord(
            action=DecisionAction.HUMAN_HANDOFF,
            reason=message[:240].replace("\n", " ").replace("\r", " "),
            handoff_required=True,
            handoff_reason=reason,
            urgency=urgency,
        )
        return InteractionEventRecord(
            schema_version=1,
            event_id=_event_id(interaction_id, f"handoff:{key}"),
            interaction_id=interaction_id,
            customer_id=customer_id,
            visit_id=visit_id,
            event_type=InteractionEventType.HUMAN_HANDOFF,
            occurred_at=datetime.now(timezone.utc),
            transcript_text=transcript_text,
            decision=decision,
        )


def _event_id(interaction_id: UUID, key: str) -> UUID:
    return uuid5(interaction_id, key)


def _urgency_for_reason(reason: HandoffReason | None) -> Urgency:
    return Urgency.URGENT if reason == HandoffReason.URGENT_ISSUE else Urgency.ROUTINE


def _redact_details(details):
    values = details.model_dump(mode="python")
    for field_name in ("appliance_problem", "address_landmark", "preferred_slot_code"):
        if isinstance(values.get(field_name), str):
            values[field_name] = redact_pii(values[field_name])
    return type(details).model_validate(values)
