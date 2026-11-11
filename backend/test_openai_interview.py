import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)

from integrations import openai_interview


class OpenAIInterviewIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "test-only-key",
        }, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.request = SimpleNamespace()
        self.client = MagicMock()
        self.client.chat.completions.create = AsyncMock()
        self.client.responses.create = AsyncMock()
        self.sdk = MagicMock()
        self.sdk.__aenter__ = AsyncMock(return_value=self.client)
        self.sdk.__aexit__ = AsyncMock(return_value=None)

    def _patch_sdk(self):
        return patch(
            "integrations.openai_interview.AsyncOpenAI",
            return_value=self.sdk,
        )

    def _api_error(self, error_type, status_code):
        response = SimpleNamespace(
            status_code=status_code,
            request=self.request,
            headers={},
        )
        return error_type("private provider detail", response=response, body=None)

    async def test_missing_api_key_fails_before_client_creation(self):
        with patch.dict(os.environ, {}, clear=True), self._patch_sdk() as sdk:
            with self.assertRaises(
                openai_interview.OpenAIInterviewConfigurationError
            ):
                await openai_interview.create_chat_completion([])
        sdk.assert_not_called()

    async def test_successful_request_uses_configured_model_and_standard_endpoint(self):
        response = SimpleNamespace(id="completion-test")
        self.client.chat.completions.create.return_value = response
        with patch.dict(os.environ, {
            "OPENAI_INTERVIEW_MODEL": "gpt-4.1-test",
            "OPENAI_INTERVIEW_TIMEOUT": "25.5",
            "OPENAI_INTERVIEW_MAX_RETRIES": "4",
        }), self._patch_sdk() as sdk:
            result = await openai_interview.create_chat_completion(
                [{"role": "user", "content": "Hello"}], temperature=0.1
            )

        self.assertIs(result, response)
        sdk.assert_called_once_with(
            api_key="test-only-key", timeout=25.5, max_retries=4
        )
        self.assertNotIn("base_url", sdk.call_args.kwargs)
        self.client.chat.completions.create.assert_awaited_once_with(
            model="gpt-4.1-test",
            messages=[{"role": "user", "content": "Hello"}],
            temperature=0.1,
        )

    async def test_defaults_to_gpt_4_1_and_sdk_retry_default(self):
        with self._patch_sdk() as sdk:
            await openai_interview.create_chat_completion([])
        sdk.assert_called_once_with(
            api_key="test-only-key",
            timeout=openai_interview.DEFAULT_TIMEOUT_SECONDS,
            max_retries=openai_interview.DEFAULT_MAX_RETRIES,
        )
        self.assertEqual(openai_interview.DEFAULT_MODEL, "gpt-4.1")
        self.assertEqual(
            self.client.chat.completions.create.await_args.kwargs["model"],
            "gpt-4.1",
        )

    async def test_authentication_error_is_sanitized(self):
        self.client.chat.completions.create.side_effect = self._api_error(
            AuthenticationError, 401
        )
        with self._patch_sdk():
            with self.assertRaises(
                openai_interview.OpenAIInterviewAuthenticationError
            ) as error:
                await openai_interview.create_chat_completion([])
        self.assertNotIn("private", str(error.exception))

    async def test_rate_limit_error_is_sanitized(self):
        self.client.chat.completions.create.side_effect = self._api_error(
            RateLimitError, 429
        )
        with self._patch_sdk():
            with self.assertRaises(
                openai_interview.OpenAIInterviewRateLimitError
            ) as error:
                await openai_interview.create_chat_completion([])
        self.assertNotIn("private", str(error.exception))

    async def test_timeout_and_network_errors_are_reported_clearly(self):
        failures = (
            (APITimeoutError(request=self.request), openai_interview.OpenAIInterviewTimeoutError),
            (APIConnectionError(request=self.request), openai_interview.OpenAIInterviewConnectionError),
        )
        for failure, expected_error in failures:
            with self.subTest(error=expected_error.__name__), self._patch_sdk():
                self.client.chat.completions.create.side_effect = failure
                with self.assertRaises(expected_error) as error:
                    await openai_interview.create_chat_completion([])
                self.assertNotIn("test-only-key", str(error.exception))

    async def test_other_api_errors_expose_status_without_response_body(self):
        self.client.chat.completions.create.side_effect = self._api_error(
            APIStatusError, 500
        )
        with self._patch_sdk():
            with self.assertRaises(
                openai_interview.OpenAIInterviewProviderError
            ) as error:
                await openai_interview.create_chat_completion([])
        self.assertEqual(error.exception.status_code, 500)
        self.assertNotIn("private", str(error.exception))

    async def test_connectivity_check_makes_minimal_responses_request(self):
        with self._patch_sdk():
            self.assertTrue(await openai_interview.check_connectivity())
        self.client.responses.create.assert_awaited_once_with(
            model="gpt-4.1",
            input="Reply OK.",
            max_output_tokens=1,
        )

    async def test_sdk_failure_emits_safe_diagnostics_before_sanitization(self):
        failure = RateLimitError(
            "private provider message with test-only-key and employee answer",
            response=SimpleNamespace(
                status_code=429, request=self.request,
                headers={"x-request-id": "req_diagnostic_test"},
            ),
            body={
                "code": "insufficient_quota", "type": "insufficient_quota",
                "message": "private provider body",
            },
        )
        self.client.chat.completions.create.side_effect = failure
        with self._patch_sdk(), self.assertLogs(
            openai_interview.logger.name, level="WARNING"
        ) as captured:
            with self.assertRaises(openai_interview.OpenAIInterviewRateLimitError):
                await openai_interview.create_chat_completion([
                    {"role": "user", "content": "private knowledge and employee answer"}
                ])
        self.assertEqual(len(captured.records), 1)
        event = captured.records[0].getMessage()
        for expected in (
            "exception_class=RateLimitError", "http_status=429",
            "provider_code=insufficient_quota", "provider_type=insufficient_quota",
            "request_id=req_diagnostic_test", "category=rate_limit",
        ):
            self.assertIn(expected, event)
        for forbidden in (
            "test-only-key", "private", "employee answer", "headers", "x-request-id",
        ):
            self.assertNotIn(forbidden, event)
        self.assertIsNone(captured.records[0].exc_info)

    async def test_unknown_provider_fields_are_not_logged_as_free_text(self):
        failure = APIStatusError(
            "private response", response=SimpleNamespace(
                status_code=400, request=self.request,
                headers={"x-request-id": "private arbitrary request metadata"},
            ),
            body={"code": "test-only-key", "type": "private knowledge content"},
        )
        self.client.chat.completions.create.side_effect = failure
        with self._patch_sdk(), self.assertLogs(
            openai_interview.logger.name, level="WARNING"
        ) as captured:
            with self.assertRaises(openai_interview.OpenAIInterviewProviderError):
                await openai_interview.create_chat_completion([])
        event = captured.records[0].getMessage()
        self.assertIn("provider_code=redacted provider_type=redacted", event)
        self.assertIn("request_id=None", event)
        self.assertNotIn("test-only-key", event)
        self.assertNotIn("private", event)

    async def test_non_http_failures_also_emit_diagnostics(self):
        for failure, expected, category in (
            (APITimeoutError(request=self.request), openai_interview.OpenAIInterviewTimeoutError, "timeout"),
            (APIConnectionError(request=self.request), openai_interview.OpenAIInterviewConnectionError, "connection"),
            (RuntimeError("private request details"), RuntimeError, "unexpected"),
        ):
            with self.subTest(category=category), self._patch_sdk(), self.assertLogs(
                openai_interview.logger.name, level="WARNING"
            ) as captured:
                self.client.chat.completions.create.side_effect = failure
                with self.assertRaises(expected):
                    await openai_interview.create_chat_completion([])
            event = captured.records[0].getMessage()
            self.assertIn(f"category={category}", event)
            self.assertIn("http_status=None", event)
            self.assertNotIn("private", event)


if __name__ == "__main__":
    unittest.main()