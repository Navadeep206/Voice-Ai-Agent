# Detail Agent

## Scope and boundary

`agents/details.py` receives a customer transcript and an injected
`StructuredDetailExtractor`. The extractor can later be backed by LangChain
structured output or a deterministic demo adapter. The detail agent owns
validation, uncertainty policy, urgency routing, and clarification messages.
It does not own model setup, persistence, graph transitions, or terminal I/O.

## Output behavior

The result carries the original transcript, a validated
`ExtractedVisitDetails` when extraction succeeded, and one explicit next step:

- `ready_for_decision` only when all three fields are present, marked certain,
  and confidence meets the configured threshold.
- `ask_clarification` when one or more fields are missing/uncertain or when
  confidence is low and clarification can address the uncertainty.
- `human_handoff` for urgent safety phrases, invalid extractor output, model
  failures, or low confidence with no specific uncertain field to ask about.

Missing values are always added to `uncertain_fields`; no default appliance
problem, address, or slot is invented. The current demo contract preserves the
preferred slot as a slot code. The decision/scheduling phase must validate that
code against actual availability before promising it.

## Failure and safety behavior

The transcript is capped at 5,000 characters to match the interaction event
contract. Empty input asks for all three required details without calling the
extractor. The assignment's burning-smell scenario and clear smoke/spark
phrases route to a human before ordinary scheduling. Extractor exceptions and
schema validation failures become a technical handoff with no fabricated
details. Every handoff includes a typed reason for graph and audit handling.

The module returns a handoff intent. When the graph is composed with the
optional persistence sink, the transcript, extracted payload when present, and
handoff reason are saved to MongoDB. A failed repository write is surfaced to
the caller; without persistence, the result is in-memory only.

## Example data

`data/examples/detail_extraction.jsonl` contains 10 synthetic English and Hindi
transcripts paired with the expected `ExtractedVisitDetails` shape. The file
includes complete, missing, and ambiguous preferences. It documents examples
for evaluation and prompt iteration; it is not a model-training dataset and
does not contain customer data.
