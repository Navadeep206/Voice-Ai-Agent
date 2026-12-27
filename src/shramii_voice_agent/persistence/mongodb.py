"""MongoDB adapter for validated interaction events and handoff lookup."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.errors import BulkWriteError, DuplicateKeyError

from shramii_voice_agent.domain.models import InteractionEventRecord


class MongoEventRepository:
    """Store typed audit events in the schema-managed interaction collection."""

    def __init__(
        self,
        uri: str,
        database_name: str,
        *,
        collection_name: str = "interaction_events",
    ) -> None:
        if not uri.strip() or not database_name.strip():
            raise ValueError("MongoDB URI and database name are required")
        self._client = MongoClient(uri.strip(), serverSelectionTimeoutMS=5000)
        self._collection: Collection[dict[str, Any]] = self._client[
            database_name.strip()
        ][collection_name]
        self._schema_checked = False

    def ping(self) -> None:
        self._client.admin.command("ping")
        self._require_schema()

    def record_event(self, event: InteractionEventRecord) -> bool:
        """Insert an event; exact idempotent retries return False."""
        self._require_schema()
        document = _to_bson(event.model_dump(mode="python"))
        try:
            self._collection.insert_one(document)
            return True
        except DuplicateKeyError:
            existing = self._collection.find_one({"event_id": document["event_id"]})
            if (
                existing is None
                or _event_payload_without_timestamp(existing)
                != _event_payload_without_timestamp(document)
            ):
                raise ValueError("Mongo event ID already exists with different event data")
            return False

    def record_events(self, events: list[InteractionEventRecord]) -> int:
        """Insert a batch and validate duplicate IDs as idempotent retries."""
        if not events:
            return 0
        self._require_schema()
        documents_by_id: dict[str, dict[str, Any]] = {}
        for event in events:
            document = _to_bson(event.model_dump(mode="python"))
            event_id = document["event_id"]
            previous = documents_by_id.setdefault(event_id, document)
            if _event_payload_without_timestamp(previous) != _event_payload_without_timestamp(document):
                raise ValueError("Mongo event batch contains conflicting duplicate event IDs")
        documents = list(documents_by_id.values())
        try:
            result = self._collection.insert_many(documents, ordered=False)
            return len(result.inserted_ids)
        except BulkWriteError as exc:
            write_errors = exc.details.get("writeErrors", [])
            if not write_errors or any(error.get("code") != 11000 for error in write_errors):
                raise
            existing = {
                document["event_id"]: document
                for document in self._collection.find(
                    {"event_id": {"$in": list(documents_by_id)}}
                )
            }
            for event_id, document in documents_by_id.items():
                stored = existing.get(event_id)
                if (
                    stored is None
                    or _event_payload_without_timestamp(stored)
                    != _event_payload_without_timestamp(document)
                ):
                    raise ValueError("Mongo event ID already exists with different event data") from exc
            return int(exc.details.get("nInserted", 0))

    def find_handoffs(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1:
            raise ValueError("limit must be positive")
        self._require_schema()
        cursor = self._collection.find(
            {"decision.handoff_required": True}
        ).sort("occurred_at", -1).limit(limit)
        return list(cursor)

    def close(self) -> None:
        self._client.close()

    def _require_schema(self) -> None:
        if self._schema_checked:
            return
        self._client.admin.command("ping")
        database = self._collection.database
        if self._collection.name not in database.list_collection_names():
            raise RuntimeError(
                "MongoDB collection is missing; apply persistence/schema/mongo.js first"
            )
        self._schema_checked = True


def _to_bson(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _to_bson(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_bson(item) for item in value]
    if isinstance(value, datetime):
        return value
    return value


def _without_mongo_id(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key != "_id"}


def _event_payload_without_timestamp(document: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in _without_mongo_id(document).items()
        if key != "occurred_at"
    }
