import json
import logging
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    DefaultAsyncHttpxClient,
    RateLimitError,
)


GROQ_API_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 2
QUOTA_ERROR_CODES = frozenset({
    "insufficient_quota", "billing_hard_limit_reached", "billing_not_active",
    "budget_exceeded",
})
SAFE_PROVIDER_IDENTIFIERS = frozenset({
    "invalid_request_error", "authentication_error", "permission_error",
    "rate_limit_error", "rate_limit_exceeded", "insufficient_quota",
    "invalid_api_key", "model_not_found", "invalid_model", "model_not_supported",
    "invalid_value", "invalid_parameter", "unsupported_parameter",
    "unsupported_value", "context_length_exceeded", "server_error",
    "internal_error", "service_unavailable", "permission_denied", "not_found",
    "billing_hard_limit_reached", "billing_not_active", "account_deactivated",
    "organization_deactivated", "budget_exceeded", "request_timeout",
})
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")
_URL = re.compile(r"(?i)\bhttps?://[^\s\]\[()<>]+")
_AUTH_VALUE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|x-api-key|api[_-]?key|password|token)"
    r"\b\s*[:=]\s*(?:bearer\s+)?[^\s,;]+"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*")
_GROQ_KEY = re.compile(r"\bgsk_[A-Za-z0-9_-]{8,}\b")
logger = logging.getLogger("uvicorn.error.groq_interview")
logger.setLevel(logging.INFO)


class GroqInterviewError(RuntimeError):
    """Base error for Groq interview provider failures."""


class GroqInterviewConfigurationError(GroqInterviewError):
    """Required Groq interview configuration is missing or invalid."""


class GroqInterviewAuthenticationError(GroqInterviewError):
    """Groq rejected the configured credentials."""


class GroqInterviewRateLimitError(GroqInterviewError):
    """Groq rate-limited the interview request."""


class GroqInterviewQuotaError(GroqInterviewError):
    """The Groq account or model quota is unavailable."""


class GroqInterviewTimeoutError(GroqInterviewError):
    """A Groq interview request timed out."""


class GroqInterviewConnectionError(GroqInterviewError):
    """A Groq interview request could not connect."""


class GroqInterviewProviderError(GroqInterviewError):
    """Groq returned an API error not covered by a more specific category."""

    def __init__(self, status_code: int | None):
        super().__init__("Groq interview request failed.")
        self.status_code = status_code


@dataclass(frozen=True)
class _Settings:
    api_key: str
    model: str
    timeout: float
    max_retries: int
    proxy_url: str | None


def _settings() -> _Settings:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise GroqInterviewConfigurationError(
            "GROQ_API_KEY is required for interview generation."
        )

    model = os.getenv("GROQ_INTERVIEW_MODEL", "").strip()
    if not model:
        raise GroqInterviewConfigurationError(
            "GROQ_INTERVIEW_MODEL must name an enabled Groq model."
        )

    try:
        timeout = float(os.getenv(
            "GROQ_INTERVIEW_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS)
        ))
    except ValueError:
        raise GroqInterviewConfigurationError(
            "GROQ_INTERVIEW_TIMEOUT must be a positive number of seconds."
        ) from None
    if not math.isfinite(timeout) or timeout <= 0:
        raise GroqInterviewConfigurationError(
            "GROQ_INTERVIEW_TIMEOUT must be a positive number of seconds."
        )

    try:
        max_retries = int(os.getenv(
            "GROQ_INTERVIEW_MAX_RETRIES", str(DEFAULT_MAX_RETRIES)
        ))
    except ValueError:
        raise GroqInterviewConfigurationError(
            "GROQ_INTERVIEW_MAX_RETRIES must be a non-negative integer."
        ) from None
    if max_retries < 0:
        raise GroqInterviewConfigurationError(
            "GROQ_INTERVIEW_MAX_RETRIES must be a non-negative integer."
        )

    proxy_url = os.getenv("GROQ_PROXY_URL", "").strip() or None
    if proxy_url is not None:
        try:
            parsed = urlsplit(proxy_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError
            parsed.port
        except ValueError:
            raise GroqInterviewConfigurationError(
                "GROQ_PROXY_URL must be a valid HTTP(S) proxy URL."
            ) from None

    return _Settings(api_key, model, timeout, max_retries, proxy_url)


def _safe_identifier(value) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) and value in SAFE_PROVIDER_IDENTIFIERS else "redacted"


def _provider_code(error: Exception):
    code = getattr(error, "code", None)
    if code is not None:
        return code
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        detail = body.get("error")
        if isinstance(detail, dict):
            return detail.get("code")
        return body.get("code")
    return None


def _provider_type(error: Exception):
    error_type = getattr(error, "type", None)
    if error_type is not None:
        return error_type
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        detail = body.get("error")
        if isinstance(detail, dict):
            return detail.get("type")
        return body.get("type")
    return None


def _provider_message(error: Exception) -> str:
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        detail = body.get("error")
        if isinstance(detail, dict):
            message = detail.get("message")
            if isinstance(message, str) and message.strip():
                return message
        message = body.get("message")
        if isinstance(message, str) and message.strip():
            return message
    message = getattr(error, "message", None)
    if isinstance(message, str) and message.strip():
        return message
    return str(error)


def _request_text_values(value):
    if isinstance(value, str):
        yield value
        try:
            decoded = json.loads(value)
        except (json.JSONDecodeError, TypeError, ValueError):
            return
        if decoded != value:
            yield from _request_text_values(decoded)
    elif isinstance(value, Mapping):
        for nested in value.values():
            yield from _request_text_values(nested)
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        for nested in value:
            yield from _request_text_values(nested)


def _sanitize_provider_message(message: str, request_messages) -> str:
    message = _CONTROL_CHARS.sub(" ", message)
    message = " ".join(message.split())
    for request_message in request_messages:
        for content in _request_text_values(request_message):
            content = " ".join(content.split())
            if content and content.casefold() in message.casefold():
                return "[provider message redacted because it echoed request content]"
    message = _AUTH_VALUE.sub(r"\1=[redacted]", message)
    message = _BEARER.sub("Bearer [redacted]", message)
    message = _GROQ_KEY.sub("[redacted]", message)
    message = _URL.sub("[url redacted]", message)
    return message[:320]


def _log_failure(error: Exception, category: str, request_messages=()) -> None:
    status = getattr(error, "status_code", None)
    if type(status) is not int or not 100 <= status <= 599:
        status = None
    request_id = getattr(error, "request_id", None)
    if not isinstance(request_id, str) or not re.fullmatch(
        r"req_[A-Za-z0-9_-]{1,128}", request_id
    ):
        request_id = None
    provider_message = (
        "[redacted]" if category == "quota"
        else _sanitize_provider_message(_provider_message(error), request_messages)
    )
    logger.warning(
        "Groq interview failure exception_class=%s http_status=%s "
        "provider_message=%s provider_code=%s provider_type=%s "
        "request_id=%s category=%s",
        type(error).__name__, status,
        provider_message,
        _safe_identifier(_provider_code(error)),
        _safe_identifier(_provider_type(error)),
        request_id, category,
    )


def _client_options(settings: _Settings) -> dict:
    options = {
        "api_key": settings.api_key,
        "base_url": GROQ_API_BASE_URL,
        "timeout": settings.timeout,
        "max_retries": settings.max_retries,
    }
    if settings.proxy_url:
        options["http_client"] = DefaultAsyncHttpxClient(
            proxy=settings.proxy_url,
            trust_env=False,
        )
    return options


async def _request(operation, request_messages=()):
    try:
        settings = _settings()
        async with AsyncOpenAI(**_client_options(settings)) as client:
            return await operation(client, settings.model)
    except GroqInterviewConfigurationError as error:
        _log_failure(error, "configuration", request_messages)
        raise
    except AuthenticationError as error:
        _log_failure(error, "authentication", request_messages)
        raise GroqInterviewAuthenticationError(
            "Groq rejected the configured interview credentials."
        ) from None
    except RateLimitError as error:
        code = _provider_code(error)
        _log_failure(
            error, "quota" if code in QUOTA_ERROR_CODES else "rate_limit",
            request_messages,
        )
        if code in QUOTA_ERROR_CODES:
            raise GroqInterviewQuotaError(
                "Groq interview quota is unavailable."
            ) from None
        raise GroqInterviewRateLimitError(
            "Groq interview request was rate-limited."
        ) from None
    except APITimeoutError as error:
        _log_failure(error, "timeout", request_messages)
        raise GroqInterviewTimeoutError(
            "Groq interview request timed out."
        ) from None
    except APIConnectionError as error:
        _log_failure(error, "connection", request_messages)
        raise GroqInterviewConnectionError(
            "Unable to connect to Groq for the interview request."
        ) from None
    except APIStatusError as error:
        code = _provider_code(error)
        _log_failure(
            error, "quota" if code in QUOTA_ERROR_CODES else "api_status",
            request_messages,
        )
        if code in QUOTA_ERROR_CODES or error.status_code == 402:
            raise GroqInterviewQuotaError(
                "Groq interview quota is unavailable."
            ) from None
        raise GroqInterviewProviderError(error.status_code) from None
    except Exception as error:
        _log_failure(error, "unexpected", request_messages)
        raise


async def create_chat_completion(
    messages: Sequence[Mapping[str, Any]], **request_options: Any
):
    """Create a chat completion with the required configured Groq model."""
    return await _request(
        lambda client, model: client.chat.completions.create(
            model=model,
            messages=messages,
            **request_options,
        ),
        request_messages=messages,
    )