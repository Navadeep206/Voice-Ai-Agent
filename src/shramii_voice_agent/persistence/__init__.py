"""Database adapters for durable relational and interaction-event storage."""

from shramii_voice_agent.persistence.factory import create_workflow_persistence

__all__ = ["create_workflow_persistence"]
