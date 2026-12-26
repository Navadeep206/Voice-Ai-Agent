# Project Architecture

## Purpose

Describe the boundaries and data flow for the Shramii Voice AI Agent before implementing agent logic. The Phase 1 requirements remain the source of truth for behavior.

## Decisions

- **Language and interface:** Python 3.11 or newer, with a local command-line text simulation as the demo entry point. The simulation accepts a typed response or transcript and does not place phone calls.
- **Workflow:** LangGraph owns workflow state, node transitions, and conditional routing. It does not own database query details or customer-facing prompt text.
- **Agent logic:** Keep calling, detail extraction, scheduling decisions, and FAQ retrieval in focused modules. LangChain is the model/prompt/structured-output boundary for model-backed behavior.
- **Data contracts:** Use Pydantic 2 at the domain boundaries to validate agent input/output and serialize the shared JSON shapes.
- **Model boundary:** Keep LangChain model construction and structured-output adapters in `llm/`; agent modules own task-specific decisions and call that boundary.
- **Data:** PostgreSQL is the source of truth for customers, visits, technicians, waiting-list entries, responses, and schedule assignments. MongoDB stores flexible transcripts, extracted payloads, and decision/handoff records.
- **External services:** Put language-model and database access behind configuration and adapter boundaries. Mock mode remains available for deterministic local demonstrations; provider credentials never live in source control.
- **Presentation:** Keep terminal input/output in the simulation adapter. Agent modules return typed results and do not print directly.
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
| `simulation/` | Mock call/session input and readable output | Business decisions or direct database access |
| `config.py` | Validated runtime configuration and safe defaults | Business policy |
| `cli.py` | Composition root: load config, wire adapters, start simulation | Agent behavior or persistence rules |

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

The graph coordinates one interaction at a time. Each run carries a stable interaction identifier and customer/visit identifiers so retries can be recognized. Agent results are explicit values; graph routing examines status and confidence fields rather than parsing user-facing prose.

## Failure boundaries

- **Invalid or incomplete customer input:** Validate at the input/model-output boundary. Preserve the original response, represent unresolved fields explicitly, and route cases needing judgment to a human.
- **Model or retrieval failure:** Return a typed failure outcome. Do not claim an answer or confirmed booking when the model/retriever failed. Retry only bounded, safe operations; otherwise create a visible handoff/failure record.
- **PostgreSQL failure:** Do not report a schedule change as successful unless the transaction commits. Keep assignment writes guarded by database constraints and safe to retry.
- **MongoDB logging failure:** Surface that audit persistence failed. Do not silently claim the full interaction was recorded.
- **Repeated workflow events:** Use a stable interaction/event key and repository-level idempotency so a retry does not duplicate a response or schedule assignment.
- **Stop-contact request:** Persist the suppression state before any later automated call can be initiated.

## Planned repository layout

```text
.
├── docs/
│   ├── architecture.md
│   └── phase-1-requirements.md
├── src/
│   └── shramii_voice_agent/
│       ├── agents/
│       ├── domain/
│       │   ├── enums.py
│       │   └── models.py
│       ├── graph/
│       ├── knowledge/
│       ├── llm/
│       ├── persistence/
│       │   └── schema/
│       ├── simulation/
│       ├── cli.py
│       └── config.py
├── data/
│   └── knowledge/
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
└── rules.md
```

Create modules when their phase begins instead of adding empty placeholder files. Keep the FAQ and price list as small, reviewable source documents under `data/knowledge/`. Do not commit local database volumes, generated run logs, or secret configuration.

## Dependency direction

```text
cli -> graph -> agents -> domain
cli -> persistence adapters
agents -> knowledge and llm interfaces
llm -> LangChain provider adapter
persistence adapters -> domain records
simulation -> cli-facing input/output contracts
```

The domain layer stays independent of LangGraph, LangChain, database drivers, and terminal I/O. The CLI is the composition root that supplies implementations to the workflow. Pin compatible dependency versions when the corresponding implementation phase starts, after the required interfaces are clear.

## Phase 2 exit criteria

- The workflow and module boundaries are documented.
- The planned source layout gives each responsibility one clear home.
- The Python package scaffold and ignore rules exist without placeholder modules or premature dependencies.
- Real telephony and booking-platform connectivity are outside the demo's runtime path.
