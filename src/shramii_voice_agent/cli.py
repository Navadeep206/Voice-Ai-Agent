"""Terminal text simulation composed from the reusable workflow modules."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import UUID, uuid4

from dotenv import load_dotenv

from shramii_voice_agent.agents.calling import CALL_MENU, CallingAgent
from shramii_voice_agent.agents.details import DetailAgent
from shramii_voice_agent.agents.faq import FaqAgent
from shramii_voice_agent.agents.scheduling import SchedulePlanner
from shramii_voice_agent.domain.models import ExtractedVisitDetails
from shramii_voice_agent.graph.workflow import WorkflowServices, build_voice_graph
from shramii_voice_agent.knowledge.retrieval import LocalKnowledgeIndex
from shramii_voice_agent.llm.config import GeminiModelConfig
from shramii_voice_agent.llm.gemini import create_gemini_detail_extractor
from shramii_voice_agent.persistence.factory import create_workflow_persistence


class _UnconfiguredExtractor:
    """Produce a typed failure when Gemini is unavailable; never invent details."""

    def extract(self, transcript_text: str) -> ExtractedVisitDetails:
        raise RuntimeError("Gemini detail extraction is not configured")


def _detail_agent() -> DetailAgent:
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return DetailAgent(create_gemini_detail_extractor(GeminiModelConfig.from_environment()))
    return DetailAgent(_UnconfiguredExtractor())


def _knowledge_index() -> LocalKnowledgeIndex:
    project_root = Path(__file__).resolve().parents[2]
    return LocalKnowledgeIndex.from_files([
        project_root / "data/knowledge/faq.md",
        project_root / "data/knowledge/price-list.md",
    ])


def _print_result(result: dict[str, object]) -> None:
    for key in ("call_result", "detail_result", "faq_result", "schedule_result"):
        value = result.get(key)
        if value is None:
            continue
        if key == "call_result":
            print(f"Call outcome: {value.response.outcome.value}")
            print(value.message)
        elif key == "detail_result":
            if value.details is not None:
                print("Extracted details:")
                print(value.details.model_dump_json(indent=2))
            print(value.message)
        elif key == "faq_result":
            print(value.answer or "That information is not available in the current FAQ.")
        else:
            for entry in value:
                print(f"Decision: {entry.decision.action.value} — {entry.decision.reason}")

    if "handoff_reason" in result:
        print(f"Human follow-up: {result['handoff_reason'].value}")
        print(result["handoff_message"])


def main() -> int:
    """Run one local text interaction; optional persistence is enabled by flag."""
    import argparse

    load_dotenv(override=False)
    parser = argparse.ArgumentParser(description="Run the Shramii text simulation.")
    parser.add_argument(
        "--persist",
        action="store_true",
        help="write outcomes to configured PostgreSQL and MongoDB services",
    )
    args = parser.parse_args()

    interaction_id = uuid4()
    customer_id = UUID("10000000-0000-4000-8000-000000000001")
    visit_id = UUID("30000000-0000-4000-8000-000000000001")
    persistence = create_workflow_persistence() if args.persist else None
    try:
        if persistence is not None and persistence.is_do_not_call(customer_id):
            print("This synthetic customer opted out; no automated interaction was started.")
            return 0
        services = WorkflowServices(
            calling=CallingAgent(
                interaction_id=interaction_id,
                customer_id=customer_id,
                visit_id=visit_id,
            ),
            details=_detail_agent(),
            faq=FaqAgent(_knowledge_index()),
            scheduler=SchedulePlanner(),
            persistence=persistence,
        )
        graph = build_voice_graph(services)
        print("Shramii appliance visit text simulation (synthetic IDs; no real calls).")
        print("1 confirm, 2 cancel, 3 reschedule, 4 ask a FAQ, or type stop to opt out.")
        print("Type /no-answer to record an unanswered call.")
        choice = input(f"{CALL_MENU}\nYour response: ").strip()
        if choice == "4":
            result = graph.invoke({
                "operation": "faq",
                "faq_question": input("Your question: "),
            })
        else:
            transcript = None
            if choice in {"1", "3"}:
                transcript = input("Share the appliance issue, landmark, and exact slot code: ")
                if not os.environ.get("GEMINI_API_KEY", "").strip():
                    print("Gemini is not configured; detail extraction will safely hand off.")
            result = graph.invoke({
                "operation": "call_menu",
                "menu_response": None if choice.casefold() == "/no-answer" else choice,
                **({"detail_transcript": transcript} if transcript is not None else {}),
            })
            while (
                result.get("call_result") is not None
                and result["call_result"].next_step.value == "retry_menu"
            ):
                retry = input(result["call_result"].message + "\nYour response: ").strip()
                retry_state: dict[str, object] = {
                    "operation": "call_menu",
                    "menu_response": None if retry.casefold() == "/no-answer" else retry,
                }
                if retry in {"1", "3"}:
                    retry_state["detail_transcript"] = input(
                        "Share the appliance issue, landmark, and exact slot code: "
                    )
                result = graph.invoke(retry_state)
        _print_result(result)
        if args.persist:
            print("Database persistence completed for this workflow result.")
        return 0
    finally:
        if persistence is not None:
            persistence.close()


if __name__ == "__main__":
    raise SystemExit(main())
