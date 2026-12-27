# Project Architecture

## Purpose

Describe the boundaries and data flow implemented by the Shramii Voice AI Agent. The Phase 1 requirements remain the source of truth for behavior.

## Decisions

- **Language and interface:** Python 3.11 or newer, with a local command-line text simulation as the demo entry point. The simulation accepts a typed response or transcript and does not place phone calls.
- **Workflow:** LangGraph owns workflow state, node transitions, and conditional routing. It does not own database query details or customer-facing prompt text.
- **Agent logic:** Keep calling, detail extraction, scheduling decisions, and FAQ retrieval/answer policy in focused modules. LangChain is the model, prompt, vector-store, and structured-output boundary for model-backed behavior.
- **Data contracts:** Use Pydantic 2 at the domain boundaries to validate agent input/output and serialize the shared JSON shapes.
- **Model boundary:** Keep LangChain model construction and structured-output adapters in `llm/`; agent modules own task-specific decisions and call that boundary.
- **Data:** PostgreSQL is the source of truth for customers, visits, technicians, waiting-list entries, responses, and schedule assignments. MongoDB stores flexible transcripts, extracted payloads, and decision/handoff records.
- **Persistence efficiency:** PostgreSQL connections are reused through a bounded process-local pool. Schedule writes are batched in one transaction, and schedule events use one MongoDB bulk insert with idempotent duplicate validation.
- **External services:** Put language-model and database access behind configuration and adapter boundaries. Mock mode remains available for deterministic local demonstrations; provider credentials never live in source control.
- **Presentation:** Keep terminal input/output in the CLI adapter. Agent modules return typed results and do not print directly.
- **Integration design:** Describe booking-platform APIs and webhooks in a separate design artifact. The assignment demo does not connect to a real booking platform.

## Module responsibilities

| Area | Responsibility | Must not own |
| --- | --- | --- |
| `domain/` | Typed business records, enums, invariants, and scheduling rules | CLI, database clients, or LLM prompts |
| `agents/` | Calling response handling, detail extraction, and decision reasoning | Workflow sequencing or persistence implementation |
| `llm/` | LangChain model construction, task prompts, and validated model-output adapters | Workflow transitions or persistence |
| `knowledge/` | FAQ/price-list sources and retrieval interface | Customer state or scheduling writes |
| `graph/` | LangGraph state, node composition, and conditional transitions | SQL/Mongo query construction or terminal I/O |
| `persistence/` | PostgreSQL/Mongo repositories and transaction boundaries | Prompt construction or user interaction |
| `cli.py` | Terminal composition root and text input/output | Agent behavior or SQL/Mongo query construction |
| `llm/config.py` | Validated Gemini environment settings | Business policy |
| `persistence/config.py` | Validated PostgreSQL/MongoDB environment settings | Business policy |

## End-to-end flow

```mermaid
flowchart TD
    CLI[Text simulation] --> APP[CLI composition root]
    APP --> GRAPH[LangGraph workflow]
    GRAPH --> CALL[Calling agent]
    CALL -->|no answer, cancel, stop contact| RECORD[Repository adapters]
    CALL -->|confirm or reschedule| DETAILS[Detail agent]
    CALL -->|FAQ question| FAQ[FAQ and price-list retrieval]
    FAQ -->|supported answer| CALL
    FAQ -->|answer missing| HUMAN[Human handoff with reason]
    DETAILS -->|complete and clear| DECIDE[Decision agent]
    DETAILS -->|urgent, unclear, or missing| HUMAN
    DECIDE -->|slot available| RECORD
    DECIDE -->|conflict or unsupported decision| HUMAN
    CALL --> RECORD
    DETAILS --> RECORD
    HUMAN --> RECORD
    RECORD --> PG[(PostgreSQL schedule and call outcomes)]
    RECORD --> MONGO[(MongoDB interaction log)]
    GRAPH --> OUT[Simulation result]
```

The graph coordinates one interaction at a time. Each run carries an interaction identifier and customer/visit identifiers; the graph itself has no checkpoint store, so its in-memory calling state does not survive a process restart. Persistence event IDs are stable for supported retries. Agent results are explicit values; graph routing examines status and confidence fields rather than parsing user-facing prose.

The CLI loads the PostgreSQL schedule snapshot only after detail extraction is complete. Clarification turns do not need technician or wait-list data. Static FAQ and price-list content is loaded once per process. With Gemini configured, document embeddings populate a process-local LangChain vector store and retrieved passages feed grounded FAQ answer synthesis. Without Gemini, cached lexical chunk tokens support deterministic source-text answers.

## Failure boundaries

- **Invalid or incomplete customer input:** Validate at the input/model-output boundary. Preserve the original response, represent unresolved fields explicitly, and route cases needing judgment to a human.
- **Model or retrieval failure:** Return a typed failure outcome. Do not claim an answer or confirmed booking when the model/retriever failed. Retry only bounded, safe operations; otherwise create a visible handoff/failure record.
- **PostgreSQL failure:** Do not report a schedule change as successful unless the transaction commits. Keep assignment writes guarded by database constraints and safe to retry.
- **MongoDB logging failure:** Surface that audit persistence failed. Do not silently claim the full interaction was recorded.
- **Repeated workflow events:** Use a stable interaction/event key and repository-level idempotency so a retry does not duplicate a response or schedule assignment.
- **Stop-contact request:** When persistence is configured, the call response and customer suppression flag commit together before the CLI reports success. Without persistence, the result only contains suppression intent and must not be used to authorize later automated calls.

## Current source layout

```text
src/shramii_voice_agent/
├── agents/
├── domain/
├── graph/
├── knowledge/
├── llm/
├── persistence/
│   └── schema/
└── cli.py
data/
├── examples/
└── knowledge/
docs/
scripts/
```

The CLI uses local FAQ and price documents under `data/knowledge/`. Synthetic extraction examples live under `data/examples/`. Database schemas and demo seed are separate files under `persistence/schema/`. Do not commit local database volumes, generated run logs, or secret configuration.

## Dependency direction

```text
cli -> graph -> agents -> domain
cli -> knowledge and optional persistence adapters
agents -> knowledge and llm interfaces
llm -> LangChain provider adapter
persistence adapters -> domain records
```

The domain layer stays independent of LangGraph, LangChain, database drivers, and terminal I/O. The CLI is the composition root that supplies implementations to the workflow. Database persistence remains optional for local agent runs; `shramii-demo --persist` requires reachable services and applied schemas.

## Current limitations

- No telephony provider or live booking-platform adapter is connected.
- The CLI can confirm/cancel/reschedule, collect and clarify details, answer FAQs, and run a seeded call-to-schedule batch through the graph. It remains a text simulation and does not place real calls.
- MongoDB and PostgreSQL are not bundled; persistence requires user-provided services and environment settings.
- LangSmith traces require a user-provided API key and explicit tracing configuration.
