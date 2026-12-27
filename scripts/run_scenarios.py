"""Run the eight assignment scenarios against deterministic project agents."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from uuid import UUID

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.details import DetailAgent, DetailNextStep
from shramii_voice_agent.agents.faq import FaqAgent, FaqNextStep
from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.enums import (
    CallOutcome,
    DetailField,
    HandoffReason,
    Language,
    Urgency,
)
from shramii_voice_agent.domain.models import (
    ExtractedVisitDetails,
    ScheduleAssignmentRecord,
    ServiceSlotRecord,
)
from shramii_voice_agent.graph.workflow import WorkflowServices, build_voice_graph
from shramii_voice_agent.knowledge.retrieval import LocalKnowledgeIndex

ROOT = Path(__file__).resolve().parents[1]
SERVICE_DATE = date(2027, 1, 5)
CUSTOMER_ID = UUID("10000000-0000-4000-8000-000000000001")
VISIT_ID = UUID("30000000-0000-4000-8000-000000000001")


class _AmbiguousAfternoonExtractor:
    def extract(self, transcript_text: str) -> ExtractedVisitDetails:
        return ExtractedVisitDetails(
            language=Language.ENGLISH,
            appliance_problem="refrigerator issue",
            address_landmark="Lotus Park",
            preferred_slot_code=None,
            confidence=0.82,
            uncertain_fields=[DetailField.PREFERRED_SLOT_CODE],
        )


def _calling() -> CallingAgent:
    return CallingAgent(
        interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
        customer_id=CUSTOMER_ID,
        visit_id=VISIT_ID,
        clock=lambda: datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc),
    )


def _faq() -> FaqAgent:
    index = LocalKnowledgeIndex.from_files([
        ROOT / "data/knowledge/faq.md",
        ROOT / "data/knowledge/price-list.md",
    ])
    return FaqAgent(index)


def _graph(caller: CallingAgent | None = None):
    return build_voice_graph(WorkflowServices(
        calling=caller or _calling(),
        details=DetailAgent(_AmbiguousAfternoonExtractor()),
        faq=_faq(),
        scheduler=SchedulePlanner(),
    ))


def run_scenarios() -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []

    caller = _calling()
    graph = _graph(caller)
    first = graph.invoke({"operation": "call_menu", "menu_response": "7"})["call_result"]
    second = graph.invoke({"operation": "call_menu", "menu_response": "7"})["call_result"]
    assert first.next_step.value == "retry_menu"
    assert second.handoff_reason == HandoffReason.REPEATED_INVALID_INPUT
    results.append(("1", "Presses 7 twice", "Both invalid attempts recorded; bounded retry ends in human follow-up."))

    no_answer = _graph().invoke({"operation": "call_menu", "menu_response": None})["call_result"]
    assert no_answer.response.outcome == CallOutcome.NO_ANSWER
    assert no_answer.transcript_text is None
    results.append(("2", "Does not answer", "no_answer recorded; visit remains unconfirmed and transcript stays empty."))

    caller = _calling()
    graph = _graph(caller)
    initial = graph.invoke({"operation": "call_menu", "menu_response": "1"})["call_result"]
    correction = graph.invoke({
        "operation": "call_follow_up",
        "follow_up_text": "Actually, I will not be home",
    })["call_result"]
    assert initial.response.outcome == CallOutcome.CONFIRMED
    assert correction.response.outcome == CallOutcome.RESCHEDULE_REQUESTED
    results.append(("3", "Confirms, then says not home", "Later correction records reschedule_requested and overrides confirmation."))

    details = _graph().invoke({
        "operation": "details",
        "detail_transcript": "Come sometime after lunch, maybe.",
    })["detail_result"]
    assert details.next_step == DetailNextStep.ASK_CLARIFICATION
    assert details.clarification_fields == (DetailField.PREFERRED_SLOT_CODE,)
    results.append(("4", "Vague after-lunch preference", "Afternoon remains uncertain; agent asks which exact slot is preferred."))

    slots = [
        ServiceSlotRecord(
            service_slot_id=UUID("40000000-0000-4000-8000-000000000001"),
            technician_id=UUID("20000000-0000-4000-8000-000000000001"),
            service_date=SERVICE_DATE,
            slot_code="morning-1",
            starts_at="09:00",
            ends_at="10:00",
        ),
        ServiceSlotRecord(
            service_slot_id=UUID("40000000-0000-4000-8000-000000000002"),
            technician_id=UUID("20000000-0000-4000-8000-000000000001"),
            service_date=SERVICE_DATE,
            slot_code="afternoon-1",
            starts_at="13:00",
            ends_at="14:00",
        ),
    ]
    existing = ScheduleAssignmentRecord(
        assignment_id=UUID("50000000-0000-4000-8000-000000000001"),
        visit_id=UUID("30000000-0000-4000-8000-000000000002"),
        service_slot_id=slots[0].service_slot_id,
        service_date=SERVICE_DATE,
    )
    schedule = _graph().invoke({
        "operation": "schedule",
        "service_date": SERVICE_DATE,
        "schedule_requests": [ScheduleRequest(
            visit_id=VISIT_ID,
            service_date=SERVICE_DATE,
            preferred_slot_code="morning-1",
        )],
        "service_slots": slots,
        "existing_assignments": [existing],
    })["schedule_result"]
    plan = schedule[0]
    assert plan.assignment is None
    assert plan.decision.handoff_reason == HandoffReason.SLOT_UNAVAILABLE
    assert plan.available_slot_codes == ("afternoon-1",)
    results.append(("5", "Requests a full slot", "Conflicting slot stays booked; only known open afternoon-1 is offered for approval."))

    urgent = _graph().invoke({
        "operation": "details",
        "detail_transcript": "There is a burning smell from the refrigerator.",
    })["detail_result"]
    assert urgent.next_step == DetailNextStep.HUMAN_HANDOFF
    assert urgent.handoff_reason == HandoffReason.URGENT_ISSUE
    results.append(("6", "Reports burning smell", "Urgent human handoff created before ordinary detail extraction or scheduling."))

    price = _faq().answer("How much will the repair cost?")
    assert price.next_step == FaqNextStep.ANSWER_AND_HANDOFF
    assert price.handoff_reason == HandoffReason.UNKNOWN_FAQ_ANSWER
    results.append(("7", "Asks for a repair price", "Illustrative sample range is retrieved and a human handoff is included for a verified quote."))

    stop = _graph().invoke({
        "operation": "call_menu",
        "menu_response": "Do not call me again",
    })["call_result"]
    assert stop.response.outcome == CallOutcome.DO_NOT_CALL
    assert stop.suppress_future_calls
    results.append(("8", "Requests no more calls", "do_not_call outcome and suppression intent are returned for persistence."))

    return results


def main() -> int:
    results = run_scenarios()
    print("| # | Scenario | Result |")
    print("|---:|---|---|")
    for number, scenario, result in results:
        print(f"| {number} | {scenario} | {result} |")
    print("\nAll eight graph-driven deterministic assignment scenarios completed.")
    print("This script uses a fake detail extractor, mock IDs, and local knowledge; it does not call customers or databases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
