"""Tests for Milestone 3 (P0): browser-session upload and ChromaDB isolation."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import rag
from tests.test_smoke import _DeterministicFakeEmbeddings, _make_minimal_pdf


class SessionIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.chroma_dir = self.root / "chroma_db"
        self.data_dir.mkdir()
        self.patches = [
            patch.dict(os.environ, {"GOOGLE_API_KEY": ""}),
            patch.object(rag, "DATA_PATH", self.data_dir),
            patch.object(rag, "CHROMA_PATH", self.chroma_dir),
            patch.object(rag, "COLLECTION_NAME", "test_session_iso"),
            patch.object(rag, "get_embeddings", return_value=_DeterministicFakeEmbeddings()),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        try:
            self.tmp.cleanup()
        except PermissionError:
            pass

    def test_invalid_session_ids_are_rejected(self) -> None:
        for bad in ("", "short", "../escape000000", "UPPERCASE123456", "bad_chars!@#$%^"):
            with self.assertRaises(ValueError):
                with rag.session_scope(bad):
                    pass

    def test_two_sessions_and_root_are_fully_isolated(self) -> None:
        sid_a = "aaaa1111bbbb2222"
        sid_b = "cccc3333dddd4444"

        with rag.session_scope(sid_a):
            rag.save_uploaded_pdf("alice.pdf", _make_minimal_pdf("Alice confidential spec."))
            idx_a = rag.build_vector_db(reset=False)
            self.assertTrue(idx_a["ok"])
            self.assertEqual(rag.get_kb_stats()["indexed_files"], ["alice.pdf"])

        # Shared root must not enumerate session PDFs.
        self.assertEqual(rag.list_pdf_files(), [])
        self.assertEqual(rag.get_kb_stats()["pdf_count"], 0)

        with rag.session_scope(sid_b):
            self.assertEqual(rag.get_kb_stats()["pdf_count"], 0)
            self.assertEqual(rag.get_kb_stats()["chunks"], 0)
            rag.save_uploaded_pdf("bob.pdf", _make_minimal_pdf("Bob private design doc."))
            idx_b = rag.build_vector_db(reset=False)
            self.assertTrue(idx_b["ok"])
            self.assertEqual(rag.get_kb_stats()["indexed_files"], ["bob.pdf"])
            results_b = rag.retrieve_documents("Alice confidential", k=2)
            self.assertTrue(all(r["source"] == "bob.pdf" for r in results_b))

        # Clearing session A leaves session B completely intact.
        with rag.session_scope(sid_a):
            cleared = rag.clear_vector_db(delete_files=True)
            self.assertTrue(cleared["ok"])
            self.assertEqual(rag.get_kb_stats()["pdf_count"], 0)

        with rag.session_scope(sid_b):
            self.assertEqual(rag.get_kb_stats()["indexed_files"], ["bob.pdf"])
            self.assertEqual(rag.get_kb_stats()["chunks"], 1)


if __name__ == "__main__":
    unittest.main()
