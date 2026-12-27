# Assignment Scenario Results

Run the deterministic agent-level scenarios from the repository root:

```sh
python scripts/run_scenarios.py
```

The script uses fixed synthetic IDs and local knowledge documents. It does not
contact customers or require database services. It checks each result's
observable agent contract, then prints this summary:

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

The scenario runner intentionally calls agent contracts directly so its eight
cases stay deterministic and do not depend on external services. It is not the
end-to-end graph check: `tests/test_workflow.py` exercises graph routing, and
`shramii-demo --persist --batch-demo` runs the persistent call → details →
schedule path. PostgreSQL and MongoDB live behavior requires the schemas and
services described in [the database setup](data-contracts.md); external
telephony and a booking platform are not part of this demo.
