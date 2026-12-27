"""Composition helper for the optional two-database workflow persistence."""

from __future__ import annotations

from shramii_voice_agent.persistence.config import DatabaseConfig
from shramii_voice_agent.persistence.mongodb import MongoEventRepository
from shramii_voice_agent.persistence.postgres import PostgresRepository
from shramii_voice_agent.persistence.workflow import WorkflowPersistence


def create_workflow_persistence(
    config: DatabaseConfig | None = None,
) -> WorkflowPersistence:
    """Build repositories and verify both configured databases are reachable."""
    settings = config or DatabaseConfig.from_environment()
    postgres = PostgresRepository(settings.postgres_dsn)
    try:
        mongo = MongoEventRepository(settings.mongodb_uri, settings.mongodb_database)
    except Exception:
        postgres.close()
        raise
    try:
        postgres.ping()
        mongo.ping()
    except Exception:
        postgres.close()
        mongo.close()
        raise
    return WorkflowPersistence(postgres, mongo)
