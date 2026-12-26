# Scheduling Decision Agent

## Scope

`agents/scheduling.py` builds a plan for one service date. It handles confirmed
visit requests before eligible wait-list requests, returns a typed decision for
each request, and does not write to PostgreSQL or MongoDB. The caller supplies
the current slot and active-assignment snapshot; persistence remains a separate
transaction boundary.

## Rules

- Urgent cases and requests with uncertain details are handed to a person before
  scheduling.
- A confirmed visit is assigned only to its requested slot code. If that code
  is full or unavailable, the planner returns currently available slot codes
  for customer follow-up and does not silently choose a substitute.
- An eligible wait-list entry is assigned to the earliest known open slot.
  Entries are ordered by lower numeric priority first, then stable entry ID.
- Existing active bookings are retained on retries, preventing duplicate
  assignment records.
- Occupied service-slot IDs and overlapping time windows for the same
  technician are excluded, even if two overlapping slots have different codes.
- Missing capacity yields a typed `slot_unavailable` human handoff. The planner
  never claims that an uncommitted assignment is persisted.

## Inputs and integration

Each request identifies a visit and service date. A non-null `waiting_entry_id`
marks an eligible wait-list request; `priority` applies only to those requests.
The planning batch must be for one date and cannot contain duplicate visit or
wait-list IDs. Supply a complete slot snapshot for that date so in-memory
overlap checks include every technician window. Database exclusion constraints
remain the final protection when the plan is committed.

The result includes a `DecisionRecord`, optional `ScheduleAssignmentRecord`,
and known alternatives. The graph should route handoffs and obtain customer
approval for alternatives before submitting a changed confirmed-visit slot.
