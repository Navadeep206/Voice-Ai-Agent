# Shramii Voice AI Agent

A modular Python demo for appliance-service calls. It confirms or reschedules visits, gathers repair details, answers supported FAQs, and plans technician bookings through a typed LangGraph workflow.

> **Demo scope:** This project uses synthetic customer data. It simulates calls in a terminal; it does not place phone calls or connect to a live booking-platform API.

## Demo video

[Watch the three-minute Shramii demo](https://drive.google.com/file/d/1o01mY1IAWm0y7w5xS_GpBA9We6yxi-0b/view?usp=sharing)

## What it does

- Handles confirm, cancel, reschedule, no-answer, and do-not-call responses.
- Extracts the appliance issue, nearby landmark, preferred slot, and language with Gemini structured output.
- Asks for clarification when required details are missing and hands unsafe or urgent cases to a person.
- Answers FAQs with lexical fallback, a Gemini-embedded LangChain vector store, and optional grounded Gemini synthesis from retrieved source passages.
- Plans technician assignments while guarding against double-booking.
- Optionally persists relational booking state in PostgreSQL and interaction events in MongoDB.

## Quick start

**Requirements:** Python 3.11+ and [uv](https://docs.astral.sh/uv/).

From the repository root:

```sh
uv sync --extra test
cp .env.example .env
```

Add the integration credentials you need to `.env` (see [Configuration](#configuration)), then start the interactive demo:

```sh
uv run shramii-demo
```

The CLI shows the menu and prompts for responses. On a confirmation or reschedule path, press Enter at the correction prompt to continue. It then displays slot codes and times before asking for repair details. Without persistence, those are **sample demo times**, not live availability.

Example detail input:

```text
My refrigerator is not cooling, near Lotus Park, morning-1
```

The detail extractor needs `GEMINI_API_KEY`. Without a working Gemini connection, the app fails safely to human follow-up instead of inventing repair details. FAQ lookup falls back to local lexical retrieval and source text when Gemini is unavailable; deterministic scenarios can run without a Gemini key.

## Run modes

| Command | What it does | Database writes |
| --- | --- | --- |
| `uv run shramii-demo` | Interactive terminal simulation | No |
| `uv run shramii-demo --persist` | Interactive flow with PostgreSQL and MongoDB persistence | Yes |
| `uv run shramii-demo --persist --batch-demo` | Deterministic seeded call → details → schedule workflow | Yes |
| `uv run shramii-demo --persist --batch-demo --live-gemini` | Seeded call → Gemini detail extraction → schedule workflow | Yes; requires `GEMINI_API_KEY` |
| `uv run shramii-demo --persist --show-schedule` | Prints persisted bookings by technician | No |
| `uv run shramii-demo --persist --show-handoffs` | Prints recent MongoDB human-handoff events | No |

`--batch-demo` requires the schemas and demo seed data. A fresh seed contains 10 visits, 3 technicians, 12 service slots, 6 existing bookings, and 4 waiting-list entries for tomorrow's service date. The batch can assign eligible wait-list customers to open slots. It is safe to rerun: existing bookings are retained, and entries already booked are no longer waiting.

Use `--live-gemini` with `--batch-demo` to replace the batch's deterministic
detail extractor with Gemini. This mode requires working Gemini API access and
fails if Gemini does not return schedulable details; it still uses synthetic
customer data and writes the resulting workflow to the configured databases.
Keep the deterministic command for repeatable database-seed demonstrations.

Run the eight repeatable graph scenarios with deterministic model output:

```sh
uv run python scripts/run_scenarios.py
```

To exercise the same scenarios with live Gemini detail extraction, semantic
vector retrieval, FAQ synthesis, and one complete call → details → schedule
graph run, use:

```sh
uv run python scripts/run_scenarios.py --live-gemini
```

The live run requires `GEMINI_API_KEY` and network access, sends only synthetic
questions and visit details to Gemini, and does not write to PostgreSQL or
MongoDB. It makes model and embedding API requests and may use your account's
quota.

## Manual test ideas

Start each scenario with `uv run shramii-demo` unless the row says otherwise.

| Scenario | Input | Expected behavior |
| --- | --- | --- |
| Confirm and collect details | `1`, Enter at correction prompt, then provide issue, landmark, and slot | Structured details are shown; missing information triggers clarification |
| Cancel | `2` | Cancellation is recorded; no detail prompt |
| Reschedule | `3` | Reschedule request is recorded and preferred time can be provided |
| FAQ | `4`, then `What services do you provide?` | Answer is grounded in `data/knowledge/faq.md` |
| Sample price | `4`, then ask for an appliance repair price | Clearly labeled illustrative demo values are returned with human follow-up for an actual quote |
| No answer | `/no-answer` | Call is recorded as unanswered, not confirmed |
| Opt out | `stop` | Further automated contact is suppressed |
| Urgent issue | Confirm, press Enter at correction, then report smoke or a burning smell | Urgent human handoff; no scheduling |
| Seeded scheduling | `uv run shramii-demo --persist --batch-demo` | The full graph plans and persists schedule decisions |

For the confirm path, the CLI prints slot reference timings before the detail prompt. With persistence enabled, it reads configured time windows from PostgreSQL; booking availability is checked during scheduling.

## Screenshots

These examples show the terminal experience:

| Confirm and details | Cancellation |
| --- | --- |
| ![Visit confirmation and extracted details](docs/assets/shramii-demo-output.png) | ![Visit cancellation](docs/assets/shramii-demo-cancel.png) |

| Reschedule | FAQ answer |
| --- | --- |
| ![Reschedule and extracted details](docs/assets/shramii-demo-reschedule.png) | ![FAQ lookup](docs/assets/shramii-demo-faq.png) |

| Sample pricing | Urgent handoff |
| --- | --- |
| [Fictional sample amounts](data/knowledge/price-list.md) are for demonstration only; real repair quotes go to a team member. | Press Enter at the correction prompt, then report smoke or a burning smell at the details prompt to trigger the urgent handoff. |

### Persisted schedule evidence

`uv run shramii-demo --persist --show-schedule` returned 10 persisted bookings
for `2026-12-28` in the configured PostgreSQL database, across all three
technicians. The seed uses tomorrow's database-local date. Rerunning it moves
the known synthetic visit, slot, assignment, and wait-list fixtures to that
date while preserving their current visit and assignment statuses. For an
existing seed you want to inspect before reseeding, set `SHRAMII_SERVICE_DATE`
to its current date:

| Technician | Bookings | Example assignments |
| --- | ---: | --- |
| Tech One | 4 | `morning-1` Aarav; `afternoon-1` Kabir |
| Tech Two | 3 | `morning-1` Diya; `afternoon-1` Vihaan |
| Tech Three | 3 | `morning-1` Mira; `afternoon-1` Anaya |

The schedule query is read-only. The names and visits are synthetic demo records.
See [current test and trace evidence](docs/demo-evidence.md) for automated
results, configured backend checks, and the real synthetic Gemini trace.

## Architecture

```mermaid
flowchart LR
    C[Calling agent] --> D[Detail agent]
    C --> F[FAQ agent]
    D --> S[Schedule planner]
    S --> P[(PostgreSQL)]
    C --> M[(MongoDB events)]
    D --> M
    S --> M
    C -. urgent, unsafe, or unclear .-> H[Human follow-up]
    D -. urgent, unsafe, or unclear .-> H
    F -. unsupported answer .-> H
```

| Area | Responsibility |
| --- | --- |
| `agents/` | Calling state machine, detail validation, FAQ answers, and schedule planning |
| `graph/workflow.py` | LangGraph routing and agent handoffs |
| `domain/` | Pydantic contracts, statuses, and decisions |
| `knowledge/` and `data/knowledge/` | Local FAQ and price retrieval with safe fallback |
| `persistence/` | PostgreSQL and MongoDB repositories, schemas, and workflow persistence |
| `safety.py` | Urgency, opt-out, unsafe-input checks, and PII redaction |
| `docs/` | Architecture, workflow, data contracts, integration design, and evidence |

PostgreSQL owns structured booking state: visits, call responses, slots, assignments, and waiting-list status. Constraints prevent duplicate active bookings. MongoDB stores versioned interaction events and flexible agent payloads. There is no distributed transaction across the databases; persistence failures are surfaced and stable event IDs support retries.

## Database setup

Persistence needs reachable PostgreSQL and MongoDB databases. Configure `POSTGRES_DSN`, `MONGODB_URI`, and `MONGODB_DATABASE` in `.env`. For a fresh demo database, load the schemas and seed data:

```sh
set -a
source .env
set +a

psql "$POSTGRES_DSN" -f src/shramii_voice_agent/persistence/schema/postgres.sql
psql "$POSTGRES_DSN" -f src/shramii_voice_agent/persistence/schema/demo_seed.sql
mongosh "$MONGODB_URI" src/shramii_voice_agent/persistence/schema/mongo.js
```

The MongoDB URI should target the same database named by `MONGODB_DATABASE`. Apply the seed only to a database intended for this demo. Running `--batch-demo` changes waiting-list entries to booked when they receive assignments.

The persistence factory checks both databases at startup and closes the PostgreSQL pool if MongoDB setup or connection fails. The application will not start in `--persist` mode when either configured database is unavailable.

## Configuration

Copy `.env.example` to `.env`. Keep `.env` local and never commit credentials.

| Variable | Purpose | Required for |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini API credential | Live detail extraction, FAQ embeddings, and grounded FAQ answer synthesis |
| `SHRAMII_GEMINI_MODEL` | Gemini model name (default: `gemini-2.5-flash`) | Gemini features |
| `POSTGRES_DSN` | PostgreSQL connection string | Any `--persist` command |
| `SHRAMII_SERVICE_DATE` | Demo service date in `YYYY-MM-DD` format; defaults to tomorrow (the seed uses the database local date) | Persistent schedule, batch, and inspection commands |
| `MONGODB_URI` | MongoDB connection string | Any `--persist` command |
| `MONGODB_DATABASE` | MongoDB database name | Any `--persist` command |
| `LANGSMITH_TRACING` | Enables LangSmith tracing (`true`/`false`) | Tracing only |
| `LANGSMITH_API_KEY` | LangSmith API credential | Tracing only |
| `LANGSMITH_PROJECT` | LangSmith project name | Tracing only |
| `LANGSMITH_ENDPOINT` | LangSmith API endpoint for your region | Tracing only when using a non-default region |

Tracing is disabled in `.env.example`. Use synthetic inputs when tracing is enabled; do not send real customer data without an approved privacy and retention policy. If LangSmith cannot be reached, the workflow can still run, but traces may not upload.

## Tests and evidence

Run the automated suite and deterministic scenario runner:

```sh
uv run pytest -q
uv run python scripts/run_scenarios.py
```

Database schema integration checks need disposable test databases. They create and remove a temporary PostgreSQL schema and MongoDB database. See [Testing](docs/testing.md) before setting `SHRAMII_TEST_POSTGRES_DSN`, `SHRAMII_TEST_MONGODB_URI`, and `SHRAMII_TEST_MONGODB_DATABASE`.

The project includes a fake chat-model test for Gemini structured-output handling and a GitHub Actions workflow that starts disposable PostgreSQL and MongoDB services. See [assignment evidence](docs/assignment-evidence.md) for recorded LangSmith traces and [the demo recording guide](docs/demo-recording-guide.md) for the three-minute video plan.

## More documentation

- [System architecture](docs/architecture.md)
- [Workflow graph](docs/workflow-graph.md)
- [Data contracts and persistence](docs/data-contracts.md)
- [Scheduling rules](docs/scheduling.md)
- [Integration design](docs/booking-platform-integration.md)
- [Testing instructions](docs/testing.md)
- [Project rules](rules.md)

The booking-platform document describes a proposed integration boundary; it is not a live vendor integration. The price list contains synthetic sample amounts only to demonstrate retrieval; they are not verified prices or customer quotes, and actual costs require human confirmation.
