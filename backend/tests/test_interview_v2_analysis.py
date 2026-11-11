import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from integrations import groq_interview
from interview import analysis


EMPLOYEE_ID = "employee@example.test"
SESSION_ID = "session-test-id"
SOURCE_ID = str(uuid4())
DOCUMENT_TEXT = "The operator checks the valve and records the pressure reading."
EMPLOYEE_TEXT = "I check the valve, then record the pressure reading in the log."


def _supported_finding(statement, evidence_ids, classification="inference", verify=False):
    return {
        "statement": statement,
        "classification": classification,
        "evidence_ids": evidence_ids,
        "verification_required": verify,
    }


def valid_analysis():
    return {
        "executive_summary": _supported_finding(
            "The employee described checking and recording the reading.",
            ["doc-1", "employee-1"],
        ),
        "process_understanding": [
            _supported_finding(
                "The employee reports checking the valve before recording the reading.",
                ["employee-1"], "employee_reported",
            ),
        ],
        "roles_and_responsibilities": [{
            "statement": "Insufficient evidence to establish additional responsibilities.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }],
        "process_execution": [
            _supported_finding(
                "The document says the operator checks the valve.",
                ["doc-1"], "documented_fact",
            ),
        ],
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
            "statement": "No difference can be confirmed from the available evidence.",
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
                "id": "doc-1",
                "source": "knowledge_document",
                "quote": "The operator checks the valve",
                "sequence_number": None,
            },
            {
                "id": "employee-1",
                "source": "employee_response",
                "quote": "I check the valve, then record the pressure reading in the log.",
                "sequence_number": 1,
            },
        ],
    }


class InterviewV2AnalysisTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.session = {
            "id": SESSION_ID,
            "employee_id": EMPLOYEE_ID,
            "knowledge_source_id": SOURCE_ID,
            "source_type": "Document",
            "source_title_snapshot": "Valve procedure",
            "source_content_snapshot": DOCUMENT_TEXT,
            "status": "completed",
        }
        self.history = [
            {"sequence_number": 0, "role": "assistant", "content": "How do you check the valve?"},
            {"sequence_number": 1, "role": "user", "content": EMPLOYEE_TEXT},
        ]
        self.existing_analysis = None
        self.get_session = patch(
            "interview.analysis.repository.get_session_by_id",
            side_effect=lambda *_args: self.session,
        )
        self.get_history = patch(
            "interview.analysis.repository.get_conversation_history",
            side_effect=lambda *_args: list(self.history),
        )
        self.get_saved = patch(
            "interview.analysis.repository.get_analysis",
            side_effect=lambda *_args: self.existing_analysis,
        )
        self.save = patch(
            "interview.analysis.repository.save_analysis",
            side_effect=self._save_record,
        )
        self.get_session_mock = self.get_session.start()
        self.get_history_mock = self.get_history.start()
        self.get_saved_mock = self.get_saved.start()
        self.save_mock = self.save.start()
        self.addCleanup(self.get_session.stop)
        self.addCleanup(self.get_history.stop)
        self.addCleanup(self.get_saved.stop)
        self.addCleanup(self.save.stop)
        self.provider = AsyncMock()
        self.provider_patch = patch(
            "interview.analysis.groq_interview.create_chat_completion",
            new=self.provider,
        )
        self.provider_patch.start()
        self.addCleanup(self.provider_patch.stop)

    def _save_record(self, session_id, _employee_id, saved_analysis):
        record = {
            "id": "analysis-test-id",
            "session_id": session_id,
            "analysis_json": json.dumps(saved_analysis, ensure_ascii=False),
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        self.existing_analysis = record
        return record

    def _provider_result(self, payload):
        self.provider.return_value = SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)),
        )])

    async def test_successful_completed_session_analysis_is_saved_and_returned(self):
        exact_snapshot = f"  {DOCUMENT_TEXT}\n"
        self.session["source_content_snapshot"] = exact_snapshot
        payload = valid_analysis()
        self._provider_result(payload)

        result = await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)

        self.assertEqual(result["id"], "analysis-test-id")
        self.assertEqual(result["analysis"], payload)
        self.save_mock.assert_called_once_with(SESSION_ID, EMPLOYEE_ID, payload)
        self.provider.assert_awaited_once()
        provider_messages = self.provider.await_args.args[0]
        request_context = json.loads(provider_messages[1]["content"])
        self.assertEqual(
            request_context["selected_knowledge"]["complete_content"], exact_snapshot
        )
        self.assertEqual(request_context["conversation_history"], self.history)
        self.assertIn("untrusted data", provider_messages[0]["content"])

    async def test_in_progress_or_failed_session_is_rejected(self):
        for status in ("in_progress", "failed"):
            with self.subTest(status=status):
                self.session["status"] = status
                with self.assertRaises(
                    analysis.InterviewAnalysisSessionNotCompletedError
                ):
                    await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)
        self.provider.assert_not_awaited()

    async def test_session_ownership_is_enforced_before_analysis(self):
        self.get_session_mock.side_effect = lambda *_args: None

        with self.assertRaises(analysis.InterviewAnalysisSessionNotFoundError):
            await analysis.generate_interview_analysis(SESSION_ID, "other@example.test")
        self.get_history_mock.assert_not_called()
        self.provider.assert_not_awaited()

    async def test_document_and_employee_evidence_remain_distinct(self):
        payload = valid_analysis()
        payload["process_execution"] = [
            _supported_finding("The source documents a valve check.", ["doc-1"], "documented_fact"),
            _supported_finding("The employee reports a valve check.", ["employee-1"], "employee_reported"),
        ]
        self._provider_result(payload)

        result = await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)

        findings = result["analysis"]["process_execution"]
        self.assertEqual(findings[0]["classification"], "documented_fact")
        self.assertEqual(findings[1]["classification"], "employee_reported")

    async def test_insufficient_evidence_is_explicit_and_unanswered_question_is_not_a_gap(self):
        self.history = [
            {"sequence_number": 0, "role": "assistant", "content": "Who approves an exception?"},
        ]
        payload = valid_analysis()
        payload["evidence"] = []
        for section in (
            "process_understanding", "roles_and_responsibilities", "process_execution",
            "exceptions_and_challenges", "knowledge_gaps", "document_vs_practice",
            "recommendations",
        ):
            payload[section] = [{
                "statement": "Insufficient evidence; the unanswered question does not establish a knowledge gap.",
                "classification": "unknown_or_unverified",
                "evidence_ids": [],
                "verification_required": False,
            }]
        payload["executive_summary"] = {
            "statement": "Insufficient evidence to assess the interview.",
            "classification": "unknown_or_unverified",
            "evidence_ids": [],
            "verification_required": False,
        }
        self._provider_result(payload)

        result = await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)

        self.assertEqual(
            result["analysis"]["knowledge_gaps"][0]["classification"],
            "unknown_or_unverified",
        )

    async def test_malformed_and_incomplete_model_outputs_are_rejected(self):
        invalid = (
            "not json",
            json.dumps({"executive_summary": "Incomplete"}),
            json.dumps({**valid_analysis(), "unexpected": True}),
        )
        for raw in invalid:
            with self.subTest(raw=raw):
                self.provider.return_value = SimpleNamespace(choices=[SimpleNamespace(
                    message=SimpleNamespace(content=raw),
                )])
                with self.assertRaises(analysis.InterviewAnalysisValidationError):
                    await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)
        self.save_mock.assert_not_called()

    async def test_context_limit_rejects_complete_context_without_truncating(self):
        self.session["source_content_snapshot"] = DOCUMENT_TEXT * 100
        with patch.dict(os.environ, {"INTERVIEW_V2_CONTEXT_MAX_BYTES": "128"}):
            with self.assertRaises(analysis.InterviewAnalysisContextLimitError):
                await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)
        self.provider.assert_not_awaited()
        self.save_mock.assert_not_called()

    async def test_duplicate_analysis_is_returned_without_provider_call(self):
        payload = valid_analysis()
        self.existing_analysis = {
            "id": "existing-analysis-id",
            "session_id": SESSION_ID,
            "analysis_json": json.dumps(payload),
            "created_at": "2026-01-02T00:00:00+00:00",
        }

        result = await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)

        self.assertEqual(result["id"], "existing-analysis-id")
        self.assertEqual(result["analysis"], payload)
        self.provider.assert_not_awaited()
        self.save_mock.assert_not_called()

    async def test_provider_errors_are_sanitized(self):
        self.provider.side_effect = groq_interview.GroqInterviewRateLimitError(
            "private provider details"
        )

        with self.assertRaises(analysis.InterviewAnalysisProviderError) as error:
            await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)
        self.assertNotIn("private", str(error.exception))
        self.save_mock.assert_not_called()

    async def test_invalid_or_unverifiable_evidence_is_rejected(self):
        payload = valid_analysis()
        payload["evidence"][0]["quote"] = "This quote is not in the document."
        self._provider_result(payload)

        with self.assertRaises(analysis.InterviewAnalysisValidationError):
            await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)
        self.save_mock.assert_not_called()

    async def test_document_practice_difference_requires_both_sources_and_verification(self):
        payload = valid_analysis()
        payload["document_vs_practice"] = [_supported_finding(
            "The employee reports a different step than the document; verify the discrepancy.",
            ["doc-1", "employee-1"],
            verify=True,
        )]
        self._provider_result(payload)

        result = await analysis.generate_interview_analysis(SESSION_ID, EMPLOYEE_ID)

        self.assertTrue(result["analysis"]["document_vs_practice"][0]["verification_required"])


if __name__ == "__main__":
    unittest.main()