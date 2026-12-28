"""Run deterministic scenarios, or exercise the same graph with live Gemini."""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.details import DetailAgent, DetailNextStep
from shramii_voice_agent.agents.faq import FaqAgent, FaqAnswerSynthesizer, FaqNextStep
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
from shramii_voice_agent.knowledge.hybrid import HybridKnowledgeIndex, TextEmbedder
from shramii_voice_agent.knowledge.retrieval import LocalKnowledgeIndex
from shramii_voice_agent.llm.config import GeminiModelConfig
from shramii_voice_agent.llm.gemini import (
    create_gemini_detail_extractor,
    create_gemini_faq_synthesizer,
)

ROOT = Path(__file__).resolve().parents[1]
SERVICE_DATE = date(2027, 1, 5)
CUSTOMER_ID = UUID("10000000-0000-4000-8000-000000000001")
VISIT_ID = UUID("30000000-0000-4000-8000-000000000001")


@dataclass(slots=True)
class _LiveUsage:
    detail_extractions: int = 0
    document_embedding_batches: int = 0
    query_embeddings: int = 0
    synthesized_answers: int = 0
    embedding_failures: list[str] = field(default_factory=list)
    synthesis_failures: list[str] = field(default_factory=list)


class _ObservedExtractor:
    def __init__(self, extractor, usage: _LiveUsage) -> None:
        self._extractor = extractor
        self._usage = usage

    def extract(self, transcript_text: str) -> ExtractedVisitDetails:
        self._usage.detail_extractions += 1
        return self._extractor.extract(transcript_text)


class _ObservedEmbedder:
    def __init__(
        self, embedder: TextEmbedder, usage: _LiveUsage, *, api_key: str
    ) -> None:
        self._embedder = embedder
        self._usage = usage
        self._api_key = api_key

    def _record_failure(self, operation: str, exc: Exception) -> None:
        detail = str(exc).replace(self._api_key, "[REDACTED]")
        self._usage.embedding_failures.append(
            f"{operation}: {type(exc).__name__}: {detail}"
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        try:
            vectors = self._embedder.embed_documents(texts)
        except Exception as exc:
            self._record_failure("document embedding", exc)
            raise
        self._usage.document_embedding_batches += 1
        return vectors

    def embed_query(self, text: str) -> list[float]:
        try:
            vector = self._embedder.embed_query(text)
        except Exception as exc:
            self._record_failure("query embedding", exc)
            raise
        self._usage.query_embeddings += 1
        return vector


class _ObservedSynthesizer(FaqAnswerSynthesizer):
    def __init__(self, synthesizer: FaqAnswerSynthesizer, usage: _LiveUsage, *, api_key: str) -> None:
        self._synthesizer = synthesizer
        self._usage = usage
        self._api_key = api_key

    def synthesize(self, question: str, passage: str, *, requires_handoff: bool) -> str:
        try:
            answer = self._synthesizer.synthesize(
                question, passage, requires_handoff=requires_handoff
            )
        except Exception as exc:
            detail = str(exc).replace(self._api_key, "[REDACTED]")
            self._usage.synthesis_failures.append(f"{type(exc).__name__}: {detail}")
            raise
        self._usage.synthesized_answers += 1
        return answer


@dataclass(frozen=True, slots=True)
class _ScenarioAgents:
    details: DetailAgent
    faq: FaqAgent
    live_usage: _LiveUsage | None = None
    vector_index: HybridKnowledgeIndex | None = None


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


def _graph(
    caller: CallingAgent | None = None,
    *,
    details: DetailAgent | None = None,
    faq: FaqAgent | None = None,
):
    return build_voice_graph(WorkflowServices(
        calling=caller or _calling(),
        details=details or DetailAgent(_AmbiguousAfternoonExtractor()),
        faq=faq or _faq(),
        scheduler=SchedulePlanner(),
    ))


def _live_agents() -> _ScenarioAgents:
    load_dotenv(override=False)
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        raise SystemExit("Live scenarios require GEMINI_API_KEY in the environment or .env.")
    config = GeminiModelConfig.from_environment()
    usage = _LiveUsage()
    details = DetailAgent(_ObservedExtractor(
        create_gemini_detail_extractor(config), usage
    ))
    root = Path(__file__).resolve().parents[1]
    local = LocalKnowledgeIndex.from_files([
        root / "data/knowledge/faq.md",
        root / "data/knowledge/price-list.md",
    ])
    document_embedder = _ObservedEmbedder(
        GoogleGenerativeAIEmbeddings(
            model="gemini-embedding-001",
            task_type="RETRIEVAL_DOCUMENT",
            api_key=config.api_key,
        ),
        usage,
        api_key=config.api_key,
    )
    query_embedder = _ObservedEmbedder(
        GoogleGenerativeAIEmbeddings(
            model="gemini-embedding-001",
            task_type="RETRIEVAL_QUERY",
            api_key=config.api_key,
        ),
        usage,
        api_key=config.api_key,
    )
    vector_index = HybridKnowledgeIndex(
        list(local.chunks),
        document_embedder=document_embedder,
        query_embedder=query_embedder,
    )
    synthesizer = _ObservedSynthesizer(
        create_gemini_faq_synthesizer(config), usage, api_key=config.api_key
    )
    return _ScenarioAgents(
        details,
        FaqAgent(vector_index, synthesizer=synthesizer),
        usage,
        vector_index,
    )


def run_scenarios(*, live_gemini: bool = False) -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []
    agents = _live_agents() if live_gemini else _ScenarioAgents(
        DetailAgent(_AmbiguousAfternoonExtractor()), _faq()
    )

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

    details = _graph(details=agents.details, faq=agents.faq).invoke({
        "operation": "details",
        "detail_transcript": (
            "The refrigerator has a problem near Lotus Park. I can come after lunch."
            if live_gemini
            else "Come sometime after lunch, maybe."
        ),
    })["detail_result"]
    if live_gemini and details.handoff_reason == HandoffReason.TECHNICAL_FAILURE:
        raise SystemExit(
            "Live Gemini detail extraction failed. Check API connectivity and the local Gemini key."
        )
    assert details.next_step == DetailNextStep.ASK_CLARIFICATION
    if live_gemini:
        assert DetailField.PREFERRED_SLOT_CODE in details.clarification_fields
    else:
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

    usage_before_urgent = (
        agents.live_usage.detail_extractions if agents.live_usage is not None else 0
    )
    urgent = _graph(details=agents.details, faq=agents.faq).invoke({
        "operation": "details",
        "detail_transcript": "There is a burning smell from the refrigerator.",
    })["detail_result"]
    assert urgent.next_step == DetailNextStep.HUMAN_HANDOFF
    assert urgent.handoff_reason == HandoffReason.URGENT_ISSUE
    if agents.live_usage is not None:
        assert agents.live_usage.detail_extractions == usage_before_urgent
    results.append(("6", "Reports burning smell", "Urgent human handoff created before ordinary detail extraction or scheduling."))

    if live_gemini:
        faq_result = agents.faq.answer(
            "Does your team offer repair visits for water purifiers?"
        )
        assert agents.live_usage is not None
        if (
            agents.live_usage.document_embedding_batches == 0
            or agents.live_usage.query_embeddings == 0
        ):
            details = "; ".join(agents.live_usage.embedding_failures)
            raise SystemExit(
                "Live Gemini vector retrieval failed. "
                + (details if details else "No embedding request completed successfully.")
            )
        if faq_result.next_step != FaqNextStep.ANSWER or faq_result.source_id != "faq":
            raise SystemExit(
                "Live Gemini FAQ retrieval did not return the supported FAQ passage: "
                f"step={faq_result.next_step.value}, source={faq_result.source_id!r}, "
                f"handoff={faq_result.handoff_reason.value if faq_result.handoff_reason else None}, "
                f"document_embeddings={agents.live_usage.document_embedding_batches}, "
                f"query_embeddings={agents.live_usage.query_embeddings}."
            )
        assert agents.live_usage.document_embedding_batches == 1
        assert agents.live_usage.query_embeddings == 1
        if agents.live_usage.synthesized_answers != 1:
            details = "; ".join(agents.live_usage.synthesis_failures)
            raise SystemExit(
                "Live Gemini FAQ synthesis failed; the FAQ used its source-text fallback. "
                + (details if details else "No synthesized answer was returned.")
            )
        assert agents.vector_index is not None and agents.vector_index.vector_index_ready
        results.append(("7", "Asks about an appliance service", "Gemini vector retrieval found the supporting FAQ passage and Gemini synthesized a grounded answer."))
    else:
        price = agents.faq.answer("How much will the repair cost?")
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

    if live_gemini:
        assert agents.live_usage is not None
        slot = ServiceSlotRecord(
            service_slot_id=UUID("40000000-0000-4000-8000-000000000099"),
            technician_id=UUID("20000000-0000-4000-8000-000000000099"),
            service_date=SERVICE_DATE,
            slot_code="morning-1",
            starts_at=time(9),
            ends_at=time(10),
        )
        live_result = _graph(details=agents.details, faq=agents.faq).invoke({
            "operation": "call_menu",
            "menu_response": "1",
            "detail_transcript": (
                "The refrigerator is not cooling. The home is near Lotus Park. "
                "Please book the exact morning-1 slot."
            ),
            "active_visit_id": VISIT_ID,
            "service_date": SERVICE_DATE,
            "schedule_requests": [ScheduleRequest(VISIT_ID, SERVICE_DATE)],
            "service_slots": [slot],
            "existing_assignments": [],
        })
        if live_result["detail_result"].handoff_reason == HandoffReason.TECHNICAL_FAILURE:
            raise SystemExit(
                "Live Gemini call-details-schedule extraction failed. Check API connectivity."
            )
        assert live_result["call_result"].response.outcome == CallOutcome.CONFIRMED
        assert live_result["detail_result"].next_step == DetailNextStep.READY_FOR_DECISION
        assert live_result["schedule_result"][0].assignment is not None
        assert agents.live_usage.detail_extractions >= 2
        results.append(("9", "Live Gemini call → details → schedule", "Real Gemini extraction flowed through LangGraph and assigned the open morning-1 technician slot."))

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live-gemini",
        action="store_true",
        help="use Gemini for detail extraction, vector retrieval, and FAQ synthesis",
    )
    args = parser.parse_args()
    results = run_scenarios(live_gemini=args.live_gemini)
    print("| # | Scenario | Result |")
    print("|---:|---|---|")
    for number, scenario, result in results:
        print(f"| {number} | {scenario} | {result} |")
    if args.live_gemini:
        print("\nAll assignment scenarios and the full live Gemini workflow completed.")
        print("Calls use Gemini API and synthetic data; no customers or databases were contacted.")
    else:
        print("\nAll eight graph-driven deterministic assignment scenarios completed.")
        print("This script uses a fake detail extractor, mock IDs, and local knowledge; it does not call customers or databases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
