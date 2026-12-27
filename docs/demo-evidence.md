# Demo verification evidence

Verified on 2026-12-27 with synthetic customer and visit details.

## Automated checks

- `uv run pytest -q`: 73 passed, 2 skipped. The skipped checks require disposable PostgreSQL and MongoDB test resources; they are not run against application databases.
- `uv run python scripts/run_scenarios.py`: all 8 assignment scenarios completed.
- GitHub Actions on commit [`744eb8d`](https://github.com/Navadeep206/Voice-Ai-Agent/actions/runs/52066170624) passed. CI provisions disposable PostgreSQL and MongoDB services, so both live schema integration tests ran there.

## Configured database connectivity

The read-only commands `uv run shramii-demo --persist --show-schedule` and
`uv run shramii-demo --persist --show-handoffs` completed successfully. Both
repositories connected and verified their required schemas. The current
historical seeded date, `2027-01-05`, returned 10 bookings across three
technicians at the time of that check. The checked-in seed now rolls its known
synthetic fixtures to tomorrow when rerun, and the CLI defaults to that date.
Use `SHRAMII_SERVICE_DATE=2027-01-05` to inspect the historical snapshot if it
is still present in the configured database.

## Gemini and LangSmith

The real Gemini-backed trace completed the `call_menu → details → schedule`
path with synthetic input. The second trace records the expected unsupported
workflow-operation failure. The trace script now attaches PostgreSQL and
MongoDB persistence when all three database variables are configured; the
saved links below predate that database-backed option.

- [Successful call, details, and schedule trace](https://aws.smith.langchain.com/o/f62217e3-a17a-41ae-9d3d-0491d95d4377/projects/p/e5413605-75e1-46b8-a760-6a5fb9619021/trace/0fdca603-e9b5-4dea-9499-5239980d3958/run/0fdca603-e9b5-4dea-9499-5239980d3958)
- [Expected routing failure trace](https://aws.smith.langchain.com/o/f62217e3-a17a-41ae-9d3d-0491d95d4377/projects/p/e5413605-75e1-46b8-a760-6a5fb9619021/trace/9a23e1bd-819a-4ecd-a315-7361c231d6eb/run/9a23e1bd-819a-4ecd-a315-7361c231d6eb)

These links require access to the configured LangSmith workspace.
