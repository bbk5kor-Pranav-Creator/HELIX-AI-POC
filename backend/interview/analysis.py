import json
import os
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

from integrations import groq_interview
from interview import repository
from interview.interviewer import _context_max_bytes
from interview.prompts import ANALYSIS_SYSTEM_PROMPT, build_analysis_context
from interview.schemas import InterviewMessageInput


DEFAULT_ANALYSIS_MAX_OUTPUT_TOKENS = 2_048
MAX_ANALYSIS_OUTPUT_TOKENS = 8_192

FindingClassification = Literal[
    "documented_fact",
    "employee_reported",
    "inference",
    "unknown_or_unverified",
]
EvidenceSource = Literal["knowledge_document", "employee_response"]


class InterviewAnalysisError(RuntimeError):
    """Base error for V2 interview analysis failures."""


class InterviewAnalysisSessionNotFoundError(InterviewAnalysisError):
    """The session is missing or is not owned by the requested employee."""


class InterviewAnalysisSessionNotCompletedError(InterviewAnalysisError):
    """Analysis is available only for completed sessions."""


class InterviewAnalysisContextError(InterviewAnalysisError):
    """The selected session snapshot or conversation cannot be analyzed."""


class InterviewAnalysisContextLimitError(InterviewAnalysisError):
    """The complete selected snapshot and history exceed the context budget."""


class InterviewAnalysisValidationError(InterviewAnalysisError):
    """The generated or persisted analysis failed strict validation."""


class InterviewAnalysisProviderError(InterviewAnalysisError):
    """The analysis provider failed; provider details are withheld."""


class InterviewAnalysisConfigError(InterviewAnalysisError):
    """Analysis output configuration is invalid."""


class AnalysisEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=80)
    source: EvidenceSource
    quote: str = Field(min_length=1)
    sequence_number: int | None = Field(default=None, ge=0, strict=True)

    @field_validator("id", "quote")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Evidence values must not be blank.")
        return value

    @model_validator(mode="after")
    def validate_source_reference(self):
        if self.source == "knowledge_document" and self.sequence_number is not None:
            raise ValueError("Document evidence must not reference a message sequence.")
        if self.source == "employee_response" and self.sequence_number is None:
            raise ValueError("Employee evidence requires a message sequence number.")
        return self


class AnalysisFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    statement: str = Field(min_length=1)
    classification: FindingClassification
    evidence_ids: list[str]
    verification_required: StrictBool

    @field_validator("statement")
    @classmethod
    def reject_blank_statement(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Finding statement must not be blank.")
        return value

    @field_validator("evidence_ids")
    @classmethod
    def require_unique_evidence_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Finding evidence IDs must be unique.")
        return value

    @model_validator(mode="after")
    def require_evidence_for_supported_findings(self):
        if self.classification != "unknown_or_unverified" and not self.evidence_ids:
            raise ValueError("Supported findings require evidence references.")
        return self


class InterviewAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    executive_summary: AnalysisFinding
    process_understanding: list[AnalysisFinding] = Field(min_length=1)
    roles_and_responsibilities: list[AnalysisFinding] = Field(min_length=1)
    process_execution: list[AnalysisFinding] = Field(min_length=1)
    exceptions_and_challenges: list[AnalysisFinding] = Field(min_length=1)
    knowledge_gaps: list[AnalysisFinding] = Field(min_length=1)
    document_vs_practice: list[AnalysisFinding] = Field(min_length=1)
    recommendations: list[AnalysisFinding] = Field(min_length=1)
    evidence: list[AnalysisEvidence]

    @model_validator(mode="after")
    def validate_evidence_usage_and_attribution(self):
        evidence_by_id = {item.id: item for item in self.evidence}
        if len(evidence_by_id) != len(self.evidence):
            raise ValueError("Evidence IDs must be unique.")

        all_findings = [self.executive_summary]
        for field_name in (
            "process_understanding",
            "roles_and_responsibilities",
            "process_execution",
            "exceptions_and_challenges",
            "knowledge_gaps",
            "document_vs_practice",
            "recommendations",
        ):
            all_findings.extend(getattr(self, field_name))

        referenced_ids = set()
        for finding in all_findings:
            for evidence_id in finding.evidence_ids:
                evidence = evidence_by_id.get(evidence_id)
                if evidence is None:
                    raise ValueError("Finding references unavailable evidence.")
                referenced_ids.add(evidence_id)
                if (
                    finding.classification == "documented_fact"
                    and evidence.source != "knowledge_document"
                ):
                    raise ValueError("Documented facts must cite document evidence.")
                if (
                    finding.classification == "employee_reported"
                    and evidence.source != "employee_response"
                ):
                    raise ValueError("Employee reports must cite employee responses.")

        if referenced_ids != set(evidence_by_id):
            raise ValueError("Every evidence item must support a finding.")

        for finding in self.knowledge_gaps:
            if finding.classification != "unknown_or_unverified":
                citations = [evidence_by_id[item] for item in finding.evidence_ids]
                if not any(item.source == "employee_response" for item in citations):
                    raise ValueError(
                        "Knowledge gaps must be supported by an employee response."
                    )

        for finding in self.document_vs_practice:
            if finding.classification != "unknown_or_unverified":
                citations = [evidence_by_id[item] for item in finding.evidence_ids]
                sources = {item.source for item in citations}
                if sources != {"knowledge_document", "employee_response"}:
                    raise ValueError(
                        "Document-practice differences require both evidence sources."
                    )
                if not finding.verification_required:
                    raise ValueError(
                        "Document-practice differences must be flagged for verification."
                    )
        return self


def _max_output_tokens() -> int:
    raw_value = os.getenv(
        "INTERVIEW_V2_ANALYSIS_MAX_OUTPUT_TOKENS",
        str(DEFAULT_ANALYSIS_MAX_OUTPUT_TOKENS),
    )
    try:
        value = int(raw_value)
    except ValueError:
        raise InterviewAnalysisConfigError(
            "INTERVIEW_V2_ANALYSIS_MAX_OUTPUT_TOKENS must be a positive integer."
        ) from None
    if not 1 <= value <= MAX_ANALYSIS_OUTPUT_TOKENS:
        raise InterviewAnalysisConfigError(
            "INTERVIEW_V2_ANALYSIS_MAX_OUTPUT_TOKENS must be between 1 and 8192."
        )
    return value


def _session_snapshot(session: dict, employee_id: str) -> tuple[str, str, str, str]:
    stored_employee_id = session.get("employee_id")
    source_id = session.get("knowledge_source_id")
    source_type = session.get("source_type")
    source_title = session.get("source_title_snapshot")
    source_content = session.get("source_content_snapshot")
    if stored_employee_id != employee_id:
        raise InterviewAnalysisSessionNotFoundError(
            "Interview session was not found."
        )
    try:
        UUID(source_id)
    except (TypeError, ValueError, AttributeError) as error:
        raise InterviewAnalysisContextError(
            "The completed interview has an invalid knowledge source ID."
        ) from error
    if (
        not isinstance(source_type, str) or not source_type.strip()
        or not isinstance(source_title, str) or not source_title.strip()
        or not isinstance(source_content, str) or not source_content.strip()
    ):
        raise InterviewAnalysisContextError(
            "The completed interview has an incomplete knowledge snapshot."
        )
    return source_id, source_type, source_title, source_content


def _conversation_history(messages: list[dict]) -> list[dict]:
    history = []
    for message in messages:
        try:
            validated = InterviewMessageInput.model_validate({
                "sequence_number": message["sequence_number"],
                "role": message["role"],
                "content": message["content"],
            })
        except (KeyError, TypeError, ValidationError, ValueError) as error:
            raise InterviewAnalysisContextError(
                "The completed interview has invalid conversation history."
            ) from error
        history.append({
            "sequence_number": validated.sequence_number,
            "role": validated.role,
            "content": validated.content,
        })
    return history


def _build_messages(
    source_id: str,
    source_type: str,
    source_title: str,
    source_content: str,
    history: list[dict],
) -> list[dict]:
    context = build_analysis_context(
        source_id, source_type, source_title, source_content, history
    )
    user_content = json.dumps(
        context, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    messages = [
        {"role": "system", "content": ANALYSIS_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    serialized = json.dumps(
        messages, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    if len(serialized) > _context_max_bytes():
        raise InterviewAnalysisContextLimitError(
            "The complete selected knowledge and conversation exceed the configured context limit."
        )
    return messages


def _parse_analysis(raw_output: str) -> InterviewAnalysisOutput:
    try:
        return InterviewAnalysisOutput.model_validate(json.loads(raw_output))
    except (json.JSONDecodeError, TypeError, ValidationError, ValueError) as error:
        raise InterviewAnalysisValidationError(
            "The generated analysis did not match the required evidence schema."
        ) from error


def _validate_evidence_quotes(
    analysis: InterviewAnalysisOutput,
    source_content: str,
    history: list[dict],
) -> None:
    messages_by_sequence = {
        item["sequence_number"]: item for item in history
    }
    for evidence in analysis.evidence:
        if evidence.source == "knowledge_document":
            if evidence.quote not in source_content:
                raise InterviewAnalysisValidationError(
                    "Analysis contains a document quote not found in the selected snapshot."
                )
            continue
        message = messages_by_sequence.get(evidence.sequence_number)
        if (
            message is None
            or message["role"] != "user"
            or evidence.quote not in message["content"]
        ):
            raise InterviewAnalysisValidationError(
                "Analysis contains employee evidence not found in the saved response."
            )


def _record_result(
    record: dict,
    source_content: str,
    history: list[dict],
) -> dict:
    try:
        output = InterviewAnalysisOutput.model_validate(
            json.loads(record["analysis_json"])
        )
    except (KeyError, json.JSONDecodeError, TypeError, ValidationError, ValueError) as error:
        raise InterviewAnalysisValidationError(
            "A saved analysis does not match the required evidence schema."
        ) from error
    _validate_evidence_quotes(output, source_content, history)
    return {
        "id": record["id"],
        "session_id": record["session_id"],
        "analysis": output.model_dump(mode="json"),
        "created_at": record["created_at"],
    }


async def generate_interview_analysis(
    session_id: str, employee_id: str
) -> dict:
    """Generate or return the saved evidence-based analysis for a completed session."""
    session = repository.get_session_by_id(session_id, employee_id)
    if session is None:
        raise InterviewAnalysisSessionNotFoundError("Interview session was not found.")
    if session.get("status") != "completed":
        raise InterviewAnalysisSessionNotCompletedError(
            "Interview analysis requires a completed session."
        )

    source_id, source_type, source_title, source_content = _session_snapshot(
        session, employee_id
    )
    history = _conversation_history(
        repository.get_conversation_history(session_id, employee_id)
    )
    existing = repository.get_analysis(session_id, employee_id)
    if existing is not None:
        return _record_result(existing, source_content, history)

    messages = _build_messages(
        source_id, source_type, source_title, source_content, history
    )
    try:
        response = await groq_interview.create_chat_completion(
            messages,
            n=1,
            response_format={"type": "json_object"},
            temperature=0.1,
            max_completion_tokens=_max_output_tokens(),
        )
    except groq_interview.GroqInterviewError:
        raise InterviewAnalysisProviderError(
            "The interview analysis provider request failed."
        ) from None
    except Exception:
        raise InterviewAnalysisProviderError(
            "The interview analysis provider request failed."
        ) from None

    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or len(choices) != 1:
        raise InterviewAnalysisValidationError(
            "The analysis provider returned no single usable response."
        )
    response_message = getattr(choices[0], "message", None)
    raw_output = getattr(response_message, "content", None)
    if not isinstance(raw_output, str) or not raw_output.strip():
        raise InterviewAnalysisValidationError(
            "The analysis provider returned an empty response."
        )

    analysis = _parse_analysis(raw_output)
    _validate_evidence_quotes(analysis, source_content, history)

    existing = repository.get_analysis(session_id, employee_id)
    if existing is not None:
        return _record_result(existing, source_content, history)

    record = repository.save_analysis(
        session_id,
        employee_id,
        analysis.model_dump(mode="json"),
    )
    return _record_result(record, source_content, history)
