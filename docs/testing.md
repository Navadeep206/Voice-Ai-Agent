# Testing

Use the same Python environment locally and in CI:

```sh
uv sync --extra test
uv run pytest -q
uv run python scripts/run_scenarios.py
```

For one real, synthetic-input Gemini and LangSmith trace, configure the local
Gemini and LangSmith credentials, then run:

```sh
uv run python scripts/create_langsmith_traces.py
```

The script prints the successful `call_menu → details → schedule` trace URL
and an expected routing-failure trace URL. Without database settings, the
successful workflow uses an in-memory schedule. When `POSTGRES_DSN`,
`MONGODB_URI`, and `MONGODB_DATABASE` are all configured, it also persists the
call response, extracted details, and scheduling decision. That mode uses the
synthetic first visit from `demo_seed.sql` for `SHRAMII_SERVICE_DATE` (tomorrow
by default); seed that date before running it. The most recent verified links
are recorded in [`demo-evidence.md`](demo-evidence.md).

The unit suite needs no credentials. CI also runs the database bootstrap tests
against disposable PostgreSQL and MongoDB services. The PostgreSQL test creates
and removes an isolated schema. The MongoDB test executes `mongo.js`, verifies
its indexes, then drops the test database.

To run database checks locally, use disposable databases whose names contain
`test`; never point these variables at application databases. MongoDB may run
locally with `mongosh` installed or in a Docker container named
`shramii-mongo`:

```sh
export SHRAMII_TEST_POSTGRES_DSN='postgresql://.../shramii_test'
export SHRAMII_TEST_MONGODB_URI='mongodb://...'
export SHRAMII_TEST_MONGODB_DATABASE='shramii_test'
uv run pytest -q tests/test_database_schema_integration.py
```

For Docker-hosted MongoDB, set `SHRAMII_MONGOSH_DOCKER_CONTAINER=shramii-mongo`.
The database tests intentionally clean up their temporary schema/database.
