"""Offline tests for Phase 9: Markdown, JSON & printable HTML exports."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import export


class Phase9ExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dummy_key = "AIza" + "ExpDummy00" * 3
        self.messages = [
            {"role": "user", "content": f"Explain <script>alert(1)</script> {self.dummy_key}"},
            {
                "role": "assistant",
                "mode": "RAG + Agent",
                "content": "Grounded answer [guide.pdf, p.2].",
                "citations": [{"source": "guide.pdf", "page": 2, "label": "guide.pdf, p.2"}],
                "retrieval_error": None,
            },
        ]

    def test_markdown_export_redacts_and_includes_citations(self) -> None:
        md = export.export_chat_markdown(self.messages)
        self.assertIn("# DevMind AI Conversation Export", md)
        self.assertIn("**Citations:** guide.pdf, p.2", md)
        self.assertNotIn(self.dummy_key, md)
        self.assertIn("[REDACTED_API_KEY]", md)

    def test_json_export_valid_and_redacted(self) -> None:
        raw = export.export_chat_json(self.messages)
        parsed = json.loads(raw)
        self.assertEqual(parsed["version"], "3.4.0")
        self.assertEqual(parsed["message_count"], 2)
        self.assertNotIn(self.dummy_key, raw)
        self.assertEqual(parsed["messages"][1]["citations"][0]["label"], "guide.pdf, p.2")

    def test_html_export_escapes_xss_and_redacts_secrets(self) -> None:
        html = export.export_chat_html(self.messages)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn(self.dummy_key, html)
        self.assertIn("guide.pdf, p.2", html)

    def test_empty_exports_safe(self) -> None:
        self.assertIn("DevMind AI", export.export_chat_markdown([]))
        self.assertEqual(json.loads(export.export_chat_json([]))["message_count"], 0)
        self.assertIn("No messages", export.export_chat_html([]))


if __name__ == "__main__":
    unittest.main()
