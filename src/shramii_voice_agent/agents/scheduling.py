"""Plan confirmed visits and fill remaining slots from an eligible wait list."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, time
from typing import Callable, Iterable
from uuid import UUID, uuid4

from shramii_voice_agent.domain.enums import (
    AssignmentStatus,
    DecisionAction,
    DetailField,
    HandoffReason,
    Urgency,
)
from shramii_voice_agent.domain.models import (
    DecisionRecord,
    ScheduleAssignmentRecord,
    ServiceSlotRecord,
)


@dataclass(frozen=True, slots=True)
class ScheduleRequest:
    """A visit eligible for planning or a wait-list offer candidate."""

    visit_id: UUID
    service_date: date
    preferred_slot_code: str | None = None
    waiting_entry_id: UUID | None = None
    priority: int = 0
    urgent: bool = False
    uncertain_fields: tuple[DetailField, ...] = ()

    def __post_init__(self) -> None:
        if self.priority < 0:
            raise ValueError("priority cannot be negative")
        if self.preferred_slot_code is not None and not self.preferred_slot_code.strip():
            raise ValueError("preferred_slot_code cannot be blank")
        if self.preferred_slot_code is not None:
            object.__setattr__(self, "preferred_slot_code", self.preferred_slot_code.strip())
        if self.waiting_entry_id is None and self.priority != 0:
            raise ValueError("priority is only valid for a wait-list candidate")
        if any(not isinstance(field, DetailField) for field in self.uncertain_fields):
            raise ValueError("uncertain_fields must contain DetailField values")
        if len(self.uncertain_fields) != len(set(self.uncertain_fields)):
            raise ValueError("uncertain_fields must not contain duplicates")


@dataclass(frozen=True, slots=True)
class SchedulePlanEntry:
    """One decision, optional booking, and safe available alternatives."""

    visit_id: UUID
    waiting_entry_id: UUID | None
    decision: DecisionRecord
    assignment: ScheduleAssignmentRecord | None = None
    available_slot_codes: tuple[str, ...] = ()


class _OccupiedIntervalIndex:
    """Index occupied intervals per technician for logarithmic overlap checks."""

    def __init__(self) -> None:
        self._by_technician: dict[UUID, tuple[list[time], list[time], list[time]]] = {}

    def add(self, technician_id: UUID, starts_at: time, ends_at: time) -> None:
        starts, ends, prefix_max_ends = self._by_technician.setdefault(
            technician_id, ([], [], [])
        )
        index = bisect_left(starts, starts_at)
        starts.insert(index, starts_at)
        ends.insert(index, ends_at)
        if index:
            prefix_max_ends.insert(index, max(ends_at, prefix_max_ends[index - 1]))
        else:
            prefix_max_ends.insert(index, ends_at)
        for position in range(index + 1, len(starts)):
            prefix_max_ends[position] = max(
                prefix_max_ends[position - 1], ends[position]
            )

    def overlaps(self, technician_id: UUID, starts_at: time, ends_at: time) -> bool:
        indexed = self._by_technician.get(technician_id)
        if indexed is None:
            return False
        starts, _, prefix_max_ends = indexed
        position = bisect_left(starts, ends_at)
        return position > 0 and prefix_max_ends[position - 1] > starts_at


class SchedulePlanner:
    """Create a capacity-safe schedule plan without performing persistence I/O."""

    def __init__(self, *, id_factory: Callable[[], UUID] = uuid4) -> None:
        self._id_factory = id_factory

    def plan(
        self,
        *,
        service_date: date,
        requests: Iterable[ScheduleRequest],
        slots: Iterable[ServiceSlotRecord],
        existing_assignments: Iterable[ScheduleAssignmentRecord] = (),
    ) -> tuple[SchedulePlanEntry, ...]:
        """Plan one service day, preserving current bookings and capacity limits."""
        requests_list = list(requests)
        slots_list = [slot for slot in slots if slot.service_date == service_date]
        assignments = [
            assignment
            for assignment in existing_assignments
            if assignment.service_date == service_date
            and assignment.status == AssignmentStatus.BOOKED
        ]
        if any(request.service_date != service_date for request in requests_list):
            raise ValueError("all requests must match the plan service_date")
        self._ensure_unique_ids(requests_list)
        self._ensure_unique_slots(slots_list)
        self._ensure_unique_assignments(assignments)

        slot_by_id = {slot.service_slot_id: slot for slot in slots_list}
        occupied_slot_ids = {item.service_slot_id for item in assignments}
        unknown_active_slots = occupied_slot_ids - slot_by_id.keys()
        if unknown_active_slots:
            raise ValueError("slot snapshot is missing an active booking's service slot")
        assigned_visit_ids = {item.visit_id for item in assignments}
        occupied_intervals = _OccupiedIntervalIndex()
        for slot_id in occupied_slot_ids:
            slot = slot_by_id[slot_id]
            occupied_intervals.add(slot.technician_id, slot.starts_at, slot.ends_at)
        ordered_slots = sorted(
            slots_list,
            key=lambda slot: (slot.starts_at, str(slot.technician_id), slot.slot_code),
        )
        confirmed = sorted(
            (request for request in requests_list if request.waiting_entry_id is None),
            key=lambda request: str(request.visit_id),
        )
        waiting = sorted(
            (request for request in requests_list if request.waiting_entry_id is not None),
            key=lambda request: (request.priority, str(request.waiting_entry_id)),
        )

        results: list[SchedulePlanEntry] = []
        for request in confirmed + waiting:
            if request.urgent:
                results.append(self._handoff(
                    request, HandoffReason.URGENT_ISSUE, "Urgent issue requires human review.", Urgency.URGENT
                ))
                continue
            if request.uncertain_fields:
                names = ", ".join(field.value for field in request.uncertain_fields)
                results.append(
                    self._handoff(
                        request,
                        HandoffReason.UNCLEAR_DETAILS,
                        f"Unclear visit details need follow-up: {names}.",
                    )
                )
                continue
            if request.visit_id in assigned_visit_ids:
                current = next(item for item in assignments if item.visit_id == request.visit_id)
                results.append(
                    SchedulePlanEntry(
                        visit_id=request.visit_id,
                        waiting_entry_id=request.waiting_entry_id,
                        decision=DecisionRecord(
                            action=(
                                DecisionAction.WAITING_LIST_FILLED
                                if request.waiting_entry_id
                                else DecisionAction.SCHEDULED
                            ),
                            reason="Existing active booking retained; no duplicate assignment created.",
                        ),
                        assignment=current,
                    )
                )
                continue
            if request.waiting_entry_id is None and request.preferred_slot_code is None:
                results.append(
                    self._handoff(
                        request,
                        HandoffReason.UNCLEAR_DETAILS,
                        "No preferred slot was provided; ask the customer before scheduling.",
                    )
                )
                continue

            available = [
                slot for slot in ordered_slots
                if slot.service_slot_id not in occupied_slot_ids
                and not occupied_intervals.overlaps(
                    slot.technician_id, slot.starts_at, slot.ends_at
                )
            ]
            selected = self._select_slot(request, available)
            if selected is None:
                alternatives = self._available_codes(available)
                reason = (
                    "Preferred slot is unavailable; confirm an available alternative with the customer."
                    if request.preferred_slot_code
                    else "No known service slot is available; human follow-up is required."
                )
                results.append(
                    self._handoff(
                        request,
                        HandoffReason.SLOT_UNAVAILABLE,
                        reason,
                        available_slot_codes=alternatives,
                    )
                )
                continue

            assignment = ScheduleAssignmentRecord(
                assignment_id=self._id_factory(),
                visit_id=request.visit_id,
                service_slot_id=selected.service_slot_id,
                service_date=service_date,
                status=AssignmentStatus.BOOKED,
            )
            occupied_slot_ids.add(selected.service_slot_id)
            assigned_visit_ids.add(request.visit_id)
            occupied_intervals.add(selected.technician_id, selected.starts_at, selected.ends_at)
            is_waiting = request.waiting_entry_id is not None
            reason = (
                f"Eligible wait-list entry assigned to available slot {selected.slot_code}."
                if is_waiting
                else f"Confirmed visit assigned to requested available slot {selected.slot_code}."
            )
            results.append(
                SchedulePlanEntry(
                    visit_id=request.visit_id,
                    waiting_entry_id=request.waiting_entry_id,
                    decision=DecisionRecord(
                        action=(
                            DecisionAction.WAITING_LIST_FILLED
                            if is_waiting
                            else DecisionAction.SCHEDULED
                        ),
                        reason=reason,
                    ),
                    assignment=assignment,
                )
            )
        return tuple(results)

    @staticmethod
    def _ensure_unique_ids(requests: list[ScheduleRequest]) -> None:
        visit_ids = [request.visit_id for request in requests]
        waiting_ids = [request.waiting_entry_id for request in requests if request.waiting_entry_id]
        if len(visit_ids) != len(set(visit_ids)):
            raise ValueError("each visit can appear only once in a planning batch")
        if len(waiting_ids) != len(set(waiting_ids)):
            raise ValueError("each wait-list entry can appear only once in a planning batch")

    @staticmethod
    def _ensure_unique_slots(slots: list[ServiceSlotRecord]) -> None:
        slot_ids = [slot.service_slot_id for slot in slots]
        if len(slot_ids) != len(set(slot_ids)):
            raise ValueError("service_slot_id values must be unique")

    @staticmethod
    def _ensure_unique_assignments(assignments: list[ScheduleAssignmentRecord]) -> None:
        visit_ids = [assignment.visit_id for assignment in assignments]
        slot_ids = [assignment.service_slot_id for assignment in assignments]
        if len(visit_ids) != len(set(visit_ids)):
            raise ValueError("existing bookings contain multiple active assignments for one visit")
        if len(slot_ids) != len(set(slot_ids)):
            raise ValueError("existing bookings contain multiple active assignments for one slot")

    @staticmethod
    def _select_slot(
        request: ScheduleRequest,
        available: list[ServiceSlotRecord],
    ) -> ServiceSlotRecord | None:
        if request.waiting_entry_id is not None:
            if request.preferred_slot_code is not None:
                return next(
                    (slot for slot in available if slot.slot_code == request.preferred_slot_code),
                    None,
                )
            return available[0] if available else None
        if request.preferred_slot_code is None:
            return None
        matching = [slot for slot in available if slot.slot_code == request.preferred_slot_code]
        return matching[0] if matching else None

    @staticmethod
    def _available_codes(slots: list[ServiceSlotRecord]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(slot.slot_code for slot in slots))

    @staticmethod
    def _handoff(
        request: ScheduleRequest,
        reason: HandoffReason,
        explanation: str,
        urgency: Urgency = Urgency.ROUTINE,
        *,
        available_slot_codes: tuple[str, ...] = (),
    ) -> SchedulePlanEntry:
        return SchedulePlanEntry(
            visit_id=request.visit_id,
            waiting_entry_id=request.waiting_entry_id,
            decision=DecisionRecord(
                action=DecisionAction.HUMAN_HANDOFF,
                reason=explanation,
                handoff_required=True,
                handoff_reason=reason,
                urgency=urgency,
            ),
            available_slot_codes=available_slot_codes,
        )
