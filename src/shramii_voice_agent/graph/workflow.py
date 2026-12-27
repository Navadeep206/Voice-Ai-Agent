"""LangGraph orchestration for calling, detail, FAQ, and schedule agents."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal, Protocol, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph

from shramii_voice_agent.agents.calling import CallingAgent, CallingAgentResult, CallingNextStep
from shramii_voice_agent.agents.details import DetailAgent, DetailAgentResult, DetailNextStep
from shramii_voice_agent.agents.faq import FaqAgent, FaqAgentResult, FaqNextStep
from shramii_voice_agent.agents.scheduling import SchedulePlanEntry, SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.enums import HandoffReason
from shramii_voice_agent.domain.models import ScheduleAssignmentRecord, ServiceSlotRecord
from shramii_voice_agent.safety import redact_pii


class WorkflowOperation(StrEnum):
    CALL_MENU = "call_menu"
    CALL_FOLLOW_UP = "call_follow_up"
    DETAILS = "details"
    FAQ = "faq"
    SCHEDULE = "schedule"


class VoiceWorkflowState(TypedDict, total=False):
    """Typed state keys carried between workflow nodes."""

    operation: Literal["call_menu", "call_follow_up", "details", "faq", "schedule"]
    active_visit_id: UUID | None
    menu_response: str | None
    follow_up_text: str
    detail_transcript: str
    detail_attempt_number: int
    faq_question: str
    faq_attempt_number: int  # Reuse on retry; increment for each new FAQ turn.
    service_date: date
    schedule_requests: list[ScheduleRequest]
    service_slots: list[ServiceSlotRecord]
    existing_assignments: list[ScheduleAssignmentRecord]
    call_result: CallingAgentResult
    detail_result: DetailAgentResult
    faq_result: FaqAgentResult
    schedule_result: tuple[SchedulePlanEntry, ...]
    schedule_handoffs: list[SchedulePlanEntry]
    handoff_reason: HandoffReason
    handoff_message: str


@dataclass(frozen=True, slots=True)
class WorkflowServices:
    """Per-interaction dependencies; the calling agent retains menu state."""

    calling: CallingAgent
    details: DetailAgent
    faq: FaqAgent
    scheduler: SchedulePlanner
    persistence: WorkflowAuditSink | None = None


class WorkflowAuditSink(Protocol):
    """Persistence boundary used by graph nodes without database coupling."""

    def record_call(self, result: CallingAgentResult) -> None: ...

    def record_details(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None,
        result: DetailAgentResult,
        *,
        attempt_number: int = 1,
    ) -> None: ...

    def record_faq(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        visit_id: UUID | None,
        result: FaqAgentResult,
        *,
        attempt_number: int = 1,
    ) -> None: ...

    def record_schedule(
        self,
        interaction_id: UUID,
        customer_id: UUID,
        entries: tuple[SchedulePlanEntry, ...],
    ) -> None: ...


class _PrivacySafeGraph:
    """Sanitize user text before LangGraph creates a trace for the invocation."""

    def __init__(self, graph) -> None:
        self._graph = graph

    def invoke(self, input, config=None, **kwargs):
        return self._graph.invoke(_redact_state(input), config=config, **kwargs)

    async def ainvoke(self, input, config=None, **kwargs):
        return await self._graph.ainvoke(_redact_state(input), config=config, **kwargs)

    def stream(self, input, config=None, **kwargs):
        return self._graph.stream(_redact_state(input), config=config, **kwargs)

    async def astream(self, input, config=None, **kwargs):
        async for item in self._graph.astream(_redact_state(input), config=config, **kwargs):
            yield item

    def batch(self, inputs, config=None, **kwargs):
        return self._graph.batch([_redact_state(item) for item in inputs], config=config, **kwargs)

    async def abatch(self, inputs, config=None, **kwargs):
        return await self._graph.abatch([_redact_state(item) for item in inputs], config=config, **kwargs)

    def __getattr__(self, name):
        return getattr(self._graph, name)


def _redact_state(input):
    if not isinstance(input, dict):
        return input
    text_keys = {"menu_response", "follow_up_text", "detail_transcript", "faq_question"}
    return {
        key: redact_pii(value) if key in text_keys and isinstance(value, str) else value
        for key, value in input.items()
    }


def build_voice_graph(services: WorkflowServices):
    """Build a fresh graph for one interaction using the installed LangGraph API."""

    def dispatch(_: VoiceWorkflowState) -> dict[str, object]:
        return {}

    def route_operation(state: VoiceWorkflowState) -> str:
        operation = state.get("operation")
        routes = {
            WorkflowOperation.CALL_MENU: "call_menu",
            WorkflowOperation.CALL_FOLLOW_UP: "call_follow_up",
            WorkflowOperation.DETAILS: "details",
            WorkflowOperation.FAQ: "faq",
            WorkflowOperation.SCHEDULE: "schedule",
        }
        try:
            return routes[WorkflowOperation(operation)]
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"unsupported workflow operation: {operation!r}") from exc

    def call_menu(state: VoiceWorkflowState) -> dict[str, object]:
        result = services.calling.handle_menu_response(state.get("menu_response"))
        if services.persistence is not None:
            services.persistence.record_call(result)
        update: dict[str, object] = {"call_result": result}
        if result.next_step == CallingNextStep.HUMAN_HANDOFF:
            update.update(_handoff_update(
                result.handoff_reason or HandoffReason.UNCLEAR_DETAILS,
                result.message,
            ))
        return update

    def call_follow_up(state: VoiceWorkflowState) -> dict[str, object]:
        text = state.get("follow_up_text", "")
        result = services.calling.handle_follow_up_text(text)
        if services.persistence is not None:
            services.persistence.record_call(result)
        update: dict[str, object] = {"call_result": result, "detail_transcript": text}
        if result.next_step == CallingNextStep.HUMAN_HANDOFF:
            update.update(_handoff_update(
                result.handoff_reason or HandoffReason.UNCLEAR_DETAILS,
                result.message,
            ))
        return update

    def calling_route(state: VoiceWorkflowState) -> str:
        result = state["call_result"]
        if result.next_step == CallingNextStep.HUMAN_HANDOFF:
            return "handoff"
        # Only a menu response may enter detail extraction. A follow-up
        # correction can also have a confirmed/reschedule outcome, but the
        # calling agent has already ended that turn and must not be re-read as
        # appliance repair details.
        if result.next_step == CallingNextStep.COLLECT_DETAILS and state.get("detail_transcript"):
            return "details"
        return "end"

    def details(state: VoiceWorkflowState) -> dict[str, object]:
        result = services.details.process(state.get("detail_transcript", ""))
        if result.next_step == DetailNextStep.DO_NOT_CALL:
            call_result = services.calling.handle_external_opt_out(result.transcript_text)
            if services.persistence is not None:
                services.persistence.record_call(call_result)
            return {"detail_result": result, "call_result": call_result}
        if services.persistence is not None:
            services.persistence.record_details(
                services.calling.interaction_id,
                services.calling.customer_id,
                state.get("active_visit_id", services.calling.visit_id),
                result,
                attempt_number=state.get("detail_attempt_number", 1),
            )
        update: dict[str, object] = {"detail_result": result}
        if result.next_step == DetailNextStep.HUMAN_HANDOFF:
            update.update(_handoff_update(
                result.handoff_reason or HandoffReason.UNCLEAR_DETAILS,
                result.message,
            ))
        planning_keys = ("active_visit_id", "schedule_requests")
        if result.next_step == DetailNextStep.READY_FOR_DECISION and all(
            key in state for key in planning_keys
        ):
            assert result.details is not None
            visit_id = state["active_visit_id"]
            matching = [
                request for request in state["schedule_requests"]
                if request.visit_id == visit_id
            ]
            if len(matching) != 1:
                raise ValueError("active_visit_id must match exactly one schedule request")
            updated_requests = [
                ScheduleRequest(
                    visit_id=request.visit_id,
                    service_date=request.service_date,
                    preferred_slot_code=result.details.preferred_slot_code,
                    waiting_entry_id=request.waiting_entry_id,
                    priority=request.priority,
                    urgent=request.urgent,
                    uncertain_fields=tuple(result.details.uncertain_fields),
                )
                if request.visit_id == visit_id
                else request
                for request in state["schedule_requests"]
            ]
            update["schedule_requests"] = updated_requests
        return update

    def details_route(state: VoiceWorkflowState) -> str:
        result = state["detail_result"]
        if result.next_step == DetailNextStep.HUMAN_HANDOFF:
            return "handoff"
        has_schedule_input = all(
            key in state
            for key in (
                "active_visit_id", "service_date", "schedule_requests", "service_slots"
            )
        )
        if result.next_step == DetailNextStep.READY_FOR_DECISION and has_schedule_input:
            return "schedule"
        return "end"

    def faq(state: VoiceWorkflowState) -> dict[str, object]:
        result = services.faq.answer(state.get("faq_question", ""))
        if result.next_step == FaqNextStep.DO_NOT_CALL:
            call_result = services.calling.handle_external_opt_out(result.question)
            if services.persistence is not None:
                services.persistence.record_call(call_result)
            return {"faq_result": result, "call_result": call_result}
        if services.persistence is not None:
            services.persistence.record_faq(
                services.calling.interaction_id,
                services.calling.customer_id,
                services.calling.visit_id,
                result,
                attempt_number=state.get("faq_attempt_number", 1),
            )
        update: dict[str, object] = {"faq_result": result}
        if result.next_step != FaqNextStep.ANSWER:
            update.update(_handoff_update(
                result.handoff_reason or HandoffReason.UNKNOWN_FAQ_ANSWER,
                result.answer or "A team member will follow up about this question.",
            ))
        return update

    def faq_route(state: VoiceWorkflowState) -> str:
        result = state["faq_result"]
        if result.next_step == FaqNextStep.DO_NOT_CALL:
            return "end"
        return "handoff" if result.next_step != FaqNextStep.ANSWER else "end"

    def schedule(state: VoiceWorkflowState) -> dict[str, object]:
        result = services.scheduler.plan(
            service_date=state["service_date"],
            requests=state["schedule_requests"],
            slots=state["service_slots"],
            existing_assignments=state.get("existing_assignments", []),
        )
        if services.persistence is not None:
            services.persistence.record_schedule(
                services.calling.interaction_id,
                services.calling.customer_id,
                result,
            )
        update: dict[str, object] = {"schedule_result": result}
        handoff_entries = [entry for entry in result if entry.decision.handoff_required]
        if handoff_entries:
            update["schedule_handoffs"] = handoff_entries
            handoff_entry = handoff_entries[0]
            handoff_message = "\n".join(
                f"Visit {entry.visit_id}: "
                f"{(entry.decision.handoff_reason or HandoffReason.SLOT_UNAVAILABLE).value} — "
                f"{entry.decision.reason}"
                for entry in handoff_entries
            )
            update.update(_handoff_update(
                handoff_entry.decision.handoff_reason or HandoffReason.SLOT_UNAVAILABLE,
                handoff_message,
            ))
        return update

    def schedule_route(state: VoiceWorkflowState) -> str:
        return "handoff" if state.get("schedule_handoffs") else "end"

    def handoff(state: VoiceWorkflowState) -> dict[str, object]:
        return {
            "handoff_reason": state["handoff_reason"],
            "handoff_message": state["handoff_message"],
        }

    graph = StateGraph(VoiceWorkflowState)
    graph.add_node("dispatch", dispatch)
    graph.add_node("call_menu", call_menu)
    graph.add_node("call_follow_up", call_follow_up)
    graph.add_node("details", details)
    graph.add_node("faq", faq)
    graph.add_node("schedule", schedule)
    graph.add_node("handoff", handoff)
    graph.add_edge(START, "dispatch")
    graph.add_conditional_edges("dispatch", route_operation, {
        "call_menu": "call_menu",
        "call_follow_up": "call_follow_up",
        "details": "details",
        "faq": "faq",
        "schedule": "schedule",
    })
    graph.add_conditional_edges("call_menu", calling_route, {
        "details": "details", "handoff": "handoff", "end": END,
    })
    graph.add_conditional_edges("call_follow_up", calling_route, {
        "details": "details", "handoff": "handoff", "end": END,
    })
    graph.add_conditional_edges("details", details_route, {
        "schedule": "schedule", "handoff": "handoff", "end": END,
    })
    graph.add_conditional_edges("faq", faq_route, {"handoff": "handoff", "end": END})
    graph.add_conditional_edges("schedule", schedule_route, {"handoff": "handoff", "end": END})
    graph.add_edge("handoff", END)
    return _PrivacySafeGraph(graph.compile())


def _handoff_update(reason: HandoffReason, message: str) -> dict[str, object]:
    return {"handoff_reason": reason, "handoff_message": message}
