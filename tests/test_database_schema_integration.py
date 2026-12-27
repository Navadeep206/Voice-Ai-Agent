"""Opt-in bootstrap checks for disposable PostgreSQL and MongoDB test databases."""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from pymongo import MongoClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
POSTGRES_DSN = os.getenv("SHRAMII_TEST_POSTGRES_DSN")
MONGODB_URI = os.getenv("SHRAMII_TEST_MONGODB_URI")
MONGODB_DATABASE = os.getenv("SHRAMII_TEST_MONGODB_DATABASE")


class DatabaseSchemaIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(POSTGRES_DSN, "set SHRAMII_TEST_POSTGRES_DSN to a disposable PostgreSQL database")
    def test_postgres_schema_and_seed_execute_in_isolated_schema(self):
        schema_name = f"shramii_test_{uuid4().hex}"
        schema_sql = (PROJECT_ROOT / "src/shramii_voice_agent/persistence/schema/postgres.sql").read_text()
        seed_sql = (PROJECT_ROOT / "src/shramii_voice_agent/persistence/schema/demo_seed.sql").read_text()
        with psycopg.connect(POSTGRES_DSN, autocommit=True) as connection:
            if "test" not in connection.info.dbname.casefold():
                self.fail("SHRAMII_TEST_POSTGRES_DSN must target a database with 'test' in its name")
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
            try:
                connection.execute(
                    sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema_name))
                )
                connection.execute(schema_sql)
                connection.execute(seed_sql)
                seeded_visits = connection.execute(
                    "SELECT count(*) FROM visits WHERE service_date = CURRENT_DATE + 1"
                ).fetchone()[0]
                self.assertEqual(seeded_visits, 10)
                extra_assignment_id = "50000000-0000-4000-8000-000000000007"
                connection.execute(
                    "INSERT INTO schedule_assignments "
                    "(assignment_id, visit_id, service_slot_id, service_date, status) "
                    "VALUES (%s, %s, %s, CURRENT_DATE + 1, 'booked')",
                    (
                        extra_assignment_id,
                        "30000000-0000-4000-8000-000000000003",
                        "40000000-0000-4000-8000-000000000003",
                    ),
                )
                connection.execute(
                    "UPDATE waiting_list_entries SET status = 'booked' "
                    "WHERE waiting_entry_id = '60000000-0000-4000-8000-000000000001'"
                )
                connection.execute(seed_sql)
                self.assertEqual(
                    connection.execute("SELECT count(*) FROM visits").fetchone()[0],
                    10,
                )
                self.assertEqual(
                    connection.execute("SELECT count(*) FROM service_slots").fetchone()[0],
                    12,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT count(*) FROM schedule_assignments "
                        "WHERE service_date = CURRENT_DATE + 1 AND status = 'booked'"
                    ).fetchone()[0],
                    7,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT count(*) FROM waiting_list_entries "
                        "WHERE service_date = CURRENT_DATE + 1 AND status = 'waiting'"
                    ).fetchone()[0],
                    3,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT service_date FROM schedule_assignments WHERE assignment_id = %s",
                        (extra_assignment_id,),
                    ).fetchone()[0],
                    connection.execute("SELECT CURRENT_DATE + 1").fetchone()[0],
                )
            finally:
                connection.execute(
                    sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema_name))
                )

    @unittest.skipUnless(
        MONGODB_URI and MONGODB_DATABASE,
        "set SHRAMII_TEST_MONGODB_URI and SHRAMII_TEST_MONGODB_DATABASE to disposable MongoDB test resources",
    )
    def test_mongo_schema_script_executes_and_creates_expected_indexes(self):
        mongosh_container = os.getenv("SHRAMII_MONGOSH_DOCKER_CONTAINER")
        mongosh = shutil.which("mongosh")
        if mongosh_container:
            mongosh_command = [
                "docker",
                "exec",
                "-i",
                mongosh_container,
                "mongosh",
                "mongodb://127.0.0.1:27017",
                "--quiet",
            ]
        elif mongosh:
            mongosh_command = [mongosh, MONGODB_URI, "--quiet"]
        else:
            self.skipTest(
                "install mongosh or set SHRAMII_MONGOSH_DOCKER_CONTAINER to a MongoDB container"
            )
        if "test" not in MONGODB_DATABASE.casefold():
            self.fail("SHRAMII_TEST_MONGODB_DATABASE must contain 'test'")
        schema_script = (PROJECT_ROOT / "src/shramii_voice_agent/persistence/schema/mongo.js").read_text()
        script = f'db = db.getSiblingDB({MONGODB_DATABASE!r});\n{schema_script}'
        client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        try:
            completed = subprocess.run(
                mongosh_command,
                input=script,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, "mongosh failed while applying mongo.js")
            index_names = {
                index["name"] for index in client[MONGODB_DATABASE]["interaction_events"].list_indexes()
            }
            self.assertIn("event_idempotency_key", index_names)
            self.assertIn("interaction_timeline", index_names)
        finally:
            client.drop_database(MONGODB_DATABASE)
            client.close()


if __name__ == "__main__":
    unittest.main()
