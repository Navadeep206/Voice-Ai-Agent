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
return result objects. Persistence is an optional protocol dependency, so the
graph stays independent of database drivers while production composition can
record each result. Handoff paths converge on a node that exposes one typed
reason and a customer-facing follow-up message.

## Invocation contract

Construct a fresh `WorkflowServices` bundle per interaction. The calling-agent
instance inside it is intentionally session-scoped so a later `call_follow_up`
operation can apply a correction to the earlier menu choice. To enable durable
audit writes, create the configured adapter with
`create_workflow_persistence()` and pass it as `WorkflowServices.persistence`.
Call `persistence.close()` when the application shuts down. Database schemas
must be applied before creating the adapter; startup pings both stores and
fails if either is unavailable. The graph still has no checkpointer, so a
process restart loses in-memory calling state even though completed outcomes
are persisted.

PostgreSQL writes relational call outcomes and schedule assignments in short
transactions. MongoDB stores validated interaction events and handoff records.
These two databases do not share a distributed transaction: if MongoDB fails
after a PostgreSQL commit, the graph surfaces the failure and an idempotent
workflow retry can safely repeat the writes using stable event and attempt IDs.

Operations are `call_menu`, `call_follow_up`, `details`, `faq`, and `schedule`.
For detail-to-schedule routing, provide `active_visit_id`, `service_date`, the
batch `schedule_requests`, and the date's `service_slots`. The graph inserts the
validated preferred slot from the detail result into the matching request
before invoking the planner. It requires exactly one matching request.

Clarification results end the current graph invocation. The CLI collects a
clarification, appends it to the original transcript, and invokes the detail
operation again with a new attempt number. It allows two clarification turns,
then reports a human follow-up instead of scheduling uncertain details. The
persisted CLI loads a typed PostgreSQL snapshot only after details are ready,
then invokes the schedule operation. This avoids reading the full schedule on
clarification turns.

A detail handoff marks the visit `needs_human` and cancels any active local
assignment before its MongoDB handoff event is recorded. Schedule batches keep
all handoff entries in `schedule_handoffs`; the top-level message summarizes
each affected visit while `handoff_reason` identifies the first entry for
compatibility with single-handoff consumers.

`shramii-demo --persist --batch-demo` runs one deterministic synthetic
`call_menu -> details -> schedule` path with all 10 seeded visits, the 6
existing bookings, and the 4 eligible waiting-list entries as scheduling
context. The demo reads the snapshot from PostgreSQL and writes schedule
decisions through the existing persistence boundary.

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
by an approved privacy and retention policy. The trace generator uses a fixed
synthetic repair transcript and an invalid operation name. The successful path
calls Gemini for structured detail extraction and continues through the
schedule node. It does not load customer transcripts or use database records.

From the repository root, after installing the project and setting the local
LangSmith environment variables, run:

```sh
python scripts/create_langsmith_traces.py
```

The script creates one successful `shramii-call-details-schedule` trace and one
failed `shramii-expected-routing-failure` trace in the configured project. The
successful root run contains the menu response, Gemini structured extraction,
and slot assignment. The failed trace is an expected graph error from an
unsupported operation. It prints direct URLs for both traces after confirming
that LangSmith accepted the API key. Use only the synthetic transcript in this
script; LangSmith records run inputs and outputs.
