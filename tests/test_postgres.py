from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import UUID
import unittest

from shramii_voice_agent.domain.enums import CallOutcome
from shramii_voice_agent.domain.models import CallResponseRecord
from shramii_voice_agent.persistence.postgres import PostgresRepository


def _response() -> CallResponseRecord:
    return CallResponseRecord(
        response_id=UUID("80000000-0000-4000-8000-000000000001"),
        interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
        customer_id=UUID("10000000-0000-4000-8000-000000000001"),
        visit_id=UUID("30000000-0000-4000-8000-000000000001"),
        attempt_number=1,
        outcome=CallOutcome.CONFIRMED,
        selected_option="1",
        occurred_at=datetime(2027, 1, 4, tzinfo=timezone.utc),
    )


class PostgresRepositoryTests(unittest.TestCase):
    def test_duplicate_attempt_is_checked_when_insert_returning_has_no_row(self) -> None:
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.side_effect = [
            None,
            (
                UUID("10000000-0000-4000-8000-000000000001"),
                UUID("30000000-0000-4000-8000-000000000001"),
                "confirmed",
                "1",
            ),
        ]
        with patch("shramii_voice_agent.persistence.postgres.psycopg.connect", return_value=connection):
            PostgresRepository("postgresql://example").record_call_response(_response())

        self.assertEqual(connection.execute.call_count, 2)

    def test_duplicate_attempt_with_different_payload_is_rejected(self) -> None:
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.side_effect = [None, (UUID(int=1), None, "cancelled", "2")]
        with patch("shramii_voice_agent.persistence.postgres.psycopg.connect", return_value=connection):
            with self.assertRaisesRegex(ValueError, "different response data"):
                PostgresRepository("postgresql://example").record_call_response(_response())
