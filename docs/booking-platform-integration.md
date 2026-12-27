# Booking Platform Integration Design

This is a proposed boundary for a future booking-platform adapter. No vendor
API or webhook is connected by this prototype. Replace the illustrative routes
and fields below with the selected platform's documented contract.

```mermaid
flowchart LR
    BP[Booking platform] -->|signed visit.updated webhook| WH[Webhook adapter]
    WH -->|validate, deduplicate, normalize| PG[(PostgreSQL)]
    UI[Text/voice channel] --> WF[LangGraph workflow]
    WF -->|read visit and slot snapshot| PG
    WF -->|persist outcomes and assignment| PG
    WF -->|transcript, extraction, decisions| MG[(MongoDB)]
    WF -->|approved change request| API[Booking API adapter]
    API -->|confirm / reschedule / cancel| BP
    BP -->|result webhook| WH
    WF -->|uncertain or failed action| HQ[Human handoff queue]
```

## Request and event flow

1. The webhook adapter verifies the platform signature, timestamp, and event
   identifier before parsing any customer data. It rejects malformed events
   and stores the provider event ID in an idempotency record before applying
   changes.
2. The adapter maps provider customer, visit, technician, and slot identifiers
   to internal UUIDs. It upserts the normalized visit and slot state in
   PostgreSQL. The current prototype schema uses local UUIDs; a production
   adapter should add provider IDs and a `webhook_receipts` table with a unique
   `(provider, event_id)` key.
3. The workflow reads the visit and current service-slot snapshot from
   PostgreSQL. It validates customer input and returns a proposed change. A
   model-generated preference is never treated as availability or customer
   approval.
4. For a customer-approved booking change, the API adapter sends a request with
   a stable idempotency key derived from the internal interaction and action
   ID. It records the provider response and waits for the corresponding
   webhook or a provider status read before treating the external booking as
   confirmed.
5. Transcript text, extracted fields, decisions, and handoff reasons are saved
   to MongoDB. Relational outcomes and assignments are saved in PostgreSQL.
   The stores do not share a transaction; an adapter must expose partial
   completion and support idempotent retry.

## Example webhook contract

The payload below is illustrative. The adapter must validate it against the
chosen provider's actual contract and verify the signature from the HTTP
headers before trusting any field.

```json
{
  "id": "evt_demo_01JEXAMPLE7M2K9",
  "type": "visit.updated",
  "occurred_at": "2026-12-27T08:30:00Z",
  "data": {
    "visit": {
      "id": "provider_visit_84721",
      "customer_id": "provider_customer_194",
      "service_date": "2026-12-28",
      "status": "confirmed",
      "appliance_type": "refrigerator",
      "technician_id": "provider_technician_08",
      "slot": {
        "id": "provider_slot_20261228_morning_1",
        "code": "morning-1",
        "starts_at": "09:00:00",
        "ends_at": "10:00:00",
        "timezone": "Asia/Kolkata"
      }
    }
  }
}
```

Store a receipt before applying the update. A duplicate `(provider, event_id)`
means the delivery was already accepted; acknowledge it without applying the
event twice. Do not put the raw webhook body or customer transcript in this
receipt table.

```sql
CREATE TABLE webhook_receipts (
    receipt_id UUID PRIMARY KEY,
    provider TEXT NOT NULL CHECK (length(btrim(provider)) > 0),
    event_id TEXT NOT NULL CHECK (length(btrim(event_id)) > 0),
    event_type TEXT NOT NULL CHECK (length(btrim(event_type)) > 0),
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ,
    processing_status TEXT NOT NULL DEFAULT 'received'
        CHECK (processing_status IN (
            'received', 'processing', 'processed', 'retryable_error', 'rejected'
        )),
    payload_sha256 CHAR(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    safe_error_code TEXT,
    UNIQUE (provider, event_id),
    CHECK (processing_status <> 'processed' OR processed_at IS NOT NULL)
);
```

## Data mapping

| External information | Internal storage | Rule |
| --- | --- | --- |
| Customer identity and stop-contact flag | `customers` | Store the provider customer ID in a production mapping column; `do_not_call` blocks future automation. |
| Appointment date, status, appliance | `visits` | Provider update is authoritative for external changes; preserve internal UUID. |
| Technician and availability | `technicians`, `service_slots` | Refresh the complete relevant date snapshot before planning. |
| Customer response and attempt | `call_responses` | Record all outcomes, including no answer, invalid input, and opt-out. |
| Final appointment assignment | `schedule_assignments` | Insert only after checking provider confirmation; uniqueness constraints prevent local double booking. |
| Transcript, extraction, decision, handoff | MongoDB `interaction_events` | Keep flexible event payloads out of booking tables; retain schema version and stable event ID. |
| Provider webhook delivery | Future `webhook_receipts` table | Store provider, event ID, received time, processing state, and safe error code. |

## Failure handling

- **Invalid signature or replay:** reject before processing; do not update a
  visit. Log a redacted security event without transcript content.
- **Duplicate webhook:** return a successful acknowledgement after finding the
  unique provider event ID; do not apply the update twice.
- **Unknown customer or visit:** quarantine the event for reconciliation and
  return the provider's documented retry response only when the failure is
  transient.
- **Stale availability or booking conflict:** reject the proposed assignment,
  refresh platform state, and offer only slots confirmed open in the refreshed
  snapshot. Otherwise create a human handoff.
- **Timeout after booking request:** query the provider by idempotency key or
  external action ID before retrying. Never send a second non-idempotent create
  request because the first response was lost.
- **Database or MongoDB outage:** surface a retryable failure and keep a durable
  request/event identifier. Do not tell the customer a change is complete until
  the required persistence and provider confirmation have succeeded.
- **Partial PostgreSQL/MongoDB write:** retry with stable call-attempt and event
  IDs; reconcile any relational assignment against the provider booking state.
  A production deployment should add a transactional outbox in PostgreSQL so
  event delivery can resume after process failure.

## Security and rollout

Use TLS, least-privilege service accounts, signature verification, secret
rotation, and redaction in logs. Keep raw transcripts under an explicit
retention policy. Start with sandbox credentials and read-only schedule sync,
then test duplicate delivery, stale updates, timeouts, and slot conflicts
before enabling customer-approved writes. Keep a human queue available during
every rollout stage.
