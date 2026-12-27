# Phase 1: Scope and Acceptance Criteria

## Goal

Turn the assignment into a testable scope before choosing the implementation architecture. This document is the requirements baseline for later phases.

## Scope

Build a mock-data voice-agent workflow for a home appliance repair service with 10 visits scheduled for tomorrow, 3 technicians, and a waiting list of 4 customers. The default demo is a text simulation; it must not place real calls.

The system has three responsibilities:

1. A calling agent records the customer's choice and responds to confirm, cancel, reschedule, invalid input, and no answer.
2. A detail agent collects the appliance issue, address landmark, and preferred time, accepting English or Hindi text and returning structured JSON.
3. A decision agent prepares the technician schedule, fills available openings from the waiting list, and hands unclear or urgent cases to a human with a concise reason.

## Functional acceptance criteria

| ID | Requirement | Acceptance condition |
| --- | --- | --- |
| FR-01 | Use mock data | The demo runs without contacting real customers or requiring telephony. Seed data includes 10 visits, 3 technicians, and 4 waiting-list customers. |
| FR-02 | Calling choices | The simulation presents a confirmation menu for the configured scheduled visit and returns a suitable response for each choice. |
| FR-03 | Persist call outcomes | Every attempted call is recorded, including confirmation, cancellation, reschedule request, no answer, invalid input, and do-not-call request. |
| FR-04 | Collect repair details | For confirmed or rescheduling customers, collect appliance problem, address landmark, and preferred time slot. |
| FR-05 | Support Hindi and English | Accept free-form Hindi or English text (or a transcript supplied by the simulation) and convert it to validated structured JSON. |
| FR-06 | Preserve uncertainty | Missing or ambiguous fields are represented as missing/uncertain; the system must not invent customer details. Unresolved cases go to a human with a reason. |
| FR-07 | Build a schedule | Produce tomorrow's technician schedule from confirmed visits and fill freed slots from eligible waiting-list customers. Record a one-line reason for each scheduling, handoff, or no-action decision. |
| FR-08 | Protect capacity | Never assign two visits to the same technician at the same time. A full or conflicting slot remains unbooked and is handled using known availability or sent for human follow-up. |
| FR-09 | RAG answer boundary | Answer customer questions only from the project FAQ and price list. If those sources do not contain the answer, say it is not available and create a human handoff. |
| FR-10 | Graph orchestration | Connect the calling, detail, and decision responsibilities using LangGraph state, conditional routing, and a human handoff path. |
| FR-11 | LangChain use | Use LangChain for model calls, prompts, and structured output parsing/validation. |
| FR-12 | Trace runs | Instrument the workflow with LangSmith and provide one successful and one failed trace. |
| FR-13 | PostgreSQL records | Store customers, visits, technicians, waiting-list entries, call responses, and final schedule. Include schema and a query that lists tomorrow's schedule by technician. |
| FR-14 | MongoDB records | Store call transcripts, extracted JSON, and agent decision logs. Include one example saved document and a query that finds human-handoff cases. |
| FR-15 | Explain data choices | README explains why relational booking/schedule data is in PostgreSQL and flexible transcript/agent records are in MongoDB. |
| FR-16 | Integration design | Provide a one-page design showing booking-platform APIs, webhooks, database tables, and failure handling. |
| FR-17 | Training examples | Include 10 JSONL examples mapping Hindi or English customer replies to the structured detail format. No model training is required. |

## Required scenario acceptance matrix

| # | Customer behavior | Expected observable result |
| --- | --- | --- |
| 1 | Presses `7` | Record the invalid key, explain the available choices, and allow a bounded retry. If still invalid, leave the visit unconfirmed and make the outcome visible for follow-up. |
| 2 | Does not answer | Save a `no_answer` call outcome. Do not mark the visit confirmed or fabricate a transcript. |
| 3 | Presses `1`, then says “Actually, I will not be home” | The later statement overrides the initial confirmation. Do not leave the visit confirmed; ask for a reschedule preference or mark it for follow-up if no usable preference is provided. |
| 4 | Says “Come sometime after lunch, maybe” | Extract the possible afternoon preference as uncertain, do not book an exact slot, and ask for clarification or hand it to a human. |
| 5 | Asks for a slot that is already full | Reject the conflicting booking, preserve the existing schedule, and offer only a slot known to be available; otherwise hand off for follow-up. |
| 6 | Reports a burning smell | Mark the case urgent and route it to a human with the reason recorded. Do not treat it as an ordinary scheduling request. |
| 7 | Asks for the actual repair quote when the price list contains assignment-only sample amounts | Clearly label any sample range as illustrative and route the request for a verified quote to a human. Do not present sample amounts as a real price. |
| 8 | Says “Do not call me again” | Record the request and suppress future automated calls for that customer. Preserve the outcome in the audit trail. |

## Data and consistency requirements

- Configure the demo service date with `SHRAMII_SERVICE_DATE` in `YYYY-MM-DD` format. If unset, use tomorrow; the demo seed uses the database local date plus one day.
- Keep customer identity, visit status, technician assignment, and slot capacity consistent across agent decisions and database writes.
- Persist the customer input, normalized/extracted fields, final decision, and handoff reason in a way that can be inspected in the demo.
- Make repeat processing safe: retrying an operation must not create duplicate visits or double-book a technician slot.
- Keep credentials and personal secrets out of source control and traces.

## Submission checklist

- [ ] Repository with source code and README setup steps
- [ ] Three-minute demo video
- [ ] One successful and one failed LangSmith trace
- [ ] Agent flow diagram
- [ ] One-page integration design
- [ ] Results for all eight scenarios
- [ ] Ten JSONL detail-extraction examples
- [ ] PostgreSQL schema and schedule-by-technician query
- [ ] MongoDB example document and human-handoff query
- [ ] README rationale for PostgreSQL and MongoDB data placement

## Assumptions for this project

- Text simulation is the primary demo path; actual phone service is optional and out of scope unless later requested.
- Speech input can be represented by a transcript in the simulation; the detail agent's language and extraction behavior remains in scope.
- The human handoff is demonstrated as a persisted, inspectable queue/log entry; connecting to a real support team is outside this assignment.
- Slot availability comes from the mock schedule. The system must not promise an alternative whose capacity has not been checked.
- A customer's later correction takes precedence over an earlier button response.

## Phase 1 exit criteria

- Every assignment requirement is represented above.
- Each of the eight required scenarios has an observable expected result.
- Database and submission evidence requirements are explicit.
- Ambiguities used as implementation assumptions are recorded instead of being silently decided later.
