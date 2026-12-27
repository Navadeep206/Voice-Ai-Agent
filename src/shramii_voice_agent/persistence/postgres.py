"""PostgreSQL writes and schedule reads for the relational source of truth."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from shramii_voice_agent.agents.scheduling import SchedulePlanEntry
from shramii_voice_agent.domain.enums import CallOutcome
from shramii_voice_agent.domain.models import (
    CallResponseRecord,
    ScheduleAssignmentRecord,
    ServiceSlotRecord,
    VisitRecord,
    WaitingListEntryRecord,
)


@dataclass(frozen=True, slots=True)
class ScheduleSnapshot:
    """Consistent scheduling inputs loaded from the PostgreSQL source of truth."""

    visits: tuple[VisitRecord, ...]
    slots: tuple[ServiceSlotRecord, ...]
    assignments: tuple[ScheduleAssignmentRecord, ...]
    waiting_entries: tuple[WaitingListEntryRecord, ...]


class PostgresRepository:
    """Persist call outcomes and assignments using short transactions."""

    def __init__(self, dsn: str) -> None:
        if not dsn.strip():
            raise ValueError("PostgreSQL DSN cannot be blank")
        self._dsn = dsn.strip()

    def ping(self) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute("SELECT 1")

    def is_do_not_call(self, customer_id: UUID) -> bool:
        """Read the suppression flag; unknown customers fail closed."""
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT do_not_call FROM customers WHERE customer_id = %s",
                (customer_id,),
            ).fetchone()
        if row is None:
            raise ValueError("customer is missing from PostgreSQL; refusing automated call")
        return bool(row[0])

    def load_schedule_snapshot(self, service_date: date) -> ScheduleSnapshot:
        """Load a typed visit, slot, booking, and eligible wait-list snapshot."""
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            visits = connection.execute(
                """
                SELECT visit_id, customer_id, service_date, status, appliance_type
                FROM visits WHERE service_date = %s ORDER BY visit_id
                """,
                (service_date,),
            ).fetchall()
            slots = connection.execute(
                """
                SELECT service_slot_id, technician_id, service_date, slot_code, starts_at, ends_at
                FROM service_slots WHERE service_date = %s ORDER BY starts_at, slot_code
                """,
                (service_date,),
            ).fetchall()
            assignments = connection.execute(
                """
                SELECT assignment_id, visit_id, service_slot_id, service_date, status
                FROM schedule_assignments WHERE service_date = %s AND status = 'booked'
                ORDER BY assignment_id
                """,
                (service_date,),
            ).fetchall()
            waiting = connection.execute(
                """
                SELECT waiting_entry_id, customer_id, service_date, priority, status
                FROM waiting_list_entries
                WHERE service_date = %s AND status = 'waiting'
                ORDER BY priority, waiting_entry_id
                """,
                (service_date,),
            ).fetchall()
        return ScheduleSnapshot(
            visits=tuple(VisitRecord.model_validate(row) for row in visits),
            slots=tuple(ServiceSlotRecord.model_validate(row) for row in slots),
            assignments=tuple(ScheduleAssignmentRecord.model_validate(row) for row in assignments),
            waiting_entries=tuple(WaitingListEntryRecord.model_validate(row) for row in waiting),
        )

    def record_call_response(self, response: CallResponseRecord) -> None:
        """Insert one call attempt idempotently and persist opt-out state."""
        with psycopg.connect(self._dsn) as connection:
            inserted = connection.execute(
                """
                INSERT INTO call_responses (
                    response_id, interaction_id, customer_id, visit_id,
                    attempt_number, outcome, selected_option, occurred_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (interaction_id, attempt_number) DO NOTHING
                RETURNING response_id
                """,
                (
                    response.response_id,
                    response.interaction_id,
                    response.customer_id,
                    response.visit_id,
                    response.attempt_number,
                    response.outcome.value,
                    response.selected_option,
                    response.occurred_at,
                ),
            ).fetchone()
            if inserted is None:
                existing = connection.execute(
                    """
                    SELECT customer_id, visit_id, outcome, selected_option
                    FROM call_responses
                    WHERE interaction_id = %s AND attempt_number = %s
                    """,
                    (response.interaction_id, response.attempt_number),
                ).fetchone()
                expected = (
                    response.customer_id,
                    response.visit_id,
                    response.outcome.value,
                    response.selected_option,
                )
                if existing != expected:
                    raise ValueError("call attempt key already exists with different response data")
                return

            if response.outcome == CallOutcome.DO_NOT_CALL:
                connection.execute(
                    "UPDATE customers SET do_not_call = TRUE WHERE customer_id = %s",
                    (response.customer_id,),
                )
            elif response.visit_id is not None:
                visit_status = {
                    CallOutcome.CONFIRMED: "confirmed",
                    CallOutcome.CANCELLED: "cancelled",
                    CallOutcome.RESCHEDULE_REQUESTED: "reschedule_requested",
                }.get(response.outcome)
                if visit_status is not None:
                    connection.execute(
                        "UPDATE visits SET status = %s WHERE visit_id = %s",
                        (visit_status, response.visit_id),
                    )
                    if response.outcome in {
                        CallOutcome.CANCELLED,
                        CallOutcome.RESCHEDULE_REQUESTED,
                    }:
                        connection.execute(
                            """
                            UPDATE schedule_assignments
                            SET status = 'cancelled'
                            WHERE visit_id = %s AND status = 'booked'
                            """,
                            (response.visit_id,),
                        )

    def persist_schedule(self, entries: tuple[SchedulePlanEntry, ...]) -> None:
        """Commit assignments atomically; database constraints reject conflicts."""
        with psycopg.connect(self._dsn) as connection:
            for entry in entries:
                assignment = entry.assignment
                if assignment is None:
                    if entry.decision.handoff_required:
                        connection.execute(
                            "UPDATE schedule_assignments SET status = 'cancelled' "
                            "WHERE visit_id = %s AND status = 'booked'",
                            (entry.visit_id,),
                        )
                        connection.execute(
                            "UPDATE visits SET status = 'needs_human' WHERE visit_id = %s",
                            (entry.visit_id,),
                        )
                    continue
                connection.execute(
                    """
                    INSERT INTO schedule_assignments (
                        assignment_id, visit_id, service_slot_id, service_date, status
                    ) VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (visit_id) WHERE status = 'booked' DO NOTHING
                    """,
                    (
                        assignment.assignment_id,
                        assignment.visit_id,
                        assignment.service_slot_id,
                        assignment.service_date,
                        assignment.status.value,
                    ),
                )
                existing = connection.execute(
                    """
                    SELECT service_slot_id, service_date
                    FROM schedule_assignments
                    WHERE visit_id = %s AND status = 'booked'
                    """,
                    (assignment.visit_id,),
                ).fetchone()
                expected = (assignment.service_slot_id, assignment.service_date)
                if existing != expected:
                    raise ValueError("visit already has a different active schedule assignment")
                connection.execute(
                    "UPDATE visits SET status = 'scheduled' WHERE visit_id = %s",
                    (assignment.visit_id,),
                )
                if entry.waiting_entry_id is not None:
                    waiting = connection.execute(
                        """
                        UPDATE waiting_list_entries
                        SET status = 'booked'
                        WHERE waiting_entry_id = %s AND service_date = %s
                          AND status IN ('waiting', 'offered', 'booked')
                        RETURNING waiting_entry_id
                        """,
                        (entry.waiting_entry_id, assignment.service_date),
                    ).fetchone()
                    if waiting is None:
                        raise ValueError("wait-list entry is missing, withdrawn, or for another date")

    def list_schedule_by_technician(self, service_date: date) -> list[dict[str, object]]:
        """Return active bookings for one service date, grouped by technician."""
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            rows = connection.execute(
                """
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
                WHERE a.service_date = %s AND a.status = 'booked'
                ORDER BY t.display_name, s.starts_at
                """,
                (service_date,),
            ).fetchall()
        return list(rows)
