# LangGraph Workflow

## Graph shape

```mermaid
flowchart TD
    START --> ROUTE{Operation}
    ROUTE --> CALL[Calling agent]
    ROUTE --> DETAILS[Detail agent]
    ROUTE --> FAQ[FAQ agent]
    ROUTE --> SCHEDULE[Schedule planner]
    CALL -->|needs details| DETAILS
    CALL -->|invalid input exhausted or stop contact| HUMAN[Handoff result]
    DETAILS -->|complete and planning context supplied| SCHEDULE
    DETAILS -->|needs clarification| END
    DETAILS -->|urgent or extraction failure| HUMAN
    FAQ -->|supported answer| END
    FAQ -->|unsupported, ambiguous, or price follow-up| HUMAN
    SCHEDULE -->|capacity or safety handoff| HUMAN
    SCHEDULE --> END
    HUMAN --> END
```

`graph/workflow.py` builds a LangGraph `StateGraph` with explicit operation
routing and typed state fields. Nodes call the existing agent modules and
return result objects; they do not write to databases or print to the terminal.
Handoff paths converge on a node that exposes one typed reason and a
customer-facing follow-up message.

## Invocation contract

Construct a fresh `WorkflowServices` bundle per interaction. The calling-agent
instance inside it is intentionally session-scoped so a later `call_follow_up`
operation can apply a correction to the earlier menu choice. The graph has no
checkpointer or database integration yet; a process restart loses this
in-memory calling state.

Operations are `call_menu`, `call_follow_up`, `details`, `faq`, and `schedule`.
For detail-to-schedule routing, provide `active_visit_id`, `service_date`, the
batch `schedule_requests`, and the date's `service_slots`. The graph inserts the
validated preferred slot from the detail result into the matching request
before invoking the planner. It requires exactly one matching request.

Clarification results end the current run so the simulation or a human can
collect more input and invoke the detail operation again. A ready detail result
without scheduling context also ends cleanly, leaving persistence and workflow
continuation to the composition layer.

## Dependency

LangGraph is added as a runtime dependency. It owns state and conditional
routing; calling, detail, FAQ, and scheduling logic remain focused modules.
