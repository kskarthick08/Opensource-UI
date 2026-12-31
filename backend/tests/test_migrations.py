"""Migration tests; only run against a disposable PostgreSQL database."""

import os
from pathlib import Path
import shutil
import tempfile
import unittest
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.db.session import apply_migrations


@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires isolated PostgreSQL")
class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.schema = "migration_test_" + uuid4().hex
        self.conn = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
        self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        self.conn.commit()
        self.migrations = Path(__file__).resolve().parents[1] / "migrations"

    def tearDown(self):
        self.conn.rollback()
        self.conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.conn.commit()
        self.conn.close()

    def test_fresh_migrations_are_recorded_and_repeatable(self):
        with self.conn.transaction():
            apply_migrations(self.conn, self.migrations)
        with self.conn.transaction():
            apply_migrations(self.conn, self.migrations)
            rows = self.conn.execute("SELECT name FROM schema_migrations ORDER BY name").fetchall()
            self.assertEqual(
                [row["name"] for row in rows],
                ["001_initial.sql", "002_llm_providers.sql", "003_chat_threads.sql", "004_run_results.sql"],
            )
            self.assertIsNotNone(self.conn.execute("SELECT to_regclass('chat_threads') AS name").fetchone()["name"])

    def test_legacy_schema_adoption_preserves_existing_data(self):
        with self.conn.transaction():
            for name in ("001_initial.sql", "002_llm_providers.sql"):
                self.conn.execute((self.migrations / name).read_text(encoding="utf-8"))
            user_id = uuid4()
            self.conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash, role) VALUES (%s, %s, %s, %s, %s)",
                (user_id, "migration@example.test", "Existing", "unused", "user"),
            )
        with self.conn.transaction():
            apply_migrations(self.conn, self.migrations)
            self.assertEqual(
                self.conn.execute("SELECT display_name FROM users WHERE id = %s", (user_id,)).fetchone()["display_name"],
                "Existing",
            )

    def test_run_events_are_scoped_and_cascade_with_thread(self):
        with self.conn.transaction():
            apply_migrations(self.conn, self.migrations)
            user_id, thread_id, message_id, run_id = (uuid4() for _ in range(4))
            self.conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash, role) VALUES (%s, %s, %s, %s, %s)",
                (user_id, "run@example.test", "Run Test", "unused", "user"),
            )
            self.conn.execute(
                "INSERT INTO chat_threads (id, user_id, title) VALUES (%s, %s, %s)",
                (thread_id, user_id, "Test"),
            )
            self.conn.execute(
                "INSERT INTO chat_messages (id, thread_id, role, content, position) VALUES (%s, %s, %s, %s, %s)",
                (message_id, thread_id, "user", "Hello", 0),
            )
            self.conn.execute(
                """INSERT INTO chat_runs (id, thread_id, input_message_id, provider, model, status)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (run_id, thread_id, message_id, "vertex_dev", "example", "queued"),
            )
            self.conn.execute(
                "INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type) VALUES (%s, %s, %s, %s)",
                (thread_id, run_id, 0, "queued"),
            )
            output_id = uuid4()
            self.conn.execute(
                "INSERT INTO chat_messages (id, thread_id, role, content, position) VALUES (%s, %s, %s, %s, %s)",
                (output_id, thread_id, "assistant", "Hello", 1),
            )
            self.conn.execute(
                "UPDATE chat_runs SET output_message_id = %s, status = 'completed' WHERE thread_id = %s AND id = %s",
                (output_id, thread_id, run_id),
            )
            self.conn.execute("DELETE FROM chat_threads WHERE id = %s", (thread_id,))
            self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM chat_messages").fetchone()["n"], 0)
            self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM chat_runs").fetchone()["n"], 0)
            self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM chat_run_events").fetchone()["n"], 0)

    def test_modified_applied_migration_is_rejected(self):
        with self.conn.transaction():
            apply_migrations(self.conn, self.migrations)
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            for name in ("001_initial.sql", "002_llm_providers.sql", "003_chat_threads.sql", "004_run_results.sql"):
                shutil.copyfile(self.migrations / name, copy / name)
            with (copy / "001_initial.sql").open("a", encoding="utf-8") as file:
                file.write("\n-- changed\n")
            with self.assertRaisesRegex(RuntimeError, "Applied migration has changed"):
                with self.conn.transaction():
                    apply_migrations(self.conn, copy)


if __name__ == "__main__":
    unittest.main()
