import json
import sqlite3
import uuid
from datetime import datetime, timezone

import knowledge_store
from interview.schemas import (
    InterviewAnalysisInput,
    InterviewMessageInput,
    InterviewSessionInput,
    InterviewStatusUpdate,
)


class InterviewSessionNotFoundError(LookupError):
    """The session does not exist or is not owned by the requested employee."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _employee_id(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Employee identity must not be blank.")
    return value.strip()


def _owned_session(connection, session_id: str, employee_id: str):
    row = connection.execute(
        "SELECT * FROM interview_sessions_v2 WHERE id = ? AND employee_id = ?",
        (str(session_id), _employee_id(employee_id)),
    ).fetchone()
    if row is None:
        raise InterviewSessionNotFoundError("Interview session was not found.")
    return row


def _session_dict(row) -> dict:
    return dict(row)


def _message_dict(row) -> dict:
    return dict(row)


def _analysis_dict(row) -> dict:
    return dict(row)


def initialize_database() -> None:
    """Create only the V2 interview tables; safe to call on every operation."""
    with knowledge_store._connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS interview_sessions_v2 (
                id TEXT PRIMARY KEY,
                employee_id TEXT NOT NULL,
                knowledge_source_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                source_title_snapshot TEXT NOT NULL,
                source_content_snapshot TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('in_progress', 'completed', 'failed')
                ),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_interview_sessions_v2_employee_created
                ON interview_sessions_v2(employee_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS interview_messages_v2 (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL
                    REFERENCES interview_sessions_v2(id) ON DELETE CASCADE,
                sequence_number INTEGER NOT NULL CHECK (sequence_number >= 0),
                role TEXT NOT NULL CHECK (role IN ('assistant', 'user')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (session_id, sequence_number)
            );
            CREATE INDEX IF NOT EXISTS idx_interview_messages_v2_session_sequence
                ON interview_messages_v2(session_id, sequence_number);

            CREATE TABLE IF NOT EXISTS interview_analyses_v2 (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL
                    REFERENCES interview_sessions_v2(id) ON DELETE CASCADE,
                analysis_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_interview_analyses_v2_session_created
                ON interview_analyses_v2(session_id, created_at DESC);
            """
        )


def create_session(
    employee_id: str,
    knowledge_source_id: str,
    source_type: str,
    source_title_snapshot: str,
    source_content_snapshot: str,
) -> dict:
    session_input = InterviewSessionInput.model_validate({
        "employee_id": employee_id,
        "knowledge_source_id": knowledge_source_id,
        "source_type": source_type,
        "source_title_snapshot": source_title_snapshot,
        "source_content_snapshot": source_content_snapshot,
    })
    session_id = str(uuid.uuid4())
    now = _now()
    initialize_database()
    with knowledge_store._connection() as connection:
        connection.execute(
            """
            INSERT INTO interview_sessions_v2
                (id, employee_id, knowledge_source_id, source_type,
                 source_title_snapshot, source_content_snapshot, status,
                 created_at, updated_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, 'in_progress', ?, ?, NULL)
            """,
            (
                session_id,
                session_input.employee_id,
                str(session_input.knowledge_source_id),
                session_input.source_type,
                session_input.source_title_snapshot,
                session_input.source_content_snapshot,
                now,
                now,
            ),
        )
        row = _owned_session(connection, session_id, session_input.employee_id)
    return _session_dict(row)


def get_session_by_id(session_id: str, employee_id: str) -> dict | None:
    initialize_database()
    with knowledge_store._connection() as connection:
        row = connection.execute(
            "SELECT * FROM interview_sessions_v2 WHERE id = ? AND employee_id = ?",
            (str(session_id), _employee_id(employee_id)),
        ).fetchone()
    return _session_dict(row) if row is not None else None


def delete_session(session_id: str, employee_id: str) -> None:
    initialize_database()
    with knowledge_store._connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _owned_session(connection, session_id, employee_id)
        result = connection.execute(
            "DELETE FROM interview_sessions_v2 WHERE id = ? AND employee_id = ?",
            (str(session_id), _employee_id(employee_id)),
        )
        if result.rowcount != 1:
            raise InterviewSessionNotFoundError("Interview session was not found.")


def list_employee_sessions(employee_id: str) -> list[dict]:
    initialize_database()
    with knowledge_store._connection() as connection:
        rows = connection.execute(
            """
            SELECT s.id, s.source_type, s.source_title_snapshot, s.status,
                   s.created_at, s.updated_at,
                   (
                       SELECT COUNT(*) FROM interview_messages_v2 AS m
                       WHERE m.session_id = s.id
                   ) AS message_count
            FROM interview_sessions_v2 AS s
            WHERE s.employee_id = ?
            ORDER BY s.updated_at DESC, s.id DESC
            """,
            (_employee_id(employee_id),),
        ).fetchall()
    return [_session_dict(row) for row in rows]


def update_session_status(
    session_id: str, employee_id: str, status: str
) -> dict:
    status_update = InterviewStatusUpdate.model_validate({"status": status})
    now = _now()
    initialize_database()
    with knowledge_store._connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        session = _owned_session(connection, session_id, employee_id)
        current_status = session["status"]
        if status_update.status != current_status and current_status != "in_progress":
            raise ValueError(
                f"Interview session with status {current_status} cannot be modified."
            )
        connection.execute(
            """
            UPDATE interview_sessions_v2
            SET status = ?, updated_at = ?,
                completed_at = CASE
                    WHEN ? = 'completed' THEN COALESCE(completed_at, ?)
                    ELSE completed_at
                END
            WHERE id = ? AND employee_id = ?
            """,
            (
                status_update.status,
                now,
                status_update.status,
                now,
                str(session_id),
                _employee_id(employee_id),
            ),
        )
        updated = _owned_session(connection, session_id, employee_id)
    return _session_dict(updated)


def save_message(
    session_id: str,
    employee_id: str,
    sequence_number: int,
    role: str,
    content: str,
) -> dict:
    message_input = InterviewMessageInput.model_validate({
        "sequence_number": sequence_number,
        "role": role,
        "content": content,
    })
    message_id = str(uuid.uuid4())
    created_at = _now()
    initialize_database()
    with knowledge_store._connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        session = _owned_session(connection, session_id, employee_id)
        if session["status"] != "in_progress":
            raise ValueError(
                f"Interview session with status {session['status']} cannot accept messages."
            )
        connection.execute(
            """
            INSERT INTO interview_messages_v2
                (id, session_id, sequence_number, role, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                message_id,
                str(session_id),
                message_input.sequence_number,
                message_input.role,
                message_input.content,
                created_at,
            ),
        )
        connection.execute(
            """
            UPDATE interview_sessions_v2
            SET updated_at = ?
            WHERE id = ? AND employee_id = ?
            """,
            (created_at, str(session_id), _employee_id(employee_id)),
        )
        row = connection.execute(
            "SELECT * FROM interview_messages_v2 WHERE id = ?", (message_id,)
        ).fetchone()
    return _message_dict(row)


def get_conversation_history(session_id: str, employee_id: str) -> list[dict]:
    initialize_database()
    with knowledge_store._connection() as connection:
        _owned_session(connection, session_id, employee_id)
        rows = connection.execute(
            """
            SELECT * FROM interview_messages_v2
            WHERE session_id = ?
            ORDER BY sequence_number
            """,
            (str(session_id),),
        ).fetchall()
    return [_message_dict(row) for row in rows]


def save_analysis(session_id: str, employee_id: str, analysis: dict) -> dict:
    analysis_input = InterviewAnalysisInput.model_validate({"analysis": analysis})
    analysis_id = str(uuid.uuid4())
    created_at = _now()
    analysis_json = json.dumps(
        analysis_input.analysis,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    initialize_database()
    with knowledge_store._connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _owned_session(connection, session_id, employee_id)
        connection.execute(
            """
            INSERT INTO interview_analyses_v2
                (id, session_id, analysis_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (analysis_id, str(session_id), analysis_json, created_at),
        )
        row = connection.execute(
            "SELECT * FROM interview_analyses_v2 WHERE id = ?", (analysis_id,)
        ).fetchone()
    return _analysis_dict(row)


def get_analysis(session_id: str, employee_id: str) -> dict | None:
    initialize_database()
    with knowledge_store._connection() as connection:
        _owned_session(connection, session_id, employee_id)
        row = connection.execute(
            """
            SELECT * FROM interview_analyses_v2
            WHERE session_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (str(session_id),),
        ).fetchone()
    return _analysis_dict(row) if row is not None else None
