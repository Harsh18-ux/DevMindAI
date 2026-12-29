"""Tests for the bundled 2-page Project Orion sample PDF and 1-click UI loader."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import rag
from tests.test_smoke import _DeterministicFakeEmbeddings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PDF = PROJECT_ROOT / "app" / "assets" / "orion_release_notes.pdf"


class SamplePdfTests(unittest.TestCase):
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
            patch.object(rag, "COLLECTION_NAME", "test_sample_orion"),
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

    def test_bundled_sample_pdf_is_valid_two_page_document(self) -> None:
        self.assertTrue(SAMPLE_PDF.exists(), "Missing app/assets/orion_release_notes.pdf")
        data = SAMPLE_PDF.read_bytes()
        ok, msg = rag.validate_pdf_bytes(SAMPLE_PDF.name, data)
        self.assertTrue(ok, msg)

        reader = PdfReader(str(SAMPLE_PDF))
        self.assertEqual(len(reader.pages), 2)
        page1 = reader.pages[0].extract_text()
        page2 = reader.pages[1].extract_text()
        self.assertIn("Project Orion", page1)
        self.assertIn("8443", page1)
        self.assertIn("9132", page2)
        self.assertIn("Aarav Mehta", page2)
        self.assertIn("orion-ctl rollback --to v2.3", page2)

    def test_load_sample_pdf_button_saves_without_api_key(self) -> None:
        at = AppTest.from_file(str(PROJECT_ROOT / "app" / "ui.py"), default_timeout=20)
        at.run()
        self.assertEqual(len(at.exception), 0, f"Streamlit raised: {at.exception}")

        load_btn = next(b for b in at.sidebar.button if b.key == "load_sample_pdf")
        self.assertEqual(load_btn.label, "Load sample PDF")
        load_btn.click()
        at.run()
        self.assertEqual(len(at.exception), 0, f"Streamlit raised: {at.exception}")
        sid = at.session_state["ui_session_id"]
        self.assertTrue((self.data_dir / f"s_{sid}" / "orion_release_notes.pdf").exists())
        self.assertFalse((self.data_dir / "orion_release_notes.pdf").exists())

    def test_load_sample_pdf_indexes_and_shows_starter_questions(self) -> None:
        with patch.dict(os.environ, {"GOOGLE_API_KEY": "TEST_DUMMY_KEY_1234567890_ABCDEF"}):
            at = AppTest.from_file(str(PROJECT_ROOT / "app" / "ui.py"), default_timeout=20)
            at.run()
            self.assertEqual(len(at.exception), 0, f"Streamlit raised: {at.exception}")

            load_btn = next(b for b in at.sidebar.button if b.key == "load_sample_pdf")
            load_btn.click()
            at.run()
            self.assertEqual(len(at.exception), 0, f"Streamlit raised: {at.exception}")

            sid = at.session_state["ui_session_id"]
            with rag.session_scope(sid):
                stats = rag.get_kb_stats()
            self.assertIn("orion_release_notes.pdf", stats["indexed_files"])
            # Auto-index should emit only the final indexing success alert (no stale "Saved..." prompt).
            success_msgs = [s.value for s in at.sidebar.success]
            self.assertEqual(len(success_msgs), 1)
            self.assertIn("Indexed", success_msgs[0])

            labels = [b.label for b in at.button]
            self.assertIn("Which port does Project Orion use in production?", labels)
            self.assertIn("Who owns Orion's release and rollback?", labels)
            reloaded_btn = next(b for b in at.sidebar.button if b.key == "load_sample_pdf")
            self.assertTrue(reloaded_btn.disabled)
            self.assertEqual(reloaded_btn.label, "Sample PDF loaded")


if __name__ == "__main__":
    unittest.main()
