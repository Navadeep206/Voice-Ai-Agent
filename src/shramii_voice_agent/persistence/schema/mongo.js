// Run in mongosh against the application's database. The envelope is stable;
// transcript, extraction, and decision payloads can evolve independently.
const uuidPattern = "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$";

db.createCollection("interaction_events", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["schema_version", "event_id", "interaction_id", "customer_id", "event_type", "occurred_at"],
      properties: {
        schema_version: {
          bsonType: "int",
          minimum: 1,
          description: "Version of the interaction event contract"
        },
        event_id: { bsonType: "string", pattern: uuidPattern },
        interaction_id: { bsonType: "string", pattern: uuidPattern },
        customer_id: { bsonType: "string", pattern: uuidPattern },
        visit_id: { bsonType: ["string", "null"], pattern: uuidPattern },
        event_type: {
          enum: ["call_response", "detail_extracted", "agent_decision", "faq_lookup", "human_handoff"]
        },
        occurred_at: { bsonType: "date" },
        transcript_text: { bsonType: ["string", "null"] },
        language: { enum: ["en", "hi", "unknown"] },
        call_outcome: {
          enum: ["confirmed", "cancelled", "reschedule_requested", "no_answer", "invalid_input", "do_not_call", "call_failed", null]
        },
        selected_option: { enum: ["1", "2", "3", null] },
        extracted_details: { bsonType: ["object", "null"] },
        decision: {
          bsonType: ["object", "null"],
          required: ["action", "handoff_required", "reason", "urgency"],
          properties: {
            action: { bsonType: "string" },
            handoff_required: { bsonType: "bool" },
            handoff_reason: { bsonType: ["string", "null"] },
            reason: { bsonType: "string" },
            urgency: { enum: ["routine", "urgent"] }
          }
        }
      },
      oneOf: [
        {
          properties: {
            event_type: { enum: ["call_response"] }
          },
          required: ["event_type", "call_outcome"]
        },
        {
          properties: {
            event_type: { enum: ["detail_extracted"] },
            extracted_details: { bsonType: "object" }
          },
          required: ["event_type", "extracted_details"]
        },
        {
          properties: {
            event_type: { enum: ["agent_decision"] },
            decision: { bsonType: "object" }
          },
          required: ["event_type", "decision"]
        },
        {
          properties: {
            event_type: { enum: ["faq_lookup"] }
          },
          required: ["event_type"]
        },
        {
          properties: {
            event_type: { enum: ["human_handoff"] },
            decision: {
              bsonType: "object",
              properties: { handoff_required: { enum: [true] } },
              required: ["handoff_required"]
            }
          },
          required: ["event_type", "decision"]
        }
      ]
    }
  },
  validationAction: "error"
});

db.interaction_events.createIndex(
  { event_id: 1 },
  { name: "event_idempotency_key", unique: true }
);

db.interaction_events.createIndex(
  { interaction_id: 1, occurred_at: 1 },
  { name: "interaction_timeline" }
);

db.interaction_events.createIndex(
  { occurred_at: -1 },
  {
    name: "human_handoffs_by_time",
    partialFilterExpression: { "decision.handoff_required": true }
  }
);

// Find all cases that need a human.
db.interaction_events.find({ "decision.handoff_required": true }).sort({ occurred_at: -1 });
