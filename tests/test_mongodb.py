import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import UUID

from pymongo.errors import BulkWriteError

from shramii_voice_agent.domain.enums import DecisionAction, InteractionEventType
from shramii_voice_agent.domain.models import DecisionRecord, InteractionEventRecord
from shramii_voice_agent.persistence.mongodb import MongoEventRepository


def _event(event_id: UUID | None = None) -> InteractionEventRecord:
    return InteractionEventRecord(
        schema_version=1,
        event_id=event_id or UUID("80000000-0000-4000-8000-000000000001"),
        interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
        customer_id=UUID("10000000-0000-4000-8000-000000000001"),
        visit_id=UUID("30000000-0000-4000-8000-000000000001"),
        event_type=InteractionEventType.AGENT_DECISION,
        occurred_at=datetime(2027, 1, 4, tzinfo=timezone.utc),
        decision=DecisionRecord(action=DecisionAction.SCHEDULED, reason="assigned"),
    )


def _repository(collection: MagicMock) -> MongoEventRepository:
    repository = MongoEventRepository.__new__(MongoEventRepository)
    repository._collection = collection
    repository._schema_checked = True
    return repository


class MongoEventRepositoryTests(unittest.TestCase):
    def test_record_events_uses_one_ordered_false_bulk_insert(self) -> None:
        collection = MagicMock()
        collection.insert_many.return_value.inserted_ids = ["event-id"]

        result = _repository(collection).record_events([_event()])

        self.assertEqual(result, 1)
        collection.insert_many.assert_called_once()
        self.assertFalse(collection.insert_many.call_args.kwargs["ordered"])

    def test_record_events_accepts_matching_duplicate_as_idempotent_retry(self) -> None:
        event = _event()
        collection = MagicMock()

        def duplicate_insert(documents, *, ordered):
            collection.find.return_value = documents
            raise BulkWriteError({
                "writeErrors": [{"index": 0, "code": 11000}],
                "nInserted": 0,
            })

        collection.insert_many.side_effect = duplicate_insert

        result = _repository(collection).record_events([event])

        self.assertEqual(result, 0)
        collection.find.assert_called_once()

    def test_record_events_rejects_conflicting_duplicate_ids_in_batch(self) -> None:
        event = _event()
        conflicting = event.model_copy(update={
            "decision": DecisionRecord(action=DecisionAction.SCHEDULED, reason="different"),
        })
        collection = MagicMock()

        with self.assertRaisesRegex(ValueError, "conflicting duplicate"):
            _repository(collection).record_events([event, conflicting])

        collection.insert_many.assert_not_called()
