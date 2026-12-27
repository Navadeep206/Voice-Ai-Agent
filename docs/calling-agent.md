# Calling Agent

## Scope

`agents/calling.py` handles the deterministic visit-confirmation menu and
follow-up corrections. It does not call a phone provider, invoke an LLM, print
to the terminal, or write to a database. The graph will route its typed result;
the persistence adapters will store the response and transcript event.

## Menu behavior

The first prompt is:

> Press 1 to confirm your scheduled visit, 2 to cancel, 3 to reschedule.

The wording stays date-neutral so it remains accurate for any configured
service date.

| Input | Recorded outcome | Next step |
| --- | --- | --- |
| `1` | `confirmed` | Collect visit details |
| `2` | `cancelled` | End interaction |
| `3` | `reschedule_requested` | Collect reschedule details |
| no answer (`None`) | `no_answer` | End; visit is not confirmed |
| blank or unrecognized input | `invalid_input` | Repeat the menu once, then hand off |
| request to stop calls | `do_not_call` | End and return suppression intent |

Each handled turn gets a unique response ID, monotonically increasing attempt
number, and timezone-aware timestamp. The first invalid response receives an
explanation and the menu again. On the second invalid response, the agent
returns a human handoff reason instead of looping. `max_invalid_attempts` can
be configured per instance and must be at least one.

## Corrections and stop-contact

After `1` or `3`, the graph may pass a free-form follow-up to
`handle_follow_up_text`. A correction such as “Actually, I will not be home”
creates a later `reschedule_requested` response with no menu key. That later
record supersedes the earlier confirmation in workflow state while preserving
both records for audit. A spoken cancellation similarly records a later
`cancelled` outcome. Other non-empty notes leave the confirmation in place and
are returned for transcript logging. A blank follow-up is escalated as unclear.

Stop-contact phrases are checked before other intent handling, including after
a menu choice. The result exposes `suppress_future_calls=True`. When graph
persistence is configured, the PostgreSQL adapter records the do-not-call
outcome and updates the customer's suppression flag in the same transaction.
Without persistence, the result remains an intent and must not authorize a
later automated call.

## Integration and limits

`CallingAgentResult.response` is a validated `CallResponseRecord` for the
PostgreSQL boundary. `transcript_text` and the remaining result fields provide
the data needed for the MongoDB interaction event and graph routing. A failed
repository write must be surfaced by the persistence/workflow layer. The
current text rules are deterministic and intentionally small; speech
recognition, multilingual intent models, telephony, and provider connectivity
are outside the current prototype.
