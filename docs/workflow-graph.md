# LangGraph Workflow

## Graph shape

```mermaid
flowchart TD
    START --> ROUTE{Operation}
    ROUTE --> CALL[Calling agent]
    ROUTE --> DETAILS[Detail agent]
    ROUTE --> FAQ[FAQ agent]
    ROUTE --> SCHEDULE[Schedule planner]
    CALL -->|needs details| DETAILS
    CALL -->|invalid input exhausted or stop contact| HUMAN[Handoff result]
    DETAILS -->|complete and planning context supplied| SCHEDULE
    DETAILS -->|needs clarification| END
    DETAILS -->|urgent or extraction failure| HUMAN
    FAQ -->|supported answer| END
    FAQ -->|unsupported, ambiguous, or price follow-up| HUMAN
    SCHEDULE -->|capacity or safety handoff| HUMAN
    SCHEDULE --> END
    HUMAN --> END
```

`graph/workflow.py` builds a LangGraph `StateGraph` with explicit operation
routing and typed state fields. Nodes call the existing agent modules and
return result objects; they do not write to databases or print to the terminal.
Handoff paths converge on a node that exposes one typed reason and a
customer-facing follow-up message.

## Invocation contract

Construct a fresh `WorkflowServices` bundle per interaction. The calling-agent
instance inside it is intentionally session-scoped so a later `call_follow_up`
operation can apply a correction to the earlier menu choice. The graph has no
checkpointer or database integration yet; a process restart loses this
in-memory calling state.

Operations are `call_menu`, `call_follow_up`, `details`, `faq`, and `schedule`.
For detail-to-schedule routing, provide `active_visit_id`, `service_date`, the
batch `schedule_requests`, and the date's `service_slots`. The graph inserts the
validated preferred slot from the detail result into the matching request
before invoking the planner. It requires exactly one matching request.

Clarification results end the current run so the simulation or a human can
collect more input and invoke the detail operation again. A ready detail result
without scheduling context also ends cleanly, leaving persistence and workflow
continuation to the composition layer.

## Dependency

LangGraph is added as a runtime dependency. It owns state and conditional
routing; calling, detail, FAQ, and scheduling logic remain focused modules.

## LangSmith tracing

LangSmith tracing is opt-in. Set `LANGSMITH_TRACING=true`, provide
`LANGSMITH_API_KEY`, and optionally set `LANGSMITH_PROJECT` in the local
environment. The checked-in `.env.example` leaves tracing disabled. LangChain
and LangGraph use these environment variables for automatic tracing; no API key
is required to run the local workflow with tracing disabled.

Traces can contain invocation inputs, outputs, prompts, and intermediate state.
Keep tracing disabled for real customer calls unless the interaction is covered
by an approved privacy and retention policy. The Phase 10 trace generator uses
only fixed synthetic FAQ input and an invalid operation name. It does not load
customer transcripts or call an LLM.

From the repository root, after installing the project and setting the local
LangSmith environment variables, run:

```sh
python scripts/create_langsmith_traces.py
```

The script creates one successful `phase-10-synthetic-success` trace and one
failed `phase-10-synthetic-failure` trace in the configured project. The failed
trace is an expected graph error from an unsupported operation. The script exits
successfully only when both invocations behave as expected. In LangSmith, open
the configured project, locate both runs by name, and save their URLs or
screenshots for the assignment evidence. The script cannot create cloud traces
without a valid LangSmith API key and network access.
