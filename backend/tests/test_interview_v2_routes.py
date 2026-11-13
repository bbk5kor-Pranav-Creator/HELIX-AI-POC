import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openai import RateLimitError

import knowledge_store
from integrations import groq_interview
from interview import knowledge, repository
from interview.routes import router as interview_v2_router
from knowledge_routes import create_access_token, router as knowledge_router


EMPLOYEE_ID = "employee@example.test"
OTHER_EMPLOYEE_ID = "other@example.test"
DOCUMENT_TEXT = "The operator checks the valve and records the pressure reading."
EMPLOYEE_ANSWER = "I check the valve and write the pressure reading in the log."


def _provider_response(payload):
    return SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)),
    )])


def _opening(question="How do you check the valve?"):
    return {
        "status": "continue",
        "question": question,
        "completion_message": None,
        "ready_for_analysis": False,
    }


def _complete(message="Thank you. The interview is complete."):
    return {
        "status": "complete",
        "question": None,
        "completion_message": message,
        "ready_for_analysis": True,
    }


def _finding(statement, evidence_ids, classification="inference"):
    return {
        "statement": statement,
        "classification": classification,
        "evidence_ids": evidence_ids,
        "verification_required": False,
    }


def _analysis_payload():
    return {
        "executive_summary": _finding(
            "The employee described checking and recording the pressure.",
            ["doc", "employee"],
        ),
        "process_understanding": [_finding(
            "The employee reports checking the valve.", ["employee"], "employee_reported"
        )],
        "roles_and_responsibilities": [{
            "statement": "Insufficient evidence to establish additional responsibilities.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }],
        "process_execution": [_finding(
            "The document says the operator checks the valve.", ["doc"], "documented_fact"
        )],
        "exceptions_and_challenges": [{
            "statement": "Insufficient evidence about exceptions or challenges.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }],
        "knowledge_gaps": [{
            "statement": "Insufficient evidence to identify a knowledge gap.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }],
        "document_vs_practice": [{
            "statement": "No difference can be confirmed from available evidence.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }],
        "recommendations": [{
            "statement": "Insufficient evidence for a specific recommendation.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }],
        "evidence": [
            {
                "id": "doc",
                "source": "knowledge_document",
                "quote": "The operator checks the valve",
                "sequence_number": None,
            },
            {
                "id": "employee",
                "source": "employee_response",
                "quote": EMPLOYEE_ANSWER,
                "sequence_number": 1,
            },
        ],
    }


class InterviewV2RouteTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database = Path(self.directory.name) / "knowledge.db"
        self.database_patch = patch.object(knowledge_store, "DATABASE_PATH", self.database)
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)
        self.environment = patch.dict(os.environ, {
            "SESSION_SECRET": "interview-v2-route-tests-secret-over-32-chars",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        knowledge_store.initialize_database()
        repository.initialize_database()

        self.app = FastAPI()
        self.app.include_router(knowledge_router)
        self.app.include_router(interview_v2_router)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.addCleanup(self.directory.cleanup)
        self.employee = self._headers(EMPLOYEE_ID, "Employee")
        self.other_employee = self._headers(OTHER_EMPLOYEE_ID, "Employee")
        self.admin = self._headers("admin@example.test", "Admin")

    @staticmethod
    def _headers(subject, role):
        token = create_access_token(subject, role)
        return {"Authorization": f"Bearer {token}"}

    def _save_source(self, source_type, title, text, metadata=None):
        return knowledge_store.save_text(
            title, text, source_type=source_type, metadata=metadata
        )

    def _start(self, source, category="Docs", headers=None):
        return self.client.post(
            "/api/interview/v2/sessions",
            headers=self.employee if headers is None else headers,
            json={
                "knowledge_source_id": source["id"],
                "source_category": category,
            },
        )

    def test_authentication_is_required_for_every_v2_endpoint(self):
        session_id = str(uuid4())
        source_id = str(uuid4())
        requests = [
            self.client.get("/api/interview/v2/knowledge?category=Docs"),
            self.client.post("/api/interview/v2/sessions", json={
                "knowledge_source_id": source_id, "source_category": "Docs",
            }),
            self.client.get("/api/interview/v2/sessions"),
            self.client.get(f"/api/interview/v2/sessions/{session_id}"),
            self.client.delete(f"/api/interview/v2/sessions/{session_id}"),
            self.client.post(f"/api/interview/v2/sessions/{session_id}/messages", json={
                "answer_text": "I perform the check.",
            }),
            self.client.post(f"/api/interview/v2/sessions/{session_id}/analysis"),
        ]
        self.assertEqual([response.status_code for response in requests], [401] * 7)

    def test_empty_interview_history_returns_no_sessions(self):
        response = self.client.get(
            "/api/interview/v2/sessions", headers=self.employee
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"sessions": []})

    def test_interview_history_is_owner_scoped_and_excludes_source_snapshot(self):
        own_source = self._save_source(
            "Document", "My procedure", "Private snapshot text for this employee."
        )
        other_source = self._save_source(
            "Document", "Other procedure", "Another employee's source snapshot."
        )
        provider = AsyncMock(side_effect=[
            _provider_response(_opening()),
            _provider_response(_opening()),
        ])
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            own = self._start(own_source)
            other = self._start(other_source, headers=self.other_employee)

        own_session_id = own.json()["session_id"]
        repository.save_message(
            own_session_id, EMPLOYEE_ID, 1, "user", "I follow this procedure."
        )
        response = self.client.get(
            "/api/interview/v2/sessions", headers=self.employee
        )

        self.assertEqual(response.status_code, 200, response.text)
        sessions = response.json()["sessions"]
        self.assertEqual(len(sessions), 1)
        summary = sessions[0]
        self.assertEqual(summary["session_id"], own_session_id)
        self.assertEqual(summary["source_title"], "My procedure")
        self.assertEqual(summary["source_type"], "Document")
        self.assertEqual(summary["status"], "in_progress")
        self.assertEqual(summary["message_count"], 2)
        self.assertTrue(summary["created_at"])
        self.assertTrue(summary["updated_at"])
        stored_session = repository.get_session_by_id(own_session_id, EMPLOYEE_ID)
        self.assertEqual(summary["updated_at"], stored_session["updated_at"])
        self.assertGreaterEqual(summary["updated_at"], summary["created_at"])
        self.assertEqual(set(summary), {
            "session_id", "source_title", "source_type", "status",
            "created_at", "updated_at", "message_count",
        })
        self.assertNotIn("snapshot", json.dumps(response.json()).casefold())
        self.assertNotIn(other.json()["session_id"], {
            session["session_id"] for session in sessions
        })

    def test_knowledge_listing_maps_all_five_categories_and_filters_metadata(self):
        items = {}
        for category, source_type in knowledge.CATEGORY_SOURCE_TYPES.items():
            metadata = {"source_url": "https://example.test/guide"} if category == "Public URL" else {}
            if category == "Video":
                metadata = {
                    "video": {"duration_seconds": 14.0, "width": 1920, "height": 1080},
                    "transcript": {"segments": [{"text": "must not be exposed"}]},
                }
            items[category] = self._save_source(
                source_type, f"{category} item", f"{category} complete knowledge.", metadata
            )

        for category, source in items.items():
            with self.subTest(category=category):
                response = self.client.get(
                    "/api/interview/v2/knowledge",
                    params={"category": category},
                    headers=self.employee,
                )
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual(body["category"], category)
                self.assertEqual([item["id"] for item in body["items"]], [source["id"]])
                self.assertEqual(body["items"][0]["source_type"], knowledge.CATEGORY_SOURCE_TYPES[category])
                self.assertNotIn("original_text", body["items"][0])
                if category == "Video":
                    self.assertNotIn("transcript", body["items"][0]["metadata"])

    def test_start_uses_exact_item_snapshot_and_persists_opening_question(self):
        self._save_source("Document", "Other", "Other source content.")
        selected_content = "  Selected complete document text.\n"
        source = self._save_source("Document", "Selected procedure", selected_content)
        provider = AsyncMock(return_value=_provider_response(_opening()))
        with patch(
            "integrations.groq_interview.create_chat_completion", new=provider
        ):
            response = self._start(source)

        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["selected_knowledge"]["id"], source["id"])
        self.assertEqual(body["opening_question"], "How do you check the valve?")
        self.assertEqual(body["status"], "in_progress")
        session = repository.get_session_by_id(body["session_id"], EMPLOYEE_ID)
        self.assertEqual(session["knowledge_source_id"], source["id"])
        self.assertEqual(session["source_content_snapshot"], selected_content)
        self.assertEqual(
            [item["content"] for item in repository.get_conversation_history(
                body["session_id"], EMPLOYEE_ID
            )],
            ["How do you check the valve?"],
        )

    def test_invalid_source_id_category_mismatch_and_empty_source_are_rejected(self):
        missing_id = str(uuid4())
        missing = self.client.post(
            "/api/interview/v2/sessions", headers=self.employee,
            json={"knowledge_source_id": missing_id, "source_category": "Docs"},
        )
        self.assertEqual(missing.status_code, 404)

        video = self._save_source("Video", "Video guide", "Video-only process.")
        mismatch = self._start(video, category="Docs")
        self.assertEqual(mismatch.status_code, 422)

        empty_id = str(uuid4())
        with knowledge_store._connection() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_sources
                    (id, title, source_type, original_text, created_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (empty_id, "Empty", "Document", "", "2026-01-01T00:00:00Z", "{}"),
            )
        empty = self.client.post(
            "/api/interview/v2/sessions", headers=self.employee,
            json={"knowledge_source_id": empty_id, "source_category": "Docs"},
        )
        self.assertEqual(empty.status_code, 422)

    def test_opening_provider_failure_is_sanitized_and_session_is_failed(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(side_effect=groq_interview.GroqInterviewRateLimitError(
            "private provider details"
        ))
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            response = self._start(source)

        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private", response.text)
        sessions = repository.list_employee_sessions(EMPLOYEE_ID)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["status"], "failed")

    def test_start_logs_original_sdk_error_and_preserves_sanitized_502(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        failure = RateLimitError(
            "private provider message with test-only-key",
            response=SimpleNamespace(
                status_code=429, request=SimpleNamespace(),
                headers={"x-request-id": "req_route_diagnostic_test"},
            ),
            body={"code": "insufficient_quota", "type": "insufficient_quota"},
        )
        client = MagicMock()
        client.chat.completions.create = AsyncMock(side_effect=failure)
        sdk = MagicMock()
        sdk.__aenter__ = AsyncMock(return_value=client)
        sdk.__aexit__ = AsyncMock(return_value=None)
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test-only-key",
            "GROQ_INTERVIEW_MODEL": "configured-test-model",
        }), patch(
            "integrations.groq_interview.AsyncOpenAI", return_value=sdk
        ), self.assertLogs(groq_interview.logger.name, level="WARNING") as captured:
            response = self._start(source)

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {
            "detail": "The interview provider could not complete the request."
        })
        self.assertEqual(len(captured.records), 1)
        event = captured.records[0].getMessage()
        for expected in (
            "exception_class=RateLimitError", "http_status=429",
            "provider_code=insufficient_quota", "provider_type=insufficient_quota",
            "request_id=req_route_diagnostic_test", "category=quota",
        ):
            self.assertIn(expected, event)
        for forbidden in ("private", "test-only-key", DOCUMENT_TEXT, EMPLOYEE_ANSWER):
            self.assertNotIn(forbidden, event)
            self.assertNotIn(forbidden, response.text)
        client.chat.completions.create.assert_awaited_once()

    def test_get_session_returns_ordered_messages_without_snapshot_content(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(side_effect=[
            _provider_response(_opening()),
            _provider_response(_opening("What do you do after checking the valve?")),
        ])
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            started = self._start(source)
            session_id = started.json()["session_id"]
            answered = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": EMPLOYEE_ANSWER},
            )
            self.assertEqual(answered.status_code, 201, answered.text)
            response = self.client.get(
                f"/api/interview/v2/sessions/{session_id}", headers=self.employee
            )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(
            [message["role"] for message in body["messages"]],
            ["assistant", "user", "assistant"],
        )
        self.assertEqual(
            [message["sequence_number"] for message in body["messages"]], [0, 1, 2]
        )
        self.assertNotIn("source_content_snapshot", body)
        self.assertNotIn("original_text", body["selected_knowledge"])

    def test_employee_ownership_is_enforced_for_session_messages_and_analysis(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(return_value=_provider_response(_opening()))
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            started = self._start(source)
        session_id = started.json()["session_id"]

        get_other = self.client.get(
            f"/api/interview/v2/sessions/{session_id}", headers=self.other_employee
        )
        answer_other = self.client.post(
            f"/api/interview/v2/sessions/{session_id}/messages",
            headers=self.other_employee,
            json={"answer_text": "Not authorized."},
        )
        analysis_other = self.client.post(
            f"/api/interview/v2/sessions/{session_id}/analysis",
            headers=self.other_employee,
        )
        delete_other = self.client.delete(
            f"/api/interview/v2/sessions/{session_id}", headers=self.other_employee
        )
        self.assertEqual(
            [get_other.status_code, answer_other.status_code,
             analysis_other.status_code, delete_other.status_code],
            [404] * 4,
        )

    def test_delete_session_cascades_records_and_preserves_knowledge_source(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(side_effect=[
            _provider_response(_opening()),
            _provider_response(_complete()),
        ])
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            started = self._start(source)
            session_id = started.json()["session_id"]
            completed = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": EMPLOYEE_ANSWER},
            )
        self.assertEqual(completed.status_code, 201, completed.text)
        repository.save_analysis(session_id, EMPLOYEE_ID, {"summary": "Saved analysis."})

        deleted = self.client.delete(
            f"/api/interview/v2/sessions/{session_id}", headers=self.employee
        )

        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get(
            f"/api/interview/v2/sessions/{session_id}", headers=self.employee
        ).status_code, 404)
        self.assertNotIn(session_id, {
            item["session_id"] for item in self.client.get(
                "/api/interview/v2/sessions", headers=self.employee
            ).json()["sessions"]
        })
        self.assertIsNotNone(knowledge_store.get_source(source["id"]))
        with knowledge_store._connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM interview_messages_v2 WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM interview_analyses_v2 WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0], 0)

    def test_answer_persists_once_after_provider_failure_retry(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(side_effect=[
            _provider_response(_opening()),
            groq_interview.GroqInterviewRateLimitError("private provider detail"),
            _provider_response(_opening("What happens when the reading is outside range?")),
        ])
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            started = self._start(source)
            session_id = started.json()["session_id"]
            failed = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": EMPLOYEE_ANSWER},
            )
            retried = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": EMPLOYEE_ANSWER},
            )

        self.assertEqual(failed.status_code, 502)
        self.assertNotIn("private", failed.text)
        self.assertEqual(retried.status_code, 201, retried.text)
        messages = repository.get_conversation_history(session_id, EMPLOYEE_ID)
        self.assertEqual([message["role"] for message in messages], ["assistant", "user", "assistant"])
        self.assertEqual(provider.await_count, 3)

    def test_completion_and_rejection_of_later_answers(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(side_effect=[
            _provider_response(_opening()),
            _provider_response(_complete()),
        ])
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            started = self._start(source)
            session_id = started.json()["session_id"]
            completed = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": EMPLOYEE_ANSWER},
            )
            later = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": "Another answer."},
            )

        self.assertEqual(completed.status_code, 201, completed.text)
        self.assertEqual(completed.json()["status"], "completed")
        self.assertEqual(completed.json()["interviewer_response"]["status"], "complete")
        self.assertEqual(later.status_code, 409)
        self.assertEqual(provider.await_count, 2)

    def test_analysis_requires_completion_and_reuses_saved_analysis(self):
        source = self._save_source("Document", "Procedure", DOCUMENT_TEXT)
        provider = AsyncMock(side_effect=[
            _provider_response(_opening()),
            _provider_response(_complete()),
            _provider_response(_analysis_payload()),
        ])
        with patch("integrations.groq_interview.create_chat_completion", new=provider):
            started = self._start(source)
            session_id = started.json()["session_id"]
            in_progress = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/analysis",
                headers=self.employee,
            )
            self.assertEqual(in_progress.status_code, 409)
            self.client.post(
                f"/api/interview/v2/sessions/{session_id}/messages",
                headers=self.employee,
                json={"answer_text": EMPLOYEE_ANSWER},
            )
            first = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/analysis",
                headers=self.employee,
            )
            second = self.client.post(
                f"/api/interview/v2/sessions/{session_id}/analysis",
                headers=self.employee,
            )

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(first.json()["analysis"]["executive_summary"]["classification"], "inference")
        self.assertEqual(provider.await_count, 3)
        self.assertIsNotNone(repository.get_analysis(session_id, EMPLOYEE_ID))

if __name__ == "__main__":
    unittest.main()
