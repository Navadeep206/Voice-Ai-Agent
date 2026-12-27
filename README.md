# Shramii Voice AI Agent

A modular Python prototype for confirming appliance repair visits, collecting
repair details, answering supported FAQs, and assigning technician slots. The
workflow is built from small agent modules and typed Pydantic contracts. It
uses synthetic data only; it does not place phone calls or connect to a
booking-platform API.

## Architecture

- `agents/` contains the calling, detail extraction, FAQ, and scheduling logic.
- `graph/workflow.py` routes typed results through LangGraph. Database access
  is an optional injected persistence boundary.
- `domain/` owns validated inputs, outputs, statuses, and decision reasons.
- `persistence/` contains PostgreSQL and MongoDB adapters and their schemas.
- `data/knowledge/` holds the local FAQ and price list used by retrieval.
- `docs/` explains agent behavior, data rules, and workflow routing.

PostgreSQL stores customers, visits, call responses, wait-list entries, service
slots, and schedule assignments. Its foreign keys and unique indexes protect
visit/date integrity and prevent two active bookings from using the same slot.
MongoDB stores flexible interaction events such as transcripts, extracted
details, and handoff decisions. Keeping those event documents separate avoids
making the relational booking tables carry evolving conversation payloads.
PostgreSQL uses a bounded per-process connection pool. Schedule assignments
and status changes are persisted in batched statements, and schedule audit
events are inserted as one MongoDB bulk write.
See [the data contracts and database design](docs/data-contracts.md).

## Local setup

Requires Python 3.11 or newer. From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
cp .env.example .env
```

The package dependencies include the Gemini integration and database drivers.
The current agent modules can run without database credentials when no
persistence sink is provided. To use Gemini detail extraction, add a valid
`GEMINI_API_KEY` to the local environment. Keep real credentials out of Git.

## Database setup

To enable persistence, start PostgreSQL and MongoDB locally or use compatible
hosted instances. Set `POSTGRES_DSN`, `MONGODB_URI`, and `MONGODB_DATABASE` in
your environment. Apply the PostgreSQL schema to an empty database and run the
MongoDB setup script in `mongosh`:

```sh
psql "$POSTGRES_DSN" -f src/shramii_voice_agent/persistence/schema/postgres.sql
psql "$POSTGRES_DSN" -f src/shramii_voice_agent/persistence/schema/demo_seed.sql
mongosh "$MONGODB_URI" src/shramii_voice_agent/persistence/schema/mongo.js
```

The MongoDB URI should name the same database as `MONGODB_DATABASE`; the
example URI targets `/shramii`, matching the configured database. For hosted
MongoDB, include the intended database in the URI path as well.

The synthetic PostgreSQL seed is repeatable and creates 10 customers and
visits, 3 technicians, 12 service slots, 6 existing bookings, and 4 waiting
list entries for 2027-01-05. These fixed records make scheduling examples
deterministic; edit the date consistently if you choose a different demo day.
The batch demo consumes eligible waiting-list entries by booking open slots,
so rerunning it will retain those bookings rather than recreate the wait list.

The adapter factory validates the settings and checks both databases during
startup:

```python
from shramii_voice_agent.persistence import create_workflow_persistence

persistence = create_workflow_persistence()
```

Pass `persistence` into `WorkflowServices(..., persistence=persistence)` when
building a graph, then call `persistence.close()` during application shutdown.
The factory intentionally fails if a database is unavailable or the MongoDB
schema collection has not been created. PostgreSQL and MongoDB do not share a
distributed transaction; persistence errors are surfaced to the caller and
the adapters use stable IDs for safe retries.

## Run the text simulation

After installing the package, start an interaction with:

```sh
shramii-demo
```

The CLI presents the visit menu, answers FAQ questions from the local
knowledge files, and routes call responses through LangGraph. For confirm and
reschedule paths it can collect repair details, ask up to two clarification
questions, then schedule only when the detail agent returns a complete result.
Add a Gemini API key to enable transcript detail extraction; without it, the
detail agent records a safe handoff instead of inventing fields. To persist an
interactive result, apply the database schemas and demo seed first, configure
the database environment variables, then run `shramii-demo --persist`. The CLI
checks the PostgreSQL do-not-call flag before starting.

Run the complete seeded batch path with:

```sh
shramii-demo --persist --batch-demo
```

This uses one synthetic call and detail extraction to enter the full
`call_menu -> details -> schedule` graph, loading all 10 seeded visits, their
6 existing bookings, and 4 eligible waiting-list entries. The batch extractor
is deterministic and does not call Gemini. It writes the resulting decisions
and any wait-list assignments to PostgreSQL and MongoDB. The optional
`scripts/create_langsmith_traces.py` script runs a real Gemini detail extraction
through the `call_menu -> details -> schedule` graph and creates a second
expected routing-failure trace. It requires valid Gemini and LangSmith keys and
tracing enabled. Set `LANGSMITH_ENDPOINT` to match your LangSmith web app's
region (for example, `https://aws.api.smith.langchain.com` for
`aws.smith.langchain.com`). The script prints direct trace URLs for assignment
evidence.

Inspect the persisted technician schedule or recent human handoffs with:

```sh
shramii-demo --persist --show-schedule
shramii-demo --persist --show-handoffs
```

The assignment does not provide verified repair amounts. The price source
therefore keeps pricing questions in a human handoff; adding sample numbers
would present unsupported prices as facts. When a Gemini API key is configured,
FAQ retrieval uses cached Gemini embeddings for semantic ranking and falls back
to local synonym-aware retrieval if embedding calls fail. The demo should use
synthetic questions because those queries are sent to Gemini for embeddings.

Run the deterministic assignment scenarios, without database or API
credentials, with `python scripts/run_scenarios.py`. See the
[scenario results](docs/scenario-results.md) for the expected outcomes and
their verification boundary.

Install the project and test dependencies reproducibly with `uv sync --extra
test`, then run the agent, graph, CLI composition, and persistence boundary
tests with `uv run pytest -q`. GitHub Actions runs this suite and executes the
database schema checks against disposable PostgreSQL and MongoDB services.

The suite also includes a fake `BaseChatModel` test for structured extraction.
Disposable database bootstrap checks for `postgres.sql`, `demo_seed.sql`, and
`mongo.js` are documented in [docs/testing.md](docs/testing.md).
Recorded LangSmith links and a three-minute recording plan are in
[assignment evidence](docs/assignment-evidence.md) and the
[demo recording guide](docs/demo-recording-guide.md).

## Configuration

Copy `.env.example` to `.env` and provide only the credentials for integrations
you are using. The CLI and database/model config loaders read `.env` without
overriding environment variables already set by your shell or process manager.
The LangSmith example is disabled by default. Do not send real customer
transcripts to tracing without an approved privacy and retention policy.

## Design notes

The implementation rules are in [`rules.md`](rules.md). The assignment
requirements and phase work are recorded under [`docs/`](docs/). The proposed
booking-platform boundary is described in the
[integration design](docs/booking-platform-integration.md); it is not a live
vendor integration.
