import sqlite3
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from interview import analysis, knowledge, repository
from interview.interviewer import (
    InterviewContextLimitError,
    InterviewConversationStateError,
    InterviewEngineError,
    InterviewKnowledgeError,
    InterviewOutputValidationError,
    InterviewProviderError,
    InterviewSessionUnavailableError,
    InterviewTurnOutput,
    InterviewerConfigError,
    generate_interview_turn,
)
from knowledge_routes import require_employee


router = APIRouter(prefix="/api/interview/v2", tags=["Interview V2"])
SourceCategory = Literal["Plain Text", "Public URL", "Audio", "Video", "Docs"]
SessionStatus = Literal["in_progress", "completed", "failed"]
MessageRole = Literal["assistant", "user"]

PICKER_METADATA_KEYS = {
    "original_filename", "format", "size_bytes", "text_characters",
    "text_utf8_bytes", "source_url", "canonical_url", "page_title",
    "description", "author", "published_at", "content_chars",
    "raw_content_chars", "useful_content_chars", "chunk_count",
    "generation_batch_count", "generation_metrics", "video",
}
VIDEO_PICKER_METADATA_KEYS = {"duration_seconds", "width", "height", "has_audio"}


class KnowledgeItemSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    source_type: str
    metadata: dict[str, Any]
    created_at: str


class KnowledgeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: SourceCategory
    items: list[KnowledgeItemSummary]


class StartInterviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_source_id: UUID
    source_category: SourceCategory


class SelectedKnowledgeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    source_type: str


class StartInterviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    selected_knowledge: SelectedKnowledgeSummary
    status: SessionStatus
    opening_question: str


class InterviewMessageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    session_id: UUID
    sequence_number: int
    role: MessageRole
    content: str
    created_at: str


class InterviewSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    selected_knowledge: SelectedKnowledgeSummary
    status: SessionStatus
    created_at: str
    updated_at: str
    completed_at: str | None
    messages: list[InterviewMessageResponse]


class InterviewSessionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    source_title: str
    source_type: str
    status: SessionStatus
    created_at: str
    updated_at: str
    message_count: int = Field(ge=0)


class InterviewSessionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sessions: list[InterviewSessionSummary]


class SubmitAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_text: str = Field(min_length=1, max_length=200_000, strict=True)

    @field_validator("answer_text")
    @classmethod
    def reject_blank_answer(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Answer must not be blank.")
        return value


class SubmitAnswerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    status: SessionStatus
    answer: InterviewMessageResponse
    interviewer_response: InterviewTurnOutput


class InterviewAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    session_id: UUID
    analysis: analysis.InterviewAnalysisOutput
    created_at: str


def _picker_metadata(metadata: dict) -> dict:
    filtered = {
        key: value for key, value in metadata.items()
        if key in PICKER_METADATA_KEYS and key != "video"
    }
    video_metadata = metadata.get("video")
    if isinstance(video_metadata, dict):
        filtered["video"] = {
            key: value for key, value in video_metadata.items()
            if key in VIDEO_PICKER_METADATA_KEYS
        }
    return filtered


def _owned_session(session_id: UUID, employee_id: str) -> dict:
    session = repository.get_session_by_id(str(session_id), employee_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Interview session not found.")
    return session


def _mark_session_failed(session_id: str, employee_id: str) -> None:
    try:
        repository.update_session_status(session_id, employee_id, "failed")
    except Exception:
        pass


def _interviewer_http_error(error: InterviewEngineError) -> HTTPException:
    if isinstance(error, InterviewContextLimitError):
        return HTTPException(
            status_code=413,
            detail="The selected knowledge and conversation exceed the interview context limit.",
        )
    if isinstance(error, InterviewerConfigError):
        return HTTPException(
            status_code=503, detail="Interview generation is not configured."
        )
    if isinstance(error, InterviewProviderError):
        return HTTPException(
            status_code=502, detail="The interview provider could not complete the request."
        )
    if isinstance(error, InterviewOutputValidationError):
        return HTTPException(
            status_code=502, detail="The interviewer returned an unusable response."
        )
    if isinstance(error, InterviewSessionUnavailableError):
        return HTTPException(status_code=409, detail="Interview session is unavailable.")
    if isinstance(error, (InterviewKnowledgeError, InterviewConversationStateError)):
        return HTTPException(status_code=409, detail=str(error))
    return HTTPException(status_code=500, detail="Interview generation failed.")


def _analysis_http_error(error: analysis.InterviewAnalysisError) -> HTTPException:
    if isinstance(error, analysis.InterviewAnalysisSessionNotFoundError):
        return HTTPException(status_code=404, detail="Interview session not found.")
    if isinstance(error, analysis.InterviewAnalysisSessionNotCompletedError):
        return HTTPException(
            status_code=409, detail="Interview analysis requires a completed session."
        )
    if isinstance(error, analysis.InterviewAnalysisContextLimitError):
        return HTTPException(
            status_code=413, detail="Interview evidence exceeds the analysis context limit."
        )
    if isinstance(error, analysis.InterviewAnalysisConfigError):
        return HTTPException(
            status_code=503, detail="Interview analysis is not configured."
        )
    if isinstance(error, analysis.InterviewAnalysisProviderError):
        return HTTPException(
            status_code=502, detail="The analysis provider could not complete the request."
        )
    if isinstance(error, analysis.InterviewAnalysisValidationError):
        return HTTPException(
            status_code=502, detail="The analysis provider returned an unusable response."
        )
    return HTTPException(status_code=409, detail="Interview analysis context is unavailable.")


@router.get("/knowledge", response_model=KnowledgeListResponse)
def list_knowledge_items(
    category: SourceCategory = Query(...),
    _user=Depends(require_employee),
):
    try:
        items = knowledge.list_eligible_knowledge_items(category)
    except knowledge.KnowledgeCategoryError:
        raise HTTPException(status_code=422, detail="Knowledge category is invalid.") from None
    except Exception:
        raise HTTPException(status_code=500, detail="Knowledge items are unavailable.") from None
    return {
        "category": category,
        "items": [
            {**item, "metadata": _picker_metadata(item.get("metadata", {}))}
            for item in items
        ],
    }


@router.post("/sessions", response_model=StartInterviewResponse, status_code=201)
async def start_interview(
    request: StartInterviewRequest,
    user=Depends(require_employee),
):
    try:
        item = knowledge.get_knowledge_item(
            str(request.knowledge_source_id), request.source_category
        )
    except knowledge.KnowledgeItemNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge item not found.") from None
    except knowledge.KnowledgeItemCategoryMismatchError:
        raise HTTPException(
            status_code=422, detail="Knowledge item does not match the selected category."
        ) from None
    except knowledge.KnowledgeItemIneligibleError:
        raise HTTPException(
            status_code=422, detail="Knowledge item has no eligible extracted content."
        ) from None
    except knowledge.KnowledgeCategoryError:
        raise HTTPException(status_code=422, detail="Knowledge category is invalid.") from None
    except Exception:
        raise HTTPException(status_code=500, detail="Knowledge item is unavailable.") from None

    try:
        session = repository.create_session(
            user["sub"],
            item["id"],
            item["source_type"],
            item["title"],
            item["original_text"],
        )
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Knowledge item is invalid.") from None
    except Exception:
        raise HTTPException(status_code=500, detail="Interview session could not be created.") from None

    try:
        turn = await generate_interview_turn(session["id"], user["sub"])
    except InterviewEngineError as error:
        _mark_session_failed(session["id"], user["sub"])
        raise _interviewer_http_error(error) from None
    except Exception:
        _mark_session_failed(session["id"], user["sub"])
        raise HTTPException(status_code=500, detail="Interview could not be started.") from None
    if turn.status != "continue" or turn.question is None:
        raise HTTPException(status_code=502, detail="The opening interview question is unavailable.")

    return {
        "session_id": session["id"],
        "selected_knowledge": {
            "id": item["id"],
            "title": item["title"],
            "source_type": item["source_type"],
        },
        "status": session["status"],
        "opening_question": turn.question,
    }


@router.get("/sessions", response_model=InterviewSessionListResponse)
def list_interview_sessions(user=Depends(require_employee)):
    try:
        sessions = repository.list_employee_sessions(user["sub"])
    except Exception:
        raise HTTPException(
            status_code=500, detail="Interview history is unavailable."
        ) from None
    return {
        "sessions": [
            {
                "session_id": session["id"],
                "source_title": session["source_title_snapshot"],
                "source_type": session["source_type"],
                "status": session["status"],
                "created_at": session["created_at"],
                "updated_at": session["updated_at"],
                "message_count": session["message_count"],
            }
            for session in sessions
        ]
    }


@router.get(
    "/sessions/{session_id}",
    response_model=InterviewSessionResponse,
)
def get_interview_session(
    session_id: UUID,
    user=Depends(require_employee),
):
    session = _owned_session(session_id, user["sub"])
    try:
        messages = repository.get_conversation_history(str(session_id), user["sub"])
    except repository.InterviewSessionNotFoundError:
        raise HTTPException(status_code=404, detail="Interview session not found.") from None
    except Exception:
        raise HTTPException(status_code=500, detail="Interview session is unavailable.") from None
    return {
        "session_id": session["id"],
        "selected_knowledge": {
            "id": session["knowledge_source_id"],
            "title": session["source_title_snapshot"],
            "source_type": session["source_type"],
        },
        "status": session["status"],
        "created_at": session["created_at"],
        "updated_at": session["updated_at"],
        "completed_at": session["completed_at"],
        "messages": messages,
    }


@router.delete("/sessions/{session_id}", status_code=204)
def delete_interview_session(
    session_id: UUID,
    user=Depends(require_employee),
):
    try:
        repository.delete_session(str(session_id), user["sub"])
    except repository.InterviewSessionNotFoundError:
        raise HTTPException(status_code=404, detail="Interview session not found.") from None
    except Exception:
        raise HTTPException(status_code=500, detail="Interview session could not be deleted.") from None
    return Response(status_code=204)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=SubmitAnswerResponse,
    status_code=201,
)
async def submit_employee_answer(
    session_id: UUID,
    request: SubmitAnswerRequest,
    user=Depends(require_employee),
):
    session = _owned_session(session_id, user["sub"])
    if session["status"] != "in_progress":
        raise HTTPException(status_code=409, detail="Interview session is not in progress.")
    try:
        history = repository.get_conversation_history(str(session_id), user["sub"])
    except repository.InterviewSessionNotFoundError:
        raise HTTPException(status_code=404, detail="Interview session not found.") from None
    except Exception:
        raise HTTPException(status_code=500, detail="Conversation is unavailable.") from None

    if not history:
        raise HTTPException(status_code=409, detail="Generate the opening question first.")
    if history[-1]["role"] == "user":
        if history[-1]["content"] != request.answer_text:
            raise HTTPException(
                status_code=409,
                detail="A saved answer is awaiting interviewer follow-up; retry that answer.",
            )
        answer = history[-1]
    else:
        sequence_number = history[-1]["sequence_number"] + 1
        try:
            answer = repository.save_message(
                str(session_id), user["sub"], sequence_number,
                "user", request.answer_text,
            )
        except sqlite3.IntegrityError:
            refreshed = repository.get_conversation_history(
                str(session_id), user["sub"]
            )
            if (
                refreshed and refreshed[-1]["role"] == "user"
                and refreshed[-1]["content"] == request.answer_text
            ):
                answer = refreshed[-1]
            else:
                raise HTTPException(
                    status_code=409, detail="A concurrent answer was already saved."
                ) from None
        except repository.InterviewSessionNotFoundError:
            raise HTTPException(status_code=404, detail="Interview session not found.") from None
        except ValueError:
            raise HTTPException(
                status_code=409, detail="Interview session cannot accept another answer."
            ) from None
        except Exception:
            raise HTTPException(status_code=500, detail="Answer could not be saved.") from None

    try:
        turn = await generate_interview_turn(str(session_id), user["sub"])
    except InterviewEngineError as error:
        raise _interviewer_http_error(error) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Interview follow-up failed.") from None
    updated_session = repository.get_session_by_id(str(session_id), user["sub"])
    if updated_session is None:
        raise HTTPException(status_code=404, detail="Interview session not found.")
    return {
        "session_id": session_id,
        "status": updated_session["status"],
        "answer": answer,
        "interviewer_response": turn,
    }


@router.post(
    "/sessions/{session_id}/analysis",
    response_model=InterviewAnalysisResponse,
)
async def generate_or_get_analysis(
    session_id: UUID,
    user=Depends(require_employee),
):
    session = _owned_session(session_id, user["sub"])
    if session["status"] != "completed":
        raise HTTPException(
            status_code=409, detail="Interview analysis requires a completed session."
        )
    try:
        return await analysis.generate_interview_analysis(
            str(session_id), user["sub"]
        )
    except analysis.InterviewAnalysisError as error:
        raise _analysis_http_error(error) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Interview analysis failed.") from None
