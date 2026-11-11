import logging
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    RateLimitError,
)


DEFAULT_MODEL = "gpt-4.1"
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 2
logger = logging.getLogger("uvicorn.error.openai_interview")
logger.setLevel(logging.INFO)
SAFE_PROVIDER_IDENTIFIERS = frozenset({
    "invalid_request_error", "authentication_error", "permission_error",
    "rate_limit_error", "rate_limit_exceeded", "insufficient_quota",
    "invalid_api_key", "model_not_found", "invalid_model", "model_not_supported",
    "invalid_value", "invalid_parameter", "unsupported_parameter",
    "unsupported_value", "context_length_exceeded", "server_error",
    "internal_error", "service_unavailable", "permission_denied", "not_found",
    "billing_hard_limit_reached", "billing_not_active", "account_deactivated",
    "organization_deactivated", "budget_exceeded", "request_timeout",
    "tokens", "requests",
})


def _safe_provider_identifier(value) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) and value in SAFE_PROVIDER_IDENTIFIERS else "redacted"


def _log_provider_failure(error: Exception, category: str) -> None:
    status = getattr(error, "status_code", None)
    if type(status) is not int or not 100 <= status <= 599:
        status = None
    request_id = getattr(error, "request_id", None)
    if not isinstance(request_id, str) or not re.fullmatch(
        r"req_[A-Za-z0-9_-]{1,128}", request_id
    ):
        request_id = None
    logger.warning(
        "OpenAI interview failure exception_class=%s http_status=%s "
        "provider_code=%s provider_type=%s request_id=%s category=%s",
        type(error).__name__, status,
        _safe_provider_identifier(getattr(error, "code", None)),
        _safe_provider_identifier(getattr(error, "type", None)),
        request_id, category,
    )


class OpenAIInterviewError(RuntimeError):
    """Base error for the interview provider integration."""


class OpenAIInterviewConfigurationError(OpenAIInterviewError):
    """Required OpenAI configuration is missing or invalid."""


class OpenAIInterviewAuthenticationError(OpenAIInterviewError):
    """OpenAI rejected the configured credentials."""


class OpenAIInterviewRateLimitError(OpenAIInterviewError):
    """OpenAI rate-limited the interview request."""


class OpenAIInterviewTimeoutError(OpenAIInterviewError):
    """An interview request timed out."""


class OpenAIInterviewConnectionError(OpenAIInterviewError):
    """An interview request could not connect to OpenAI."""


class OpenAIInterviewProviderError(OpenAIInterviewError):
    """OpenAI returned an API error other than authentication or rate limiting."""

    def __init__(self, status_code: int):
        super().__init__(f"OpenAI interview request failed (HTTP {status_code}).")
        self.status_code = status_code


@dataclass(frozen=True)
class _Settings:
    api_key: str
    model: str
    timeout: float
    max_retries: int


def _settings() -> _Settings:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise OpenAIInterviewConfigurationError(
            "OpenAI interview integration is not configured."
        )

    model = os.getenv("OPENAI_INTERVIEW_MODEL", DEFAULT_MODEL).strip()
    if not model:
        raise OpenAIInterviewConfigurationError(
            "OPENAI_INTERVIEW_MODEL must not be blank."
        )

    raw_timeout = os.getenv(
        "OPENAI_INTERVIEW_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS)
    )
    try:
        timeout = float(raw_timeout)
    except ValueError:
        raise OpenAIInterviewConfigurationError(
            "OPENAI_INTERVIEW_TIMEOUT must be a positive number of seconds."
        ) from None
    if not math.isfinite(timeout) or timeout <= 0:
        raise OpenAIInterviewConfigurationError(
            "OPENAI_INTERVIEW_TIMEOUT must be a positive number of seconds."
        )

    raw_retries = os.getenv(
        "OPENAI_INTERVIEW_MAX_RETRIES", str(DEFAULT_MAX_RETRIES)
    )
    try:
        max_retries = int(raw_retries)
    except ValueError:
        raise OpenAIInterviewConfigurationError(
            "OPENAI_INTERVIEW_MAX_RETRIES must be a non-negative integer."
        ) from None
    if max_retries < 0:
        raise OpenAIInterviewConfigurationError(
            "OPENAI_INTERVIEW_MAX_RETRIES must be a non-negative integer."
        )

    return _Settings(api_key, model, timeout, max_retries)


async def _request(operation):
    try:
        settings = _settings()
        async with AsyncOpenAI(
            api_key=settings.api_key,
            timeout=settings.timeout,
            max_retries=settings.max_retries,
        ) as client:
            return await operation(client, settings.model)
    except OpenAIInterviewConfigurationError as error:
        _log_provider_failure(error, "configuration")
        raise
    except AuthenticationError as error:
        _log_provider_failure(error, "authentication")
        raise OpenAIInterviewAuthenticationError(
            "OpenAI rejected the configured credentials."
        ) from None
    except RateLimitError as error:
        _log_provider_failure(error, "rate_limit")
        raise OpenAIInterviewRateLimitError(
            "OpenAI interview request was rate-limited."
        ) from None
    except APITimeoutError as error:
        _log_provider_failure(error, "timeout")
        raise OpenAIInterviewTimeoutError(
            "OpenAI interview request timed out."
        ) from None
    except APIConnectionError as error:
        _log_provider_failure(error, "connection")
        raise OpenAIInterviewConnectionError(
            "Unable to connect to OpenAI for the interview request."
        ) from None
    except APIStatusError as error:
        _log_provider_failure(error, "api_status")
        raise OpenAIInterviewProviderError(error.status_code) from None
    except Exception as error:
        _log_provider_failure(error, "unexpected")
        raise


async def create_chat_completion(
    messages: Sequence[Mapping[str, Any]], **request_options: Any
):
    """Create a chat completion using the configured interview model."""
    return await _request(
        lambda client, model: client.chat.completions.create(
            model=model,
            messages=messages,
            **request_options,
        )
    )


async def check_connectivity() -> bool:
    """Verify provider connectivity with a minimal Responses API request."""
    await _request(
        lambda client, model: client.responses.create(
            model=model,
            input="Reply OK.",
            max_output_tokens=1,
        )
    )
    return True
