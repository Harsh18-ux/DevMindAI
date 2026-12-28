"""Tests for Milestone 2 (P0): context-scoped BYO Gemini API key and UI session quota."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config, rag
from tests.test_smoke import _DeterministicFakeEmbeddings

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ApiKeyOverrideTests(unittest.TestCase):
    def test_context_override_does_not_mutate_env_and_restores(self) -> None:
        with patch.dict(os.environ, {"GOOGLE_API_KEY": "HOSTED_KEY_1234567890_ABCDEF"}):
            self.assertEqual(config.get_google_api_key(), "HOSTED_KEY_1234567890_ABCDEF")
            with config.api_key_override("BYO_SESSION_KEY_999999_XYZ"):
                self.assertEqual(config.get_google_api_key(), "BYO_SESSION_KEY_999999_XYZ")
                self.assertEqual(os.environ["GOOGLE_API_KEY"], "HOSTED_KEY_1234567890_ABCDEF")
                self.assertNotIn(
                    "BYO_SESSION_KEY_999999_XYZ",
                    config.redact_secrets("err BYO_SESSION_KEY_999999_XYZ"),
                )
            self.assertEqual(config.get_google_api_key(), "HOSTED_KEY_1234567890_ABCDEF")

    def test_empty_override_is_noop(self) -> None:
        with patch.dict(os.environ, {"GOOGLE_API_KEY": "HOSTED_KEY_1234567890_ABCDEF"}):
            with config.api_key_override("   "):
                self.assertEqual(config.get_google_api_key(), "HOSTED_KEY_1234567890_ABCDEF")


class SessionQuotaAndByoUiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.chroma_dir = self.root / "chroma_db"
        self.data_dir.mkdir()
        self.patches = [
            patch.object(rag, "DATA_PATH", self.data_dir),
            patch.object(rag, "CHROMA_PATH", self.chroma_dir),
            patch.object(rag, "COLLECTION_NAME", "test_session_quota"),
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

    def test_byo_key_enables_ui_and_rejects_invalid_value(self) -> None:
        with patch.dict(os.environ, {"GOOGLE_API_KEY": ""}):
            at = AppTest.from_file(str(PROJECT_ROOT / "app" / "ui.py"), default_timeout=20)
            at.run()
            self.assertTrue(at.chat_input[0].disabled)

            key_input = next(t for t in at.sidebar.text_input if t.key == "byo_api_key_input")
            key_input.input("changeme").run()
            self.assertEqual(at.session_state["byo_api_key"], "")
            self.assertTrue(at.chat_input[0].disabled)
            self.assertTrue(any("placeholder" in w.value.lower() for w in at.sidebar.warning))

            key_input = next(t for t in at.sidebar.text_input if t.key == "byo_api_key_input")
            key_input.input("VALID_BYO_SESSION_KEY_123456").run()
            self.assertEqual(at.session_state["byo_api_key"], "VALID_BYO_SESSION_KEY_123456")
            self.assertFalse(at.chat_input[0].disabled)
            self.assertTrue(
                any("using your session api key" in c.value.lower() for c in at.sidebar.caption)
            )

    def test_hosted_quota_blocks_chat_and_byo_bypasses_limit(self) -> None:
        with patch.dict(os.environ, {"GOOGLE_API_KEY": "HOSTED_KEY_1234567890_ABCDEF"}):
            at = AppTest.from_file(str(PROJECT_ROOT / "app" / "ui.py"), default_timeout=20)
            at.session_state["session_requests_used"] = config.UI_SESSION_REQUEST_LIMIT
            at.run()
            self.assertTrue(at.chat_input[0].disabled)
            self.assertTrue(
                any("session demo limit reached" in w.value.lower() for w in at.warning)
            )

            key_input = next(t for t in at.sidebar.text_input if t.key == "byo_api_key_input")
            key_input.input("VALID_BYO_SESSION_KEY_123456").run()
            self.assertFalse(at.chat_input[0].disabled)


if __name__ == "__main__":
    unittest.main()
