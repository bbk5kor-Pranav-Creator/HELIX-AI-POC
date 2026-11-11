import json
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

from integrations import groq_interview


class GroqInterviewIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "GROQ_API_KEY": "test-only-key",
            "GROQ_INTERVIEW_MODEL": "configured-groq-model",
            "GROQ_PROXY_URL": "",
        }, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.request = SimpleNamespace()
        self.client = MagicMock()
        self.client.chat.completions.create = AsyncMock()
        self.sdk = MagicMock()
        self.sdk.__aenter__ = AsyncMock(return_value=self.client)
        self.sdk.__aexit__ = AsyncMock(return_value=None)

    def _patch_sdk(self):
        return patch(
            "integrations.groq_interview.AsyncOpenAI",
            return_value=self.sdk,
        )

    def _api_error(self, error_type, status_code, body=None):
        response = SimpleNamespace(
            status_code=status_code,
            request=self.request,
            headers={},
        )
        return error_type("private provider detail", response=response, body=body)

    async def test_missing_api_key_and_model_fail_before_client_creation(self):
        cases = (
            ({"GROQ_API_KEY": "", "GROQ_INTERVIEW_MODEL": "configured-model"}, "GROQ_API_KEY"),
            ({"GROQ_API_KEY": "test-only-key", "GROQ_INTERVIEW_MODEL": ""}, "GROQ_INTERVIEW_MODEL"),
        )
        for environment, expected in cases:
            with self.subTest(setting=expected), patch.dict(os.environ, environment), self._patch_sdk() as sdk:
                with self.assertRaises(groq_interview.GroqInterviewConfigurationError) as error:
                    await groq_interview.create_chat_completion([])
                self.assertIn(expected, str(error.exception))
                sdk.assert_not_called()

    async def test_success_uses_groq_endpoint_required_model_and_json_mode(self):
        response = SimpleNamespace(id="groq-completion")
        self.client.chat.completions.create.return_value = response
        messages = [{"role": "user", "content": "Return JSON."}]
        response_format = {"type": "json_object"}
        with self._patch_sdk() as sdk:
            result = await groq_interview.create_chat_completion(
                messages,
                response_format=response_format,
                max_completion_tokens=512,
                n=1,
            )

        self.assertIs(result, response)
        sdk.assert_called_once_with(
            api_key="test-only-key",
            base_url=groq_interview.GROQ_API_BASE_URL,
            timeout=groq_interview.DEFAULT_TIMEOUT_SECONDS,
            max_retries=groq_interview.DEFAULT_MAX_RETRIES,
        )
        self.client.chat.completions.create.assert_awaited_once_with(
            model="configured-groq-model",
            messages=messages,
            response_format=response_format,
            max_completion_tokens=512,
            n=1,
        )
        sent_options = self.client.chat.completions.create.await_args.kwargs
        self.assertNotIn("reasoning_format", sent_options)
        self.assertNotIn("include_reasoning", sent_options)
        self.assertEqual(
            groq_interview.GROQ_API_BASE_URL,
            "https://api.groq.com/openai/v1",
        )

    async def test_proxy_is_scoped_to_groq_async_client(self):
        async_http_client = MagicMock()
        with patch.dict(os.environ, {"GROQ_PROXY_URL": "http://proxy.test:3128"}), patch(
            "integrations.groq_interview.DefaultAsyncHttpxClient",
            return_value=async_http_client,
        ) as proxy_factory, self._patch_sdk() as sdk:
            await groq_interview.create_chat_completion([])

        proxy_factory.assert_called_once_with(
            proxy="http://proxy.test:3128", trust_env=False
        )
        self.assertIs(sdk.call_args.kwargs["http_client"], async_http_client)

    async def test_authentication_and_rate_limit_errors_are_sanitized(self):
        errors = (
            (AuthenticationError, 401, {}, groq_interview.GroqInterviewAuthenticationError),
            (RateLimitError, 429, {"code": "rate_limit_exceeded"}, groq_interview.GroqInterviewRateLimitError),
        )
        for error_type, status, body, expected in errors:
            with self.subTest(error=expected.__name__), self._patch_sdk():
                self.client.chat.completions.create.side_effect = self._api_error(
                    error_type, status, body
                )
                with self.assertLogs(groq_interview.logger.name, level="WARNING") as captured:
                    with self.assertRaises(expected) as raised:
                        await groq_interview.create_chat_completion([])
                self.assertNotIn("private", str(raised.exception))
                self.assertNotIn("test-only-key", " ".join(item.getMessage() for item in captured.records))

    async def test_quota_errors_have_distinct_application_error(self):
        self.client.chat.completions.create.side_effect = self._api_error(
            RateLimitError, 429, {"code": "insufficient_quota"}
        )
        with self._patch_sdk():
            with self.assertRaises(groq_interview.GroqInterviewQuotaError):
                await groq_interview.create_chat_completion([])

    async def test_timeout_and_connection_errors_are_mapped(self):
        cases = (
            (APITimeoutError(request=self.request), groq_interview.GroqInterviewTimeoutError),
            (APIConnectionError(request=self.request), groq_interview.GroqInterviewConnectionError),
        )
        for failure, expected in cases:
            with self.subTest(error=expected.__name__), self._patch_sdk():
                self.client.chat.completions.create.side_effect = failure
                with self.assertRaises(expected):
                    await groq_interview.create_chat_completion([])

    async def test_other_provider_errors_are_sanitized(self):
        self.client.chat.completions.create.side_effect = self._api_error(
            APIStatusError, 400, {"code": "invalid_request_error"}
        )
        with self._patch_sdk():
            with self.assertRaises(groq_interview.GroqInterviewProviderError) as error:
                await groq_interview.create_chat_completion([])
        self.assertEqual(error.exception.status_code, 400)
        self.assertNotIn("private", str(error.exception))

    async def test_http_400_diagnostic_includes_provider_message_and_identifiers(self):
        failure = APIStatusError(
            "fallback SDK message",
            response=SimpleNamespace(
                status_code=400,
                request=self.request,
                headers={"x-request-id": "req_groq_invalid_request_400"},
            ),
            body={"error": {
                "message": "Unsupported request parameter.",
                "code": "invalid_request_error",
                "type": "invalid_request_error",
            }},
        )
        self.client.chat.completions.create.side_effect = failure

        with self._patch_sdk(), self.assertLogs(
            groq_interview.logger.name, level="WARNING"
        ) as captured:
            with self.assertRaises(groq_interview.GroqInterviewProviderError):
                await groq_interview.create_chat_completion([])

        event = " ".join(record.getMessage() for record in captured.records)
        self.assertIn("http_status=400", event)
        self.assertIn("provider_message=Unsupported request parameter.", event)
        self.assertIn("provider_code=invalid_request_error", event)
        self.assertIn("provider_type=invalid_request_error", event)
        self.assertIn("request_id=req_groq_invalid_request_400", event)

    async def test_provider_message_redacts_credentials_and_request_content(self):
        source_text = "CONFIDENTIAL SOURCE: pressure sequence alpha bravo charlie."
        answer_text = "CONFIDENTIAL ANSWER: supervisor uses the sealed log."
        provider_message = (
            f"Invalid request contained {source_text}; {answer_text}; "
            "Authorization: Bearer gsk_secret_test_value."
        )
        failure = APIStatusError(
            provider_message,
            response=SimpleNamespace(
                status_code=400, request=self.request, headers={},
            ),
            body={"error": {
                "message": provider_message,
                "code": "invalid_request_error",
                "type": "invalid_request_error",
            }},
        )
        self.client.chat.completions.create.side_effect = failure
        messages = [
            {"role": "system", "content": "Confidential system prompt."},
            {"role": "user", "content": json.dumps({
                "source": source_text, "answer": answer_text,
            })},
        ]

        with self._patch_sdk(), self.assertLogs(
            groq_interview.logger.name, level="WARNING"
        ) as captured:
            with self.assertRaises(groq_interview.GroqInterviewProviderError):
                await groq_interview.create_chat_completion(messages)

        event = " ".join(record.getMessage() for record in captured.records)
        for secret in (
            source_text,
            answer_text,
            "gsk_secret_test_value",
            "Authorization: Bearer",
            "Confidential system prompt.",
        ):
            self.assertNotIn(secret, event)
        self.assertIn("provider_message=", event)

    async def test_bad_proxy_configuration_fails_clearly(self):
        with patch.dict(os.environ, {"GROQ_PROXY_URL": "not-a-url"}), self._patch_sdk() as sdk:
            with self.assertRaises(groq_interview.GroqInterviewConfigurationError):
                await groq_interview.create_chat_completion([])
        sdk.assert_not_called()


if __name__ == "__main__":
    unittest.main()
