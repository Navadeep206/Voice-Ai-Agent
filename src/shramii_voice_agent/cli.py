"""Terminal composition root for one interaction or a seeded batch demo."""

from __future__ import annotations

import argparse
import json
import os
import warnings
from dataclasses import replace
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

from dotenv import load_dotenv

from shramii_voice_agent.agents.calling import CALL_MENU, CallingAgent
from shramii_voice_agent.agents.details import DetailAgent, DetailNextStep
from shramii_voice_agent.agents.faq import FaqAgent, FaqAnswerSynthesizer
from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.enums import HandoffReason, Language, VisitStatus
from shramii_voice_agent.domain.models import ExtractedVisitDetails
from shramii_voice_agent.graph.workflow import WorkflowServices, build_voice_graph
from shramii_voice_agent.knowledge.retrieval import KnowledgeRetriever, LocalKnowledgeIndex
from shramii_voice_agent.llm.config import GeminiModelConfig
from shramii_voice_agent.llm.gemini import create_gemini_detail_extractor
from shramii_voice_agent.llm.gemini import create_gemini_faq_synthesizer
from shramii_voice_agent.persistence.factory import create_workflow_persistence
from shramii_voice_agent.persistence.postgres import ScheduleSnapshot


def _configured_service_date() -> date:
    """Use an explicit demo date when configured, otherwise tomorrow."""
    configured = os.environ.get("SHRAMII_SERVICE_DATE", "").strip()
    if not configured:
        return date.today() + timedelta(days=1)
    try:
        parsed = date.fromisoformat(configured)
        if parsed.isoformat() != configured:
            raise ValueError
        return parsed
    except ValueError as exc:
        raise ValueError("SHRAMII_SERVICE_DATE must use YYYY-MM-DD format") from exc


class _UnconfiguredExtractor:
    """Produce a typed failure when Gemini is unavailable; never invent details."""

    def extract(self, transcript_text: str) -> ExtractedVisitDetails:
        raise RuntimeError("Gemini detail extraction is not configured")


class _BatchDemoExtractor:
    """Deterministic, clearly synthetic detail result for the seeded batch run."""

    def __init__(self, preferred_slot_code: str) -> None:
        self._preferred_slot_code = preferred_slot_code

    def extract(self, transcript_text: str) -> ExtractedVisitDetails:
        return ExtractedVisitDetails(
            language=Language.ENGLISH,
            appliance_problem="refrigerator is not cooling",
            address_landmark="Lotus Park",
            preferred_slot_code=self._preferred_slot_code,
            confidence=0.99,
            uncertain_fields=[],
        )


def _detail_agent(
    *, batch_slot_code: str | None = None, live_gemini: bool = False
) -> DetailAgent:
    if live_gemini:
        if not os.environ.get("GEMINI_API_KEY", "").strip():
            raise RuntimeError("--live-gemini requires GEMINI_API_KEY")
        return DetailAgent(create_gemini_detail_extractor(GeminiModelConfig.from_environment()))
    if batch_slot_code is not None:
        return DetailAgent(_BatchDemoExtractor(batch_slot_code))
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return DetailAgent(create_gemini_detail_extractor(GeminiModelConfig.from_environment()))
    return DetailAgent(_UnconfiguredExtractor())


@lru_cache(maxsize=1)
def _faq_synthesizer() -> FaqAnswerSynthesizer | None:
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        return None
    try:
        return create_gemini_faq_synthesizer(GeminiModelConfig.from_environment())
    except Exception as exc:
        warnings.warn(
            f"Gemini FAQ synthesis unavailable; retrieved source text will be used: {exc}",
            RuntimeWarning,
            stacklevel=2,
        )
        return None


@lru_cache(maxsize=1)
def _knowledge_index() -> KnowledgeRetriever:
    project_root = Path(__file__).resolve().parents[2]
    lexical = LocalKnowledgeIndex.from_files([
        project_root / "data/knowledge/faq.md",
        project_root / "data/knowledge/price-list.md",
    ])
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        return lexical
    try:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        from shramii_voice_agent.knowledge.hybrid import HybridKnowledgeIndex

        config = GeminiModelConfig.from_environment()
        return HybridKnowledgeIndex(
            list(lexical.chunks),
            document_embedder=GoogleGenerativeAIEmbeddings(
                model="gemini-embedding-001",
                task_type="RETRIEVAL_DOCUMENT",
                api_key=config.api_key,
            ),
            query_embedder=GoogleGenerativeAIEmbeddings(
                model="gemini-embedding-001",
                task_type="RETRIEVAL_QUERY",
                api_key=config.api_key,
            ),
        )
    except Exception as exc:
        warnings.warn(
            f"Gemini semantic FAQ retrieval unavailable; using local keyword retrieval: {exc}",
            RuntimeWarning,
            stacklevel=2,
        )
        return lexical


def _services(
    *,
    batch_slot_code: str | None = None,
    live_gemini: bool = False,
    persistence=None,
    customer_id: UUID = UUID("10000000-0000-4000-8000-000000000001"),
    visit_id: UUID = UUID("30000000-0000-4000-8000-000000000001"),
) -> WorkflowServices:
    return WorkflowServices(
        calling=CallingAgent(
            interaction_id=uuid4(),
            customer_id=customer_id,
            visit_id=visit_id,
        ),
        details=_detail_agent(batch_slot_code=batch_slot_code, live_gemini=live_gemini),
        faq=FaqAgent(_knowledge_index(), synthesizer=_faq_synthesizer()),
        scheduler=SchedulePlanner(),
        persistence=persistence,
    )


def _schedule_state(
    snapshot: ScheduleSnapshot,
    active_visit_id: UUID | None,
) -> dict[str, object]:
    waiting_by_customer = {entry.customer_id: entry for entry in snapshot.waiting_entries}
    inactive_statuses = {
        VisitStatus.CANCELLED,
        VisitStatus.COMPLETED,
        VisitStatus.NEEDS_HUMAN,
    }
    eligible_visits = [
        visit
        for visit in snapshot.visits
        if visit.visit_id == active_visit_id or visit.status not in inactive_statuses
    ]
    requests = [
        ScheduleRequest(
            visit_id=visit.visit_id,
            service_date=visit.service_date,
            waiting_entry_id=(entry.waiting_entry_id if (entry := waiting_by_customer.get(visit.customer_id)) else None),
            priority=entry.priority if entry else 0,
        )
        for visit in eligible_visits
    ]
    if sum(request.waiting_entry_id is not None for request in requests) != len(snapshot.waiting_entries):
        raise ValueError("every waiting-list entry must match exactly one visit for the service date")
    return {
        "active_visit_id": active_visit_id,
        "service_date": snapshot.visits[0].service_date if snapshot.visits else _configured_service_date(),
        "schedule_requests": requests,
        "service_slots": list(snapshot.slots),
        "existing_assignments": list(snapshot.assignments),
    }


def _print_result(result: dict[str, object]) -> None:
    printed_messages: set[str] = set()

    def print_once(message: str) -> None:
        if message not in printed_messages:
            print(message)
            printed_messages.add(message)

    for key in ("call_result", "detail_result", "faq_result", "schedule_result"):
        value = result.get(key)
        if value is None:
            continue
        if key == "call_result":
            print(f"Call outcome: {value.response.outcome.value}")
            print_once(value.message)
        elif key == "detail_result":
            if value.details is not None:
                print("Extracted details:")
                print(value.details.model_dump_json(indent=2))
            print_once(value.message)
        elif key == "faq_result":
            print_once(value.answer or "That information is not available in the current FAQ.")
        else:
            for entry in value:
                print(f"Decision: {entry.decision.action.value} — {entry.decision.reason}")

    if "handoff_reason" in result:
        print(f"Human follow-up: {result['handoff_reason'].value}")
        print_once(result["handoff_message"])


def _print_slot_options(persistence) -> None:
    """Show slot codes with their time windows before asking for a preference."""
    if persistence is None:
        options = (
            ("morning-1", "9:00 AM", "10:00 AM"),
            ("morning-2", "10:00 AM", "11:00 AM"),
            ("afternoon-1", "1:00 PM", "2:00 PM"),
            ("afternoon-2", "2:00 PM", "3:00 PM"),
        )
        print("Sample demo slot reference (not live availability):")
    else:
        snapshot = persistence.load_schedule_snapshot(_configured_service_date())
        options = tuple(
            (
                slot.slot_code,
                slot.starts_at.strftime("%I:%M %p").lstrip("0"),
                slot.ends_at.strftime("%I:%M %p").lstrip("0"),
            )
            for slot in snapshot.slots
        )
        print("Configured service slot times (booking availability is checked during scheduling):")

    unique_options = dict.fromkeys(options)
    if not unique_options:
        print("No service slot times are configured; a team member will follow up.")
        return
    for slot_code, starts_at, ends_at in unique_options:
        print(f"  {slot_code}: {starts_at}–{ends_at}")


def _run_batch_demo(persistence, *, live_gemini: bool = False) -> int:
    service_date = _configured_service_date()
    snapshot = persistence.load_schedule_snapshot(service_date)
    if not snapshot.visits:
        raise RuntimeError(f"no visits are seeded for {service_date.isoformat()}")
    if not snapshot.assignments:
        raise RuntimeError("the batch demo needs at least one seeded active booking")
    active = next(
        visit for visit in snapshot.visits
        if any(item.visit_id == visit.visit_id for item in snapshot.assignments)
    )
    slot_codes = {slot.service_slot_id: slot.slot_code for slot in snapshot.slots}
    active_slot = next(item for item in snapshot.assignments if item.visit_id == active.visit_id)
    services = _services(
        batch_slot_code=slot_codes[active_slot.service_slot_id],
        live_gemini=live_gemini,
        persistence=persistence,
        customer_id=active.customer_id,
        visit_id=active.visit_id,
    )
    if persistence.is_do_not_call(active.customer_id):
        print("The selected synthetic customer opted out; no automated interaction was started.")
        return 0
    state = _schedule_state(snapshot, active.visit_id)
    graph = build_voice_graph(services)
    print(
        f"Running synthetic batch: {len(snapshot.visits)} visits, "
        f"{len(snapshot.waiting_entries)} eligible wait-list entries, "
        f"{len(snapshot.assignments)} existing bookings."
    )
    result = graph.invoke({
        "operation": "call_menu",
        "menu_response": "1",
        "detail_transcript": "Refrigerator is not cooling near Lotus Park; preferred slot "
        f"{slot_codes[active_slot.service_slot_id]}.",
        **state,
    }, config={"run_name": "shramii-synthetic-batch", "tags": ["synthetic", "seeded-batch"]})
    _print_result(result)
    if live_gemini and (
        result.get("detail_result") is None
        or result["detail_result"].next_step != DetailNextStep.READY_FOR_DECISION
    ):
        print("Live Gemini batch did not produce schedulable details; no live-model pass recorded.")
        return 1
    return 0


def _interactive(persistence) -> int:
    services = _services(persistence=persistence)
    graph = build_voice_graph(services)
    print("Shramii appliance visit text simulation (synthetic IDs; no real calls).")
    print("1 confirm, 2 cancel, 3 reschedule, 4 ask a FAQ, or type stop to opt out.")
    print("Type /no-answer to record an unanswered call.")
    choice = input(f"{CALL_MENU}\nYour response: ").strip()
    if choice == "4":
        result = graph.invoke({"operation": "faq", "faq_question": input("Your question: ")})
        _print_result(result)
        return 0

    result = _invoke_menu(graph, choice)
    while result["call_result"].next_step.value == "retry_menu":
        retry = input(result["call_result"].message + "\nYour response: ").strip()
        result = _invoke_menu(graph, retry)
    _print_result(result)

    call_result = result["call_result"]
    if call_result.next_step.value != "collect_details":
        if persistence is not None and _should_refill_waitlist(call_result):
            _run_waitlist_schedule(graph, persistence)
        return 0

    correction = input("Any correction to your menu choice? Press Enter to continue: ").strip()
    if correction:
        result = graph.invoke({"operation": "call_follow_up", "follow_up_text": correction})
        _print_result(result)
        if result["call_result"].next_step.value != "collect_details":
            if persistence is not None and _should_refill_waitlist(result["call_result"]):
                _run_waitlist_schedule(graph, persistence)
            return 0

    _print_slot_options(persistence)
    transcript = input("Share the appliance issue, nearby landmark, and exact slot code: ").strip()
    detail_attempt_number = 1
    result = _run_detail_operation(
        graph, persistence, services.calling.visit_id, transcript,
        attempt_number=detail_attempt_number,
    )
    attempts = 0
    while (
        result.get("detail_result") is not None
        and result["detail_result"].next_step == DetailNextStep.ASK_CLARIFICATION
        and attempts < 2
    ):
        attempts += 1
        detail_attempt_number += 1
        clarification = input(result["detail_result"].message + "\nClarification: ").strip()
        transcript = f"{transcript}\nCustomer clarification: {clarification}"
        result = _run_detail_operation(
            graph, persistence, services.calling.visit_id, transcript,
            attempt_number=detail_attempt_number,
        )
    _print_result(result)
    if result.get("detail_result") is not None and result["detail_result"].next_step == DetailNextStep.ASK_CLARIFICATION:
        print("Clarification limit reached; a team member must follow up before scheduling.")
        if persistence is not None:
            unresolved = replace(
                result["detail_result"],
                next_step=DetailNextStep.HUMAN_HANDOFF,
                message="The required visit details remained unclear after two clarifications.",
                handoff_reason=HandoffReason.UNCLEAR_DETAILS,
            )
            persistence.record_details(
                services.calling.interaction_id,
                services.calling.customer_id,
                services.calling.visit_id,
                unresolved,
                attempt_number=detail_attempt_number + 1,
            )
            _run_waitlist_schedule(graph, persistence)
    elif (
        persistence is not None
        and result.get("detail_result") is not None
        and result["detail_result"].next_step == DetailNextStep.HUMAN_HANDOFF
    ):
        _run_waitlist_schedule(graph, persistence)
    if persistence is not None:
        print("Database persistence completed for recorded workflow outcomes.")
    return 0


def _should_refill_waitlist(call_result) -> bool:
    """Release capacity after cancellation, rescheduling, or human escalation."""
    return (
        call_result.handoff_reason is not None
        or call_result.response.outcome.value in {"cancelled", "reschedule_requested"}
    )


def _invoke_menu(graph, choice: str) -> dict[str, object]:
    return graph.invoke({
        "operation": "call_menu",
        "menu_response": None if choice.casefold() == "/no-answer" else choice,
    })


def _run_detail_operation(
    graph,
    persistence,
    visit_id: UUID,
    transcript: str,
    *,
    attempt_number: int = 1,
) -> dict[str, object]:
    result = graph.invoke({
        "operation": "details",
        "detail_transcript": transcript,
        "detail_attempt_number": attempt_number,
    })
    detail_result = result.get("detail_result")
    if (
        persistence is None
        or detail_result is None
        or detail_result.next_step != DetailNextStep.READY_FOR_DECISION
    ):
        return result

    snapshot = persistence.load_schedule_snapshot(_configured_service_date())
    schedule_result = graph.invoke({
        "operation": "schedule",
        **_schedule_state(snapshot, visit_id),
    })
    return {**result, **schedule_result}


def _run_waitlist_schedule(graph, persistence) -> None:
    snapshot = persistence.load_schedule_snapshot(_configured_service_date())
    if not snapshot.visits:
        return
    result = graph.invoke({
        "operation": "schedule",
        **_schedule_state(snapshot, None),
    })
    _print_result(result)


def main() -> int:
    """Run one local text interaction or the repeatable seeded batch demo."""
    load_dotenv(override=False)
    parser = argparse.ArgumentParser(description="Run the Shramii text simulation.")
    parser.add_argument("--persist", action="store_true", help="write to configured PostgreSQL and MongoDB")
    parser.add_argument(
        "--batch-demo",
        action="store_true",
        help="run one synthetic call-to-schedule graph with the 10-visit/4-wait-list database seed",
    )
    parser.add_argument(
        "--live-gemini",
        action="store_true",
        help="use real Gemini detail extraction in --batch-demo instead of the deterministic demo extractor",
    )
    inspection = parser.add_mutually_exclusive_group()
    inspection.add_argument(
        "--show-schedule",
        action="store_true",
        help="print the persisted schedule ordered by technician for the demo date",
    )
    inspection.add_argument(
        "--show-handoffs",
        action="store_true",
        help="print recent MongoDB events that need human follow-up",
    )
    args = parser.parse_args()
    if args.batch_demo and not args.persist:
        parser.error("--batch-demo requires --persist")
    if args.live_gemini and not args.batch_demo:
        parser.error("--live-gemini requires --batch-demo")
    if args.live_gemini and not os.environ.get("GEMINI_API_KEY", "").strip():
        parser.error("--live-gemini requires GEMINI_API_KEY")
    if args.batch_demo and (args.show_schedule or args.show_handoffs):
        parser.error("--batch-demo cannot be combined with a database inspection option")
    if (args.show_schedule or args.show_handoffs) and not args.persist:
        parser.error("database inspection requires --persist")
    persistence = create_workflow_persistence() if args.persist else None
    try:
        if args.show_schedule:
            rows = persistence.list_schedule_by_technician(_configured_service_date())
            print(json.dumps(rows, indent=2, default=str))
            return 0
        if args.show_handoffs:
            rows = persistence.find_handoffs()
            print(json.dumps(rows, indent=2, default=str))
            return 0
        if args.batch_demo:
            return _run_batch_demo(persistence, live_gemini=args.live_gemini)
        if persistence is not None and persistence.is_do_not_call(UUID("10000000-0000-4000-8000-000000000001")):
            print("This synthetic customer opted out; no automated interaction was started.")
            return 0
        return _interactive(persistence)
    finally:
        if persistence is not None:
            persistence.close()


if __name__ == "__main__":
    raise SystemExit(main())
