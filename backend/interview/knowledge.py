import json

import knowledge_store


CATEGORY_SOURCE_TYPES = {
    "Plain Text": "paste-text",
    "Public URL": "Public Link",
    "Audio": "Audio",
    "Video": "Video",
    "Docs": "Document",
}


class KnowledgeCategoryError(ValueError):
    """The requested knowledge category is not supported."""


class KnowledgeItemNotFoundError(LookupError):
    """The requested knowledge item does not exist."""


class KnowledgeItemCategoryMismatchError(ValueError):
    """The knowledge item does not belong to the requested category."""


class KnowledgeItemIneligibleError(LookupError):
    """The knowledge item has no eligible complete content."""


def _source_type_for_category(category: str) -> str:
    if not isinstance(category, str) or category not in CATEGORY_SOURCE_TYPES:
        raise KnowledgeCategoryError("Knowledge category is invalid.")
    return CATEGORY_SOURCE_TYPES[category]


def _metadata_from_row(row) -> dict:
    value = json.loads(row["metadata_json"] or "{}")
    return value if isinstance(value, dict) else {}


def _eligible(row) -> bool:
    return bool(row["original_text"] and row["original_text"].strip() and row["has_chunks"])


def list_eligible_knowledge_items(category: str) -> list[dict]:
    """List eligible item descriptors for one of the five source categories."""
    source_type = _source_type_for_category(category)
    with knowledge_store._connection() as connection:
        rows = connection.execute(
            """
            SELECT s.id, s.title, s.source_type, s.metadata_json, s.created_at,
                   EXISTS (
                       SELECT 1 FROM knowledge_chunks c WHERE c.source_id = s.id
                   ) AS has_chunks
            FROM knowledge_sources s
            WHERE s.source_type = ?
                            AND LENGTH(TRIM(
                                    s.original_text,
                                    char(9) || char(10) || char(11) || char(12) || char(13) || ' '
                            )) > 0
              AND EXISTS (
                  SELECT 1 FROM knowledge_chunks c WHERE c.source_id = s.id
              )
            ORDER BY s.created_at DESC, s.id DESC
            """,
            (source_type,),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "title": row["title"],
            "source_type": row["source_type"],
            "metadata": _metadata_from_row(row),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def get_knowledge_item(knowledge_source_id: str, category: str) -> dict:
    """Retrieve one eligible source's complete stored text and metadata."""
    expected_source_type = _source_type_for_category(category)
    with knowledge_store._connection() as connection:
        row = connection.execute(
            """
            SELECT s.id, s.title, s.source_type, s.original_text,
                   s.metadata_json, s.created_at,
                   EXISTS (
                       SELECT 1 FROM knowledge_chunks c WHERE c.source_id = s.id
                   ) AS has_chunks
            FROM knowledge_sources s
            WHERE s.id = ?
            """,
            (str(knowledge_source_id),),
        ).fetchone()

    if row is None:
        raise KnowledgeItemNotFoundError("Knowledge item was not found.")
    if row["source_type"] != expected_source_type:
        raise KnowledgeItemCategoryMismatchError(
            "Knowledge item does not belong to the requested category."
        )
    if not _eligible(row):
        raise KnowledgeItemIneligibleError(
            "Knowledge item has no eligible extracted content."
        )

    return {
        "id": row["id"],
        "title": row["title"],
        "source_type": row["source_type"],
        "original_text": row["original_text"],
        "metadata": _metadata_from_row(row),
        "created_at": row["created_at"],
    }
