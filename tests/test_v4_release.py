"""Offline tests for Final Release v4.0.0: bookmarks, feedback & release artifacts."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.api import app as fastapi_app
from src import bookmarks, telemetry


class V4ReleaseTests(unittest.TestCase):
    def test_bookmarks_crud_dedup_redaction_and_export(self) -> None:
        dummy = "AIza" + "BmDummy000" * 3
        bms, added1 = bookmarks.add_bookmark(
            [],
            f"Keep secret {dummy} safe.",
            mode="RAG + Agent",
            citations=[{"source": "guide.pdf", "page": 2, "label": "guide.pdf, p.2"}],
        )
        self.assertTrue(added1)
        self.assertNotIn(dummy, bms[0]["content"])
        self.assertIn("[REDACTED_API_KEY]", bms[0]["content"])

        # Duplicate ignored
        bms2, added2 = bookmarks.add_bookmark(bms, f"Keep secret {dummy} safe.", mode="RAG + Agent")
        self.assertFalse(added2)
        self.assertEqual(len(bms2), 1)

        md = bookmarks.export_bookmarks_markdown(bms)
        self.assertIn("guide.pdf, p.2", md)

        removed = bookmarks.remove_bookmark(bms, bms[0]["id"])
        self.assertEqual(removed, [])
        self.assertIn("No saved answers", bookmarks.export_bookmarks_markdown([]))

    def test_feedback_telemetry_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "telemetry.jsonl"
            self.assertTrue(telemetry.record_feedback("up", mode="RAG + Agent", path=path))
            self.assertTrue(telemetry.record_feedback("down", mode="Direct GenAI", path=path))
            self.assertFalse(telemetry.record_feedback("sideways", path=path))
            summary = telemetry.load_telemetry_summary(path=path)
            self.assertEqual(summary["total"], 2)
            self.assertEqual(summary["ok_count"], 1)
            self.assertEqual(summary["error_count"], 1)

    def test_v4_release_metadata_and_docs(self) -> None:
        self.assertTrue(fastapi_app.version.startswith(("4.", "5.", "6.")))
        for rel in (
            "SECURITY.md",
            "LICENSE",
            "CONTRIBUTING.md",
            "CHANGELOG.md",
            "docs/ARCHITECTURE.md",
            "docs/RELEASE_NOTES_v4.0.0.md",
            "ROADMAP_4_MONTHS.md",
            "DevMindAI.code-workspace",
            "docker-compose.yml",
        ):
            self.assertTrue((PROJECT_ROOT / rel).exists(), f"Missing {rel}")


if __name__ == "__main__":
    unittest.main()
