import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import knowledge_store
from interview import repository


class InterviewV2RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database = Path(self.directory.name) / "knowledge.db"
        self.original_database = knowledge_store.DATABASE_PATH
        knowledge_store.DATABASE_PATH = self.database
        self.addCleanup(self._restore_database)
        repository.initialize_database()

    def tearDown(self):
        self.directory.cleanup()

    def _restore_database(self):
        knowledge_store.DATABASE_PATH = self.original_database

    def _create_session(self, employee_id="employee@example.test"):
        return repository.create_session(
            employee_id=employee_id,
            knowledge_source_id=str(uuid4()),
            source_type="Document",
            source_title_snapshot="Safety procedure",
            source_content_snapshot="Complete extracted safety procedure text.",
        )

    def test_initializer_is_repeatable_and_creates_expected_schema_only(self):
        with knowledge_store._connection() as connection:
            connection.execute(
                "CREATE TABLE interview_sessions (id TEXT PRIMARY KEY, marker TEXT)"
            )
            connection.execute(
                "INSERT INTO interview_sessions VALUES ('legacy-id', 'preserve')"
            )

        repository.initialize_database()
        repository.initialize_database()

        with knowledge_store._connection() as connection:
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertTrue({
                "interview_sessions_v2",
                "interview_messages_v2",
                "interview_analyses_v2",
            }.issubset(tables))
            self.assertEqual(
                connection.execute(
                    "SELECT marker FROM interview_sessions WHERE id = 'legacy-id'"
                ).fetchone()["marker"],
                "preserve",
            )
            columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(interview_sessions_v2)"
                )
            }
            self.assertEqual(columns, {
                "id", "employee_id", "knowledge_source_id", "source_type",
                "source_title_snapshot", "source_content_snapshot", "status",
                "created_at", "updated_at", "completed_at",
            })
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_session_persistence_status_and_employee_listing(self):
        session = self._create_session()
        self.assertEqual(session["status"], "in_progress")
        self.assertEqual(session["employee_id"], "employee@example.test")
        self.assertEqual(
            repository.get_session_by_id(session["id"], "employee@example.test"),
            session,
        )
        self.assertIsNone(
            repository.get_session_by_id(session["id"], "other@example.test")
        )
        self.assertEqual(
            [item["id"] for item in repository.list_employee_sessions("employee@example.test")],
            [session["id"]],
        )
        self.assertEqual(repository.list_employee_sessions("other@example.test"), [])

        completed = repository.update_session_status(
            session["id"], "employee@example.test", "completed"
        )
        self.assertEqual(completed["status"], "completed")
        self.assertIsNotNone(completed["completed_at"])

    def test_delete_session_is_owner_scoped_and_cascades_all_interview_records(self):
        session = self._create_session()
        repository.save_message(
            session["id"], "employee@example.test", 0, "assistant", "Opening?"
        )
        repository.save_analysis(
            session["id"], "employee@example.test", {"summary": "Saved analysis."}
        )

        with self.assertRaises(repository.InterviewSessionNotFoundError):
            repository.delete_session(session["id"], "other@example.test")
        self.assertIsNotNone(
            repository.get_session_by_id(session["id"], "employee@example.test")
        )

        repository.delete_session(session["id"], "employee@example.test")

        self.assertIsNone(
            repository.get_session_by_id(session["id"], "employee@example.test")
        )
        with knowledge_store._connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM interview_messages_v2 WHERE session_id = ?",
                (session["id"],),
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM interview_analyses_v2 WHERE session_id = ?",
                (session["id"],),
            ).fetchone()[0], 0)

    def test_status_validation_and_terminal_transition(self):
        session = self._create_session()
        with self.assertRaises(ValueError):
            repository.update_session_status(session["id"], "employee@example.test", "created")
        repository.update_session_status(session["id"], "employee@example.test", "failed")
        with self.assertRaises(ValueError):
            repository.update_session_status(session["id"], "employee@example.test", "completed")

    def test_message_validation_ordering_and_ownership(self):
        session = self._create_session()
        repository.save_message(
            session["id"], "employee@example.test", 2, "user", "My response."
        )
        repository.save_message(
            session["id"], "employee@example.test", 1, "assistant", "Follow-up?"
        )
        history = repository.get_conversation_history(
            session["id"], "employee@example.test"
        )
        self.assertEqual([item["sequence_number"] for item in history], [1, 2])
        self.assertEqual([item["role"] for item in history], ["assistant", "user"])
        with self.assertRaises(repository.InterviewSessionNotFoundError):
            repository.save_message(
                session["id"], "other@example.test", 3, "user", "Not yours."
            )
        with self.assertRaises(repository.InterviewSessionNotFoundError):
            repository.get_conversation_history(session["id"], "other@example.test")
        with self.assertRaises(ValueError):
            repository.save_message(
                session["id"], "employee@example.test", -1, "user", "Invalid sequence."
            )
        with self.assertRaises(ValueError):
            repository.save_message(
                session["id"], "employee@example.test", 3, "system", "Invalid role."
            )
        with self.assertRaises(sqlite3.IntegrityError):
            repository.save_message(
                session["id"], "employee@example.test", 2, "assistant", "Duplicate sequence."
            )

    def test_analysis_persistence_is_employee_scoped(self):
        session = self._create_session()
        saved = repository.save_analysis(
            session["id"], "employee@example.test", {"summary": "Completed interview."}
        )
        self.assertEqual(json.loads(saved["analysis_json"]), {
            "summary": "Completed interview."
        })
        self.assertEqual(
            repository.get_analysis(session["id"], "employee@example.test"), saved
        )
        with self.assertRaises(repository.InterviewSessionNotFoundError):
            repository.save_analysis(session["id"], "other@example.test", {})
        with self.assertRaises(repository.InterviewSessionNotFoundError):
            repository.get_analysis(session["id"], "other@example.test")

    def test_foreign_keys_reject_orphan_rows_and_cascade_session_children(self):
        session = self._create_session()
        with knowledge_store._connection() as connection:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO interview_messages_v2
                        (id, session_id, sequence_number, role, content, created_at)
                    VALUES (?, ?, 0, 'assistant', 'Orphan?', '2026-01-01T00:00:00Z')
                    """,
                    (str(uuid4()), str(uuid4())),
                )

        repository.save_message(
            session["id"], "employee@example.test", 0, "assistant", "Hello?"
        )
        repository.save_analysis(session["id"], "employee@example.test", {"summary": "Done."})
        with knowledge_store._connection() as connection:
            connection.execute(
                "DELETE FROM interview_sessions_v2 WHERE id = ?", (session["id"],)
            )
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM interview_messages_v2 WHERE session_id = ?",
                (session["id"],),
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM interview_analyses_v2 WHERE session_id = ?",
                (session["id"],),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()