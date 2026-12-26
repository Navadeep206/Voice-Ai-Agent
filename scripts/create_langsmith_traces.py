"""Create safe synthetic success and failure traces for the Phase 10 review."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.details import DetailAgent
from shramii_voice_agent.agents.faq import FaqAgent
from shramii_voice_agent.agents.scheduling import SchedulePlanner
from shramii_voice_agent.graph.workflow import WorkflowServices, build_voice_graph
from shramii_voice_agent.knowledge.retrieval import LocalKnowledgeIndex


class _UnusedDetailExtractor:
    """Keep demo graph wiring complete without making a model request."""

    def extract(self, transcript_text: str) -> dict[str, object]:
        raise RuntimeError("detail extraction is not part of these trace examples")


def _require_langsmith_configuration() -> None:
    tracing_enabled = os.environ.get("LANGSMITH_TRACING", "").strip().casefold()
    if tracing_enabled not in {"true", "1", "yes", "on"}:
        raise SystemExit("Set LANGSMITH_TRACING=true to create the requested traces.")
    if not os.environ.get("LANGSMITH_API_KEY", "").strip():
        raise SystemExit("Set LANGSMITH_API_KEY in the local environment first.")


def _build_graph():
    project_root = Path(__file__).resolve().parents[1]
    knowledge = LocalKnowledgeIndex.from_files([
        project_root / "data" / "knowledge" / "faq.md",
        project_root / "data" / "knowledge" / "price-list.md",
    ])
    services = WorkflowServices(
        calling=CallingAgent(interaction_id=uuid4(), customer_id=uuid4()),
        details=DetailAgent(_UnusedDetailExtractor()),
        faq=FaqAgent(knowledge),
        scheduler=SchedulePlanner(),
    )
    return build_voice_graph(services)


def main() -> int:
    _require_langsmith_configuration()
    graph = _build_graph()

    graph.invoke(
        {
            "operation": "faq",
            "faq_question": "How can I reschedule my visit?",
        },
        config={
            "run_name": "phase-10-synthetic-success",
            "tags": ["phase-10", "synthetic"],
        },
    )
    print("Created successful synthetic workflow trace.")

    try:
        graph.invoke(
            {"operation": "unsupported_demo"},
            config={
                "run_name": "phase-10-synthetic-failure",
                "tags": ["phase-10", "synthetic", "expected-error"],
            },
        )
    except ValueError as exc:
        if "unsupported workflow operation" not in str(exc):
            raise
        print("Created expected failed synthetic workflow trace.")
    else:
        raise RuntimeError("unsupported operation unexpectedly completed")

    print(
        "Open the configured LangSmith project and save both phase-10 trace URLs "
        "or screenshots for assignment evidence."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
