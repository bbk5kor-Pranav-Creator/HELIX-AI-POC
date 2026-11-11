import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import knowledge_store
from interview import knowledge


class InterviewV2KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database = Path(self.directory.name) / "knowledge.db"
        self.original_database = knowledge_store.DATABASE_PATH
        knowledge_store.DATABASE_PATH = self.database
        self.addCleanup(self._restore_database)
        with knowledge_store._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE knowledge_sources (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    original_text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE knowledge_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL REFERENCES knowledge_sources(id)
                        ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    UNIQUE (source_id, chunk_index)
                );
                """
            )

    def tearDown(self):
        self.directory.cleanup()

    def _restore_database(self):
        knowledge_store.DATABASE_PATH = self.original_database

    def _insert_source(
        self, source_type, *, title="Source title", content="Complete source content.",
        metadata=None, add_chunk=True,
    ):
        source_id = str(uuid4())
        with knowledge_store._connection() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_sources
                    (id, title, source_type, original_text, created_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id,
                    title,
                    source_type,
                    content,
                    "2026-01-01T00:00:00+00:00",
                    json.dumps(metadata or {}, ensure_ascii=False),
                ),
            )
            if add_chunk:
                connection.execute(
                    """
                    INSERT INTO knowledge_chunks (source_id, chunk_index, content)
                    VALUES (?, 0, ?)
                    """,
                    (source_id, content),
                )
        return source_id

    def test_all_five_categories_use_existing_source_types(self):
        for category, source_type in knowledge.CATEGORY_SOURCE_TYPES.items():
            with self.subTest(category=category):
                source_id = self._insert_source(source_type, title=category)
                items = knowledge.list_eligible_knowledge_items(category)
                self.assertEqual([item["id"] for item in items], [source_id])
                self.assertEqual(items[0]["source_type"], source_type)
                self.assertEqual(items[0]["title"], category)

    def test_retrieval_preserves_full_content_title_type_and_metadata(self):
        content = "  First line.\n\nUnicode: caf\u00e9.\nFinal line.  "
        metadata = {"source_url": "https://example.test/guide", "tags": ["safety"]}
        source_id = self._insert_source(
            "Public Link", title="Reviewed guide", content=content, metadata=metadata
        )

        item = knowledge.get_knowledge_item(source_id, "Public URL")

        self.assertEqual(item["id"], source_id)
        self.assertEqual(item["title"], "Reviewed guide")
        self.assertEqual(item["source_type"], "Public Link")
        self.assertEqual(item["original_text"], content)
        self.assertEqual(item["metadata"], metadata)

    def test_wrong_category_is_rejected(self):
        source_id = self._insert_source("Audio")
        with self.assertRaises(knowledge.KnowledgeItemCategoryMismatchError):
            knowledge.get_knowledge_item(source_id, "Video")

    def test_missing_item_is_rejected(self):
        with self.assertRaises(knowledge.KnowledgeItemNotFoundError):
            knowledge.get_knowledge_item(str(uuid4()), "Docs")

    def test_empty_or_whitespace_content_is_not_listed_or_retrievable(self):
        empty_id = self._insert_source("paste-text", content="")
        whitespace_id = self._insert_source("paste-text", content=" \n\t ")

        self.assertEqual(knowledge.list_eligible_knowledge_items("Plain Text"), [])
        for source_id in (empty_id, whitespace_id):
            with self.subTest(source_id=source_id):
                with self.assertRaises(knowledge.KnowledgeItemIneligibleError):
                    knowledge.get_knowledge_item(source_id, "Plain Text")

    def test_source_without_chunks_is_ineligible(self):
        source_id = self._insert_source("Document", add_chunk=False)

        self.assertEqual(knowledge.list_eligible_knowledge_items("Docs"), [])
        with self.assertRaises(knowledge.KnowledgeItemIneligibleError):
            knowledge.get_knowledge_item(source_id, "Docs")

    def test_retrieval_does_not_include_another_items_content(self):
        selected_id = self._insert_source(
            "Video", title="Selected", content="Only selected video transcript."
        )
        self._insert_source(
            "Video", title="Unselected", content="Unrelated private transcript."
        )

        item = knowledge.get_knowledge_item(selected_id, "Video")

        self.assertEqual(item["id"], selected_id)
        self.assertEqual(item["original_text"], "Only selected video transcript.")
        self.assertNotIn("Unrelated private transcript.", item["original_text"])
        self.assertNotIn("Unselected", item["title"])

    def test_unknown_category_is_rejected(self):
        with self.assertRaises(knowledge.KnowledgeCategoryError):
            knowledge.list_eligible_knowledge_items("Docupedia")


if __name__ == "__main__":
    unittest.main()