"""Create a real Gemini-backed workflow trace and one expected failure trace."""

from __future__ import annotations

import asyncio
import os
import time
from datetime import date, time as datetime_time, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from dotenv import load_dotenv
from langsmith import Client

from shramii_voice_agent.agents.calling import CallingAgent
from shramii_voice_agent.agents.details import DetailAgent, DetailNextStep
from shramii_voice_agent.agents.faq import FaqAgent
from shramii_voice_agent.agents.scheduling import SchedulePlanner, ScheduleRequest
from shramii_voice_agent.domain.models import ServiceSlotRecord
from shramii_voice_agent.graph.workflow import WorkflowServices, build_voice_graph
from shramii_voice_agent.knowledge.retrieval import LocalKnowledgeIndex
from shramii_voice_agent.llm.config import GeminiModelConfig
from shramii_voice_agent.llm.gemini import create_gemini_detail_extractor
from shramii_voice_agent.persistence.factory import create_workflow_persistence
from shramii_voice_agent.persistence.workflow import WorkflowPersistence

TRACE_SUCCESS = "shramii-call-details-schedule"
TRACE_FAILURE = "shramii-expected-routing-failure"
VISIT_ID = UUID("30000000-0000-4000-8000-000000000001")
CUSTOMER_ID = UUID("10000000-0000-4000-8000-000000000001")
DATABASE_ENV_KEYS = ("POSTGRES_DSN", "MONGODB_URI", "MONGODB_DATABASE")


def _require_configuration() -> None:
    if os.environ.get("LANGSMITH_TRACING", "").strip().casefold() not in {"true", "1", "yes", "on"}:
        raise SystemExit("Set LANGSMITH_TRACING=true in the local environment first.")
    for key in ("LANGSMITH_API_KEY", "GEMINI_API_KEY"):
        if not os.environ.get(key, "").strip():
            raise SystemExit(f"Set {key} in the local environment first.")


def _configured_service_date() -> date:
    configured = os.environ.get("SHRAMII_SERVICE_DATE", "").strip()
    if not configured:
        return date.today() + timedelta(days=1)
    try:
        parsed = date.fromisoformat(configured)
        if parsed.isoformat() != configured:
            raise ValueError
        return parsed
    except ValueError as exc:
        raise SystemExit("SHRAMII_SERVICE_DATE must use YYYY-MM-DD.") from exc


def _build_graph(
    service_date: date, persistence: WorkflowPersistence | None = None
):
    root = Path(__file__).resolve().parents[1]
    knowledge = LocalKnowledgeIndex.from_files([
        root / "data/knowledge/faq.md",
        root / "data/knowledge/price-list.md",
    ])
    services = WorkflowServices(
        calling=CallingAgent(
            interaction_id=uuid4(), customer_id=CUSTOMER_ID, visit_id=VISIT_ID
        ),
        details=DetailAgent(
            create_gemini_detail_extractor(GeminiModelConfig.from_environment())
        ),
        faq=FaqAgent(knowledge),
        scheduler=SchedulePlanner(),
        persistence=persistence,
    )
    return build_voice_graph(services)


def _successful_input(
    service_date: date, persistence: WorkflowPersistence | None = None
) -> dict[str, object]:
    if persistence is not None:
        snapshot = persistence.load_schedule_snapshot(service_date)
        visit = next((item for item in snapshot.visits if item.visit_id == VISIT_ID), None)
        if visit is None or visit.customer_id != CUSTOMER_ID:
            raise RuntimeError(
                "The synthetic trace visit is missing for SHRAMII_SERVICE_DATE. "
                "Apply demo_seed.sql for that date, then rerun the trace script."
            )
        return {
            "operation": "call_menu",
            "menu_response": "1",
            "detail_transcript": (
                "The refrigerator is not cooling. The home is near Lotus Park. "
                "Please book the exact morning-1 slot."
            ),
            "active_visit_id": VISIT_ID,
            "service_date": service_date,
            "schedule_requests": [ScheduleRequest(VISIT_ID, service_date)],
            "service_slots": list(snapshot.slots),
            "existing_assignments": list(snapshot.assignments),
        }

    slot = ServiceSlotRecord(
        service_slot_id=UUID("40000000-0000-4000-8000-000000000001"),
        technician_id=UUID("20000000-0000-4000-8000-000000000001"),
        service_date=service_date,
        slot_code="morning-1",
        starts_at=datetime_time(9),
        ends_at=datetime_time(10),
    )
    return {
        "operation": "call_menu",
        "menu_response": "1",
        "detail_transcript": (
            "The refrigerator is not cooling. The home is near Lotus Park. "
            "Please book the exact morning-1 slot."
        ),
        "active_visit_id": VISIT_ID,
        "service_date": service_date,
        "schedule_requests": [ScheduleRequest(VISIT_ID, service_date)],
        "service_slots": [slot],
    }


def _trace_url(client: Client, run_id: UUID, project_id: UUID) -> str:
    """Wait briefly for asynchronous trace ingestion, then return its UI URL."""
    last_error: Exception | None = None
    for attempt in range(5):
        try:
            asyncio.run(
                client.runs.retrieve(
                    str(run_id), project_id=str(project_id), selects=["ID"]
                )
            )
            result = asyncio.run(
                client.runs.get_url(
                    str(run_id), project_id=str(project_id), trace_id=str(run_id)
                )
            )
            return str(result.url)
        except Exception as exc:
            last_error = exc
            if attempt < 4:
                time.sleep(1)
    raise RuntimeError("LangSmith accepted the run but its trace URL was not available yet.") from last_error


def main() -> int:
    load_dotenv(override=False)
    _require_configuration()
    client = Client()
    project_name = os.environ.get("LANGSMITH_PROJECT", "shramii-voice-agent").strip()
    try:
        # Fail before spending a Gemini request when tracing credentials cannot
        # write to the configured LangSmith workspace.
        project = client.create_project(project_name, upsert=True)
    except Exception as exc:
        raise SystemExit(
            "LangSmith rejected the configured API key or workspace access. "
            "Update LANGSMITH_API_KEY/permissions and rerun; no Gemini request was sent."
        ) from exc

    configured_db_keys = [key for key in DATABASE_ENV_KEYS if os.environ.get(key, "").strip()]
    persistence = None
    try:
        if configured_db_keys and len(configured_db_keys) != len(DATABASE_ENV_KEYS):
            missing = ", ".join(key for key in DATABASE_ENV_KEYS if key not in configured_db_keys)
            raise SystemExit(f"Database trace persistence needs all three settings; missing: {missing}.")
        if configured_db_keys:
            persistence = create_workflow_persistence()
        service_date = _configured_service_date()
        graph = _build_graph(service_date, persistence)
        success_id = uuid4()
        result = graph.invoke(
            _successful_input(service_date, persistence),
            config={
                "run_id": success_id,
                "run_name": TRACE_SUCCESS,
                "tags": ["assignment", "synthetic", "end-to-end"],
                "metadata": {
                    "scenario": "call_menu_details_schedule",
                    "synthetic": True,
                    "database_persistence": persistence is not None,
                },
            },
        )
        if result["detail_result"].next_step != DetailNextStep.READY_FOR_DECISION:
            raise RuntimeError("Gemini did not return complete details; no schedule was created.")
        if not result.get("schedule_result") or result["schedule_result"][0].assignment is None:
            raise RuntimeError("the successful trace did not reach a schedule assignment.")

        failure_id = uuid4()
        try:
            graph.invoke(
                {"operation": "unsupported_demo"},
                config={
                    "run_id": failure_id,
                    "run_name": TRACE_FAILURE,
                    "tags": ["assignment", "synthetic", "expected-error"],
                },
            )
        except ValueError as exc:
            if "unsupported workflow operation" not in str(exc):
                raise
        else:
            raise RuntimeError("unsupported operation unexpectedly completed")

        client.flush(timeout=20)
        print(f"LangSmith project: {project_name} ({project.id})")
        for run_id, name in ((success_id, TRACE_SUCCESS), (failure_id, TRACE_FAILURE)):
            print(f"{name}: {_trace_url(client, run_id, project.id)}")
        print("The successful trace includes call_menu -> Gemini details -> schedule.")
        if persistence is not None:
            print("The same trace persisted its call, detail, and schedule events to PostgreSQL and MongoDB.")
        return 0
    finally:
        if persistence is not None:
            persistence.close()


if __name__ == "__main__":
    raise SystemExit(main())
