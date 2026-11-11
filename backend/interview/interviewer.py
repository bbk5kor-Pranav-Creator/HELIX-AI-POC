import json
import os
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator, model_validator

from integrations import groq_interview
from interview import repository
from interview.prompts import INTERVIEW_SYSTEM_PROMPT, build_interview_context
from interview.schemas import InterviewMessageInput


DEFAULT_CONTEXT_MAX_BYTES = 300_000
DEFAULT_MAX_OUTPUT_TOKENS = 512
MAX_OUTPUT_TOKENS = 4_096


class InterviewEngineError(RuntimeError):
    """Base error for adaptive interviewer failures."""


class InterviewSessionUnavailableError(InterviewEngineError):
    """The session is missing, not owned, or not available for interviewing."""


class InterviewKnowledgeError(InterviewEngineError):
    """The session does not contain one complete selected knowledge snapshot."""


class InterviewConversationStateError(InterviewEngineError):
    """The saved conversation is not ready for another interviewer turn."""


class InterviewContextLimitError(InterviewEngineError):
    """The complete selected source and conversation exceed the context budget."""


class InterviewOutputValidationError(InterviewEngineError):
    """The model response is not a valid single interviewer turn."""


class InterviewProviderError(InterviewEngineError):
    """The interview provider request failed; provider details are withheld."""


class InterviewerConfigError(InterviewEngineError):
    """An interviewer context or output configuration value is invalid."""


class InterviewTurnOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    status: Literal["continue", "complete"]
    question: str | None
    completion_message: str | None
    ready_for_analysis: StrictBool

    @field_validator("question")
    @classmethod
    def validate_single_question(cls, value: str | None) -> str | None:
        if value is not None and (
            not value or not value.endswith("?") or value.count("?") != 1
        ):
            raise ValueError("Continue turns require exactly one question.")
        return value

    @field_validator("completion_message")
    @classmethod
    def validate_completion_message(cls, value: str | None) -> str | None:
        if value is not None and (not value or len(value) > 400):
            raise ValueError("Completion message must be concise and non-empty.")
        return value

    @model_validator(mode="after")
    def validate_turn_shape(self):
        if self.status == "continue":
            if self.question is None or self.completion_message is not None:
                raise ValueError("Continue turns require only a question.")
            if self.ready_for_analysis:
                raise ValueError("A continuing interview is not ready for analysis.")
        elif (
            self.question is not None
            or self.completion_message is None
            or not self.ready_for_analysis
        ):
            raise ValueError("Complete turns require a completion message and readiness.")
        return self


def _positive_integer_setting(name: str, default: int, maximum: int) -> int:
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except ValueError:
        raise InterviewerConfigError(f"{name} must be a positive integer.") from None
    if not 1 <= value <= maximum:
        raise InterviewerConfigError(
            f"{name} must be between 1 and {maximum}."
        )
    return value


def _context_max_bytes() -> int:
    return _positive_integer_setting(
        "INTERVIEW_V2_CONTEXT_MAX_BYTES", DEFAULT_CONTEXT_MAX_BYTES, 2_000_000
    )


def _max_output_tokens() -> int:
    return _positive_integer_setting(
        "INTERVIEW_V2_MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS,
        MAX_OUTPUT_TOKENS,
    )


def _validated_history(messages: list[dict]) -> list[dict]:
    validated = []
    for message in messages:
        try:
            item = InterviewMessageInput.model_validate({
                "sequence_number": message["sequence_number"],
                "role": message["role"],
                "content": message["content"],
            })
        except (KeyError, TypeError, ValueError) as error:
            raise InterviewConversationStateError(
                "Saved conversation history is invalid."
            ) from error
        validated.append({
            "sequence_number": item.sequence_number,
            "role": item.role,
            "content": item.content,
        })
    return validated


def _is_repeated_question(question: str, history: list[dict]) -> bool:
    normalize = lambda value: re.sub(r"[^\w]+", " ", value.casefold()).strip()
    candidate = normalize(question)
    return any(
        message["role"] == "assistant"
        and normalize(message["content"]) == candidate
        for message in history
    )


def _parse_model_output(raw_output: str) -> InterviewTurnOutput:
    try:
        decoded = json.loads(raw_output)
        output = InterviewTurnOutput.model_validate(decoded)
    except (json.JSONDecodeError, TypeError, ValidationError, ValueError) as error:
        raise InterviewOutputValidationError(
            "The interviewer returned an invalid turn."
        ) from error
    return output


def _response_content(response) -> str:
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or len(choices) != 1:
        raise InterviewOutputValidationError(
            "The interviewer returned no single usable response."
        )
    message = getattr(choices[0], "message", None)
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        raise InterviewOutputValidationError(
            "The interviewer returned an empty response."
        )
    return content


def _session_knowledge(session: dict) -> tuple[str, str, str, str]:
    source_id = session.get("knowledge_source_id")
    source_type = session.get("source_type")
    title = session.get("source_title_snapshot")
    content = session.get("source_content_snapshot")
    if (
        not isinstance(source_id, str) or not source_id.strip()
        or not isinstance(source_type, str) or not source_type.strip()
        or not isinstance(title, str) or not title.strip()
        or not isinstance(content, str) or not content.strip()
    ):
        raise InterviewKnowledgeError(
            "The interview session has no complete selected knowledge snapshot."
        )
    return source_id, source_type, title, content


def _ensure_context_fits(messages: list[dict]) -> None:
    encoded = json.dumps(
        messages, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    if len(encoded) > _context_max_bytes():
        raise InterviewContextLimitError(
            "The complete selected knowledge and conversation exceed the configured context limit."
        )


async def generate_interview_turn(
    session_id: str, employee_id: str
) -> InterviewTurnOutput:
    """Generate and persist the next adaptive interviewer turn for an owned session."""
    session = repository.get_session_by_id(session_id, employee_id)
    if session is None:
        raise InterviewSessionUnavailableError("Interview session was not found.")
    if session.get("status") != "in_progress":
        raise InterviewSessionUnavailableError(
            "Interview session is not available for another turn."
        )

    source_id, source_type, source_title, source_content = _session_knowledge(session)
    history = _validated_history(
        repository.get_conversation_history(session_id, employee_id)
    )
    if history and history[-1]["role"] != "user":
        raise InterviewConversationStateError(
            "An employee response is required before generating another turn."
        )
    if history and not any(message["role"] == "assistant" for message in history):
        raise InterviewConversationStateError(
            "The opening interviewer question must be generated first."
        )

    context = build_interview_context(
        source_id, source_type, source_title, source_content, history
    )
    user_content = json.dumps(
        context, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    messages = [
        {"role": "system", "content": INTERVIEW_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    _ensure_context_fits(messages)
    max_output_tokens = _max_output_tokens()

    try:
        response = await groq_interview.create_chat_completion(
            messages,
            n=1,
            response_format={"type": "json_object"},
            temperature=0.3,
            max_completion_tokens=max_output_tokens,
        )
    except groq_interview.GroqInterviewError:
        raise InterviewProviderError(
            "The interviewer provider request failed."
        ) from None
    except Exception:
        raise InterviewProviderError(
            "The interviewer provider request failed."
        ) from None

    output = _parse_model_output(_response_content(response))
    if not history and output.status != "continue":
        raise InterviewOutputValidationError(
            "The interview must begin with an opening question."
        )
    if output.status == "continue":
        if _is_repeated_question(output.question or "", history):
            raise InterviewOutputValidationError(
                "The interviewer repeated a question from this conversation."
            )
        next_sequence = history[-1]["sequence_number"] + 1 if history else 0
        repository.save_message(
            session_id,
            employee_id,
            next_sequence,
            "assistant",
            output.question or "",
        )
    else:
        repository.update_session_status(session_id, employee_id, "completed")
    return output
