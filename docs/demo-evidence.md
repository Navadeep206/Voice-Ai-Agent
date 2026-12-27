# Demo verification evidence

Verified on 2026-12-27 with synthetic customer and visit details.

## Automated checks

- `uv run pytest -q`: 79 passed, 2 skipped. The skipped checks require disposable PostgreSQL and MongoDB test resources; they are not run against application databases.
- `uv run python scripts/run_scenarios.py`: all 8 graph-driven assignment scenarios completed with deterministic fake model output.
- GitHub Actions on commit [`744eb8d`](https://github.com/Navadeep206/Voice-Ai-Agent/actions/runs/52066170624) passed. CI provisions disposable PostgreSQL and MongoDB services, so both live schema integration tests ran there.

## Configured database connectivity

The seed was applied to the configured Neon PostgreSQL database. The default
read-only command `uv run shramii-demo --persist --show-schedule` returned 10
bookings for `2026-12-28` across all three technicians, including all four
wait-list bookings. The seed moved the existing synthetic bookings from the
prior date and retained their statuses.

## Gemini and LangSmith

The real Gemini-backed trace completed the `call_menu → details → schedule`
path with synthetic input and persisted the call, extracted details, and
scheduling decision to PostgreSQL and MongoDB. The second trace records the
expected unsupported workflow-operation failure.

- [Successful persisted call, details, and schedule trace](https://aws.smith.langchain.com/o/f62217e3-a17a-41ae-9d3d-0491d95d4377/projects/p/e5413605-75e1-46b8-a760-6a5fb9619021/trace/02d0baa3-c89c-4342-a5b2-231e3af89118/run/02d0baa3-c89c-4342-a5b2-231e3af89118)
- [Expected routing failure trace](https://aws.smith.langchain.com/o/f62217e3-a17a-41ae-9d3d-0491d95d4377/projects/p/e5413605-75e1-46b8-a760-6a5fb9619021/trace/1ca15fd9-84c0-4c33-a743-bb50b84b0f69/run/1ca15fd9-84c0-4c33-a743-bb50b84b0f69)

The three-minute demo video still needs to be recorded from the actual terminal
and LangSmith pages; the computer UI was locked during this run.

These links require access to the configured LangSmith workspace.
