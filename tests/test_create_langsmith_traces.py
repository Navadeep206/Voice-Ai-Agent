import importlib.util
from datetime import date, timedelta, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import pytest
from shramii_voice_agent.domain.models import (
    ScheduleAssignmentRecord,
    ServiceSlotRecord,
    VisitRecord,
)

_SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts/create_langsmith_traces.py"
_SPEC = importlib.util.spec_from_file_location("create_langsmith_traces", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_TRACE_SCRIPT = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_TRACE_SCRIPT)
CUSTOMER_ID = _TRACE_SCRIPT.CUSTOMER_ID
VISIT_ID = _TRACE_SCRIPT.VISIT_ID


def test_trace_service_date_defaults_to_tomorrow():
    with patch.dict("os.environ", {"SHRAMII_SERVICE_DATE": ""}):
        assert _TRACE_SCRIPT._configured_service_date() == date.today() + timedelta(days=1)


def test_trace_service_date_honors_override():
    with patch.dict("os.environ", {"SHRAMII_SERVICE_DATE": "2027-01-05"}):
        assert _TRACE_SCRIPT._configured_service_date() == date(2027, 1, 5)


def test_trace_service_date_rejects_non_iso_override():
    with patch.dict("os.environ", {"SHRAMII_SERVICE_DATE": "20270105"}):
        with pytest.raises(SystemExit, match="YYYY-MM-DD"):
            _TRACE_SCRIPT._configured_service_date()


def test_persistent_trace_input_uses_database_schedule_snapshot():
    service_date = date(2027, 1, 5)
    slot = ServiceSlotRecord(
        service_slot_id=UUID("40000000-0000-4000-8000-000000000001"),
        technician_id=UUID("20000000-0000-4000-8000-000000000001"),
        service_date=service_date,
        slot_code="morning-1",
        starts_at=time(9),
        ends_at=time(10),
    )
    assignment = ScheduleAssignmentRecord(
        assignment_id=UUID("50000000-0000-4000-8000-000000000001"),
        visit_id=VISIT_ID,
        service_slot_id=slot.service_slot_id,
        service_date=service_date,
        status="booked",
    )
    persistence = SimpleNamespace(
        load_schedule_snapshot=lambda requested_date: SimpleNamespace(
            visits=(VisitRecord(
                visit_id=VISIT_ID,
                customer_id=CUSTOMER_ID,
                service_date=requested_date,
                status="confirmed",
                appliance_type="refrigerator",
            ),),
            slots=(slot,),
            assignments=(assignment,),
        )
    )

    workflow_input = _TRACE_SCRIPT._successful_input(service_date, persistence)

    assert workflow_input["service_slots"] == [slot]
    assert workflow_input["existing_assignments"] == [assignment]
    assert workflow_input["schedule_requests"][0].visit_id == VISIT_ID
