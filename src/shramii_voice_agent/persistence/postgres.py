"""PostgreSQL writes and schedule reads for the relational source of truth."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from psycopg_pool import ConnectionPool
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

    def __init__(self, dsn: str, *, pool: ConnectionPool | None = None) -> None:
        if not dsn.strip():
            raise ValueError("PostgreSQL DSN cannot be blank")
        self._dsn = dsn.strip()
        self._pool = pool or ConnectionPool(
            self._dsn,
            min_size=1,
            max_size=4,
            timeout=5,
            open=False,
        )
        if pool is None:
            self._pool.open(wait=False)

    def ping(self) -> None:
        with self._pool.connection() as connection:
            connection.execute("SELECT 1")

    def close(self) -> None:
        """Stop the pool and close its managed PostgreSQL connections."""
        self._pool.close()

    def is_do_not_call(self, customer_id: UUID) -> bool:
        """Read the suppression flag; unknown customers fail closed."""
        with self._pool.connection() as connection:
            row = connection.execute(
                "SELECT do_not_call FROM customers WHERE customer_id = %s",
                (customer_id,),
            ).fetchone()
        if row is None:
            raise ValueError("customer is missing from PostgreSQL; refusing automated call")
        return bool(row[0])

    def load_schedule_snapshot(self, service_date: date) -> ScheduleSnapshot:
        """Load a typed visit, slot, booking, and eligible wait-list snapshot."""
        with self._pool.connection() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                visits = cursor.execute(
                    """
                    SELECT visit_id, customer_id, service_date, status, appliance_type
                    FROM visits WHERE service_date = %s ORDER BY visit_id
                    """,
                    (service_date,),
                ).fetchall()
                slots = cursor.execute(
                    """
                    SELECT service_slot_id, technician_id, service_date, slot_code, starts_at, ends_at
                    FROM service_slots WHERE service_date = %s ORDER BY starts_at, slot_code
                    """,
                    (service_date,),
                ).fetchall()
                assignments = cursor.execute(
                    """
                    SELECT assignment_id, visit_id, service_slot_id, service_date, status
                    FROM schedule_assignments WHERE service_date = %s AND status = 'booked'
                    ORDER BY assignment_id
                    """,
                    (service_date,),
                ).fetchall()
                waiting = cursor.execute(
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
        with self._pool.connection() as connection:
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

    def mark_visit_needs_human(self, visit_id: UUID) -> None:
        """Stop dispatch for a visit whose details require human review."""
        with self._pool.connection() as connection:
            updated = connection.execute(
                "UPDATE visits SET status = 'needs_human' WHERE visit_id = %s RETURNING visit_id",
                (visit_id,),
            ).fetchone()
            if updated is None:
                raise ValueError("a handoff visit is missing from PostgreSQL")
            connection.execute(
                "UPDATE schedule_assignments SET status = 'cancelled' "
                "WHERE visit_id = %s AND status = 'booked'",
                (visit_id,),
            )

    def persist_schedule(self, entries: tuple[SchedulePlanEntry, ...]) -> None:
        """Commit a plan with batched statements in one pooled transaction."""
        if not entries:
            return
        visit_ids = [entry.visit_id for entry in entries]
        if len(visit_ids) != len(set(visit_ids)):
            raise ValueError("each visit can appear only once in a schedule batch")

        handoff_ids = [
            entry.visit_id
            for entry in entries
            if entry.assignment is None and entry.decision.handoff_required
        ]
        assignments = [entry.assignment for entry in entries if entry.assignment is not None]
        with self._pool.connection() as connection:
            if handoff_ids:
                updated = connection.execute(
                    """
                    WITH requested AS (
                        SELECT unnest(%s::uuid[]) AS visit_id
                    ), cancelled AS (
                        UPDATE schedule_assignments AS a
                        SET status = 'cancelled'
                        FROM requested AS r
                        WHERE a.visit_id = r.visit_id AND a.status = 'booked'
                        RETURNING a.visit_id
                    )
                    UPDATE visits AS v
                    SET status = 'needs_human'
                    FROM requested AS r
                    WHERE v.visit_id = r.visit_id
                    RETURNING v.visit_id
                    """,
                    (handoff_ids,),
                ).fetchall()
                if {row[0] for row in updated} != set(handoff_ids):
                    raise ValueError("a handoff visit is missing from PostgreSQL")

            if not assignments:
                return

            assignment_rows = [
                (
                    item.assignment_id,
                    item.visit_id,
                    item.service_slot_id,
                    item.service_date,
                    item.status.value,
                )
                for item in assignments
            ]
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO schedule_assignments (
                        assignment_id, visit_id, service_slot_id, service_date, status
                    ) VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (visit_id) WHERE status = 'booked' DO NOTHING
                    """,
                    assignment_rows,
                )

            scheduled_ids = [item.visit_id for item in assignments]
            active_rows = connection.execute(
                """
                SELECT visit_id, service_slot_id, service_date
                FROM schedule_assignments
                WHERE visit_id = ANY(%s) AND status = 'booked'
                """,
                (scheduled_ids,),
            ).fetchall()
            active_assignments = {row[0]: (row[1], row[2]) for row in active_rows}
            expected_assignments = {
                item.visit_id: (item.service_slot_id, item.service_date)
                for item in assignments
            }
            if active_assignments != expected_assignments:
                raise ValueError("visit already has a different active schedule assignment")

            updated_visits = connection.execute(
                "UPDATE visits SET status = 'scheduled' WHERE visit_id = ANY(%s) "
                "RETURNING visit_id",
                (scheduled_ids,),
            ).fetchall()
            if {row[0] for row in updated_visits} != set(scheduled_ids):
                raise ValueError("a scheduled visit is missing from PostgreSQL")

            waiting_by_date: dict[date, list[UUID]] = {}
            for entry in entries:
                if entry.assignment is not None and entry.waiting_entry_id is not None:
                    waiting_by_date.setdefault(entry.assignment.service_date, []).append(
                        entry.waiting_entry_id
                    )
            for service_date, waiting_ids in waiting_by_date.items():
                booked = connection.execute(
                    """
                    UPDATE waiting_list_entries
                    SET status = 'booked'
                    WHERE waiting_entry_id = ANY(%s) AND service_date = %s
                      AND status IN ('waiting', 'offered', 'booked')
                    RETURNING waiting_entry_id
                    """,
                    (waiting_ids, service_date),
                ).fetchall()
                if {row[0] for row in booked} != set(waiting_ids):
                    raise ValueError("wait-list entry is missing, withdrawn, or for another date")

    def list_schedule_by_technician(self, service_date: date) -> list[dict[str, object]]:
        """Return active bookings for one service date, grouped by technician."""
        with self._pool.connection() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                rows = cursor.execute(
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
