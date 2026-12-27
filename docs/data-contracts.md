# Data Contracts and Database Persistence

## Goal

Define the values agents exchange and the database rules that protect call history and technician capacity. The contracts use Pydantic 2; SQL and MongoDB scripts define the persistence boundaries, and Python repositories write workflow results through those boundaries.

## Shared identifiers and date rules

- Application IDs are UUIDs generated once and reused in PostgreSQL and MongoDB.
- A service date is a local calendar date. `SHRAMII_SERVICE_DATE` selects the demo service date; without it, the CLI uses tomorrow and the demo seed uses the database local date plus one day.
- Event timestamps must include a timezone. Slot start and end times are local service times attached to a service date; each slot must start before it ends.
- Customer names and contact references in the seed data are mock values only. The demo does not need real phone numbers.

## Python contracts

`src/shramii_voice_agent/domain/enums.py` owns stable persisted status values. `domain/models.py` owns validated records used at agent and persistence boundaries:

| Contract | Purpose | Important invariant |
| --- | --- | --- |
| `CustomerRecord` | Customer state | `do_not_call` is persisted and checked before future automated calls. |
| `VisitRecord` | Repair visit and service date | Status is one of the defined visit states. |
| `TechnicianRecord` and `ServiceSlotRecord` | Technician identity and a dated service window | Slot start must precede slot end. |
| `WaitingListEntryRecord` | Customer waiting for a freed slot | Priority cannot be negative; status is explicit. |
| `CallResponseRecord` | One attempted call response | A selected menu key must match its outcome; a later spoken correction can change the outcome with no selected menu key. No-answer and invalid-input outcomes have no selected menu option. |
| `ExtractedVisitDetails` | Detail agent JSON | Blank/missing fields must appear in `uncertain_fields`; confidence is between 0 and 1. |
| `DecisionRecord` | Scheduler/handoff decision | Every decision has a one-line reason; urgent decisions must hand off to a human. |
| `ScheduleAssignmentRecord` | A visit assigned to one dated technician slot | Active assignment uniqueness is enforced by PostgreSQL. |
| `InteractionEventRecord` | MongoDB audit event | Has a stable event ID, interaction ID, version, and timezone-aware timestamp; event type requires its matching payload. |

Unknown model fields are rejected so an unexpected model response cannot silently become part of the stored contract. Raw customer wording is kept in the MongoDB event; PostgreSQL stores the outcome and selected menu option needed for booking and reporting.

Example detail extraction contract:

```json
{
  "language": "hi",
  "appliance_problem": "फ्रिज ठंडा नहीं कर रहा है",
  "address_landmark": null,
  "preferred_slot_code": "afternoon",
  "confidence": 0.81,
  "uncertain_fields": ["address_landmark"]
}
```

The preferred slot is only a customer preference at this boundary. A later scheduling decision must check actual capacity before assigning it.

## PostgreSQL source of truth

`src/shramii_voice_agent/persistence/schema/postgres.sql` creates:

- `customers`: mock identity and do-not-call state.
- `technicians`: the technician roster.
- `visits`: customer, service date, and visit status.
- `waiting_list_entries`: queue membership, priority, and offer status.
- `service_slots`: technician-owned dated slot windows.
- `call_responses`: one row per attempt, including no answer and invalid input.
- `schedule_assignments`: assignment history with booked/cancelled status.

`persistence/postgres.py` writes call responses idempotently, synchronizes
confirmed/cancelled/reschedule visit status, releases active assignments when
a customer cancels or asks to reschedule, persists new schedule assignments
inside a transaction, and exposes the schedule-by-technician query. A duplicate
call-attempt retry verifies the original payload and skips state transitions,
so replaying an older attempt cannot undo a later outcome. The database's
foreign keys and partial unique indexes remain the final guard against unknown
visits, customer/visit mismatches, date mismatches, duplicate active bookings,
and slot conflicts. Schedule audit IDs use the visit and assigned slot, so a
retry after a partial PostgreSQL/MongoDB write remains idempotent even when the
planner reports that it retained an existing assignment.
`persistence/workflow.py` calls this adapter from graph nodes when the optional
persistence service is configured.

Two partial unique indexes protect active bookings: one active visit per technician slot and one active slot per visit. Cancelled rows remain as history and release the slot. `call_responses` also has a unique `(interaction_id, attempt_number)` key so retrying the same recorded attempt cannot create a duplicate row.

List the configured service date’s active schedule by technician, passing the configured service date as `$1`:

```sql
SELECT
    t.technician_id,
    t.display_name AS technician,
    s.service_date,
    s.slot_code,
    s.starts_at,
    s.ends_at,
    v.visit_id,
    c.display_name AS customer,
    v.appliance_type
FROM schedule_assignments AS a
JOIN service_slots AS s ON s.service_slot_id = a.service_slot_id
JOIN technicians AS t ON t.technician_id = s.technician_id
JOIN visits AS v ON v.visit_id = a.visit_id
JOIN customers AS c ON c.customer_id = v.customer_id
WHERE a.service_date = $1
  AND a.status = 'booked'
ORDER BY t.display_name, s.starts_at;
```

The `service_slots` exclusion constraint rejects overlapping windows for the same technician and service date. Assignment uniqueness separately prevents two active visits from occupying the same catalogue slot. Adjacent windows such as 10:00–11:00 and 11:00–12:00 are allowed because the stored time range is half-open.

## MongoDB interaction events

`src/shramii_voice_agent/persistence/schema/mongo.js` creates an `interaction_events` collection with validation for the stable event envelope. Event payloads can contain the transcript, call outcome, extracted details, or decision record. The Python contract requires the matching payload for call-response, detail-extracted, agent-decision, and human-handoff event types. Each event has a UUID `event_id` unique index for idempotent persistence, and an interaction timeline index. The partial handoff index supports the required human-case lookup.

`persistence/mongodb.py` writes these validated events and exposes a sorted
handoff lookup. `persistence/factory.py` reads database settings from the
environment, checks both services at startup, and returns the workflow audit
sink. Configure `POSTGRES_DSN`, `MONGODB_URI`, and `MONGODB_DATABASE` after
applying the matching schema files.

Example MongoDB document:

```json
{
  "schema_version": 1,
  "event_id": "d345cead-a189-4fd5-bbe5-81b45c15173d",
  "interaction_id": "4567cc28-f777-488e-a560-49140b7c98dd",
  "customer_id": "2dbbeae6-3d43-4fa9-ae83-09e0e299b2c8",
  "visit_id": "0cfc45a2-b66b-48cf-8860-f4429c139ea8",
  "event_type": "human_handoff",
  "occurred_at": { "$date": "2026-12-26T10:00:00Z" },
  "transcript_text": "How much will the repair cost?",
  "language": "en",
  "extracted_details": null,
  "decision": {
    "action": "human_handoff",
    "handoff_required": true,
    "handoff_reason": "unknown_faq_answer",
    "reason": "The FAQ and price list do not contain this cost.",
    "urgency": "routine"
  }
}
```

Find cases sent to a human:

```javascript
db.interaction_events
  .find({ "decision.handoff_required": true })
  .sort({ occurred_at: -1 });
```

## Persistence boundary

PostgreSQL and MongoDB do not support one shared transaction here. Workflow
writes use stable idempotency keys so a failed run can be retried, but an
application should surface persistence errors and avoid reporting a durable
success until all required writes complete.

## Completion criteria

- Agent and persistence data shapes are explicit and validated.
- Every attempted call has a relational outcome record; full transcript text and flexible agent payloads live in MongoDB.
- PostgreSQL prevents duplicate active slot bookings and duplicate active assignment of a visit.
- The schema contains the required schedule query and MongoDB human-handoff query.
- Retry identifiers and do-not-call state have explicit storage locations.
