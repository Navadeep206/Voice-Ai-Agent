# Assignment Scenario Results

Run the deterministic graph scenarios from the repository root:

```sh
python scripts/run_scenarios.py
```

The script runs each case through `build_voice_graph` with fixed synthetic IDs,
local knowledge, and a deterministic fake detail extractor. It does not contact
customers or require database services. It checks graph routing and each result
contract, then prints this summary:

| # | Customer behavior | Result |
|---:|---|---|
| 1 | Presses `7` twice | Both invalid attempts are recorded; the bounded retry ends in human follow-up. |
| 2 | Does not answer | `no_answer` is recorded; the visit stays unconfirmed and no transcript is fabricated. |
| 3 | Presses `1`, then says “Actually, I will not be home” | The later response becomes `reschedule_requested` and supersedes confirmation. |
| 4 | Says “Come sometime after lunch, maybe” | The preference stays uncertain and the detail agent asks which exact slot is preferred. |
| 5 | Requests an already full slot | The existing booking is preserved; only the known open `afternoon-1` slot is offered for customer approval. |
| 6 | Reports a burning smell | The detail agent creates an urgent human handoff before ordinary extraction or scheduling. |
| 7 | Asks for a repair price | The local list returns a clearly labeled illustrative range and routes the request for a verified quote to a human. |
| 8 | Says “Do not call me again” | The calling agent returns a `do_not_call` outcome and suppression intent; the PostgreSQL adapter persists the outcome and customer suppression when configured. |

## Live Gemini validation

Run the scenarios with real Gemini detail extraction, embedding-based vector
retrieval, and FAQ answer synthesis:

```sh
uv run python scripts/run_scenarios.py --live-gemini
```

This mode repeats the eight business scenarios, uses Gemini on the ambiguous
detail case and supported FAQ query, then runs an additional full
`call_menu → details → schedule` path with a real Gemini extraction. It asserts
that Gemini document/query embeddings and answer synthesis succeeded; an API
failure ends the command with a clear error rather than counting as a pass.
Only synthetic inputs are sent and no databases are written. Model request
traces appear in LangSmith when tracing is enabled. The persistent batch demo
uses a deterministic extractor by default so database scheduling results
remain repeatable. For a live-model database demonstration, run:

```sh
uv run shramii-demo --persist --batch-demo --live-gemini
```

This replaces the batch detail extractor with Gemini and persists the run, so
use a demo database and service date. The command exits unsuccessfully when
Gemini cannot produce schedulable details; a deterministic fallback is not
counted as a live-model pass. PostgreSQL and MongoDB behavior requires the
schemas and services described in [the database setup](data-contracts.md);
external telephony and a booking platform are not part of this demo.
