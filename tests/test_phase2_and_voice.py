"""Offline tests for DevMind AI Phase 2 Desktop Agent & Voice Input."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import agent, desktop_agent as da


class Phase2DesktopAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "sample.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / ".env").write_text("GOOGLE_API_KEY=SECRET\n", encoding="utf-8")
        self.logs_dir = self.root / "logs"
        self.backups_dir = self.logs_dir / "backups"
        self.patches = [
            patch.object(da, "LOGS_DIR", self.logs_dir),
            patch.object(da, "AUDIT_LOG_PATH", self.logs_dir / "desktop_agent.jsonl"),
            patch.object(da, "BACKUPS_DIR", self.backups_dir),
            patch.object(da, "BACKUP_MANIFEST_PATH", self.backups_dir / "manifest.jsonl"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_preview_and_apply_file_write_requires_approval_and_supports_undo(self) -> None:
        # Secret and traversal writes are always blocked
        self.assertFalse(da.preview_file_write(".env", "BAD=1", root=self.root)["ok"])
        self.assertFalse(da.preview_file_write("../evil.py", "x=1", root=self.root)["ok"])

        # Preview produces unified diff without changing disk
        prev = da.preview_file_write("sample.py", "x = 2\n", root=self.root)
        self.assertTrue(prev["ok"])
        self.assertIn("-x = 1", prev["diff"])
        self.assertIn("+x = 2", prev["diff"])
        self.assertEqual((self.root / "sample.py").read_text(encoding="utf-8"), "x = 1\n")

        # Without approval, write is refused
        denied = da.apply_file_write("sample.py", "x = 2\n", approved=False, root=self.root)
        self.assertFalse(denied["ok"])
        self.assertEqual((self.root / "sample.py").read_text(encoding="utf-8"), "x = 1\n")

        # With approval, writes cleanly and creates undo backup
        applied = da.apply_file_write("sample.py", "x = 2\n", approved=True, root=self.root)
        self.assertTrue(applied["ok"])
        self.assertIsNotNone(applied["backup_id"])
        self.assertEqual((self.root / "sample.py").read_text(encoding="utf-8"), "x = 2\n")

        # Undo requires approval
        self.assertFalse(da.undo_last_edit(approved=False, root=self.root)["ok"])
        undone = da.undo_last_edit(approved=True, root=self.root)
        self.assertTrue(undone["ok"])
        self.assertEqual(undone["action"], "restored")
        self.assertEqual((self.root / "sample.py").read_text(encoding="utf-8"), "x = 1\n")

    def test_command_runner_blocks_dangerous_commands_and_requires_approval(self) -> None:
        dangerous = [
            "Remove-Item C:\\temp -Recurse -Force",
            "rm -rf /",
            "Invoke-Expression (Get-Content x.ps1)",
            "type .env",
            "git push origin main --force",
        ]
        for cmd in dangerous:
            check = da.preview_command(cmd)
            self.assertTrue(check["blocked"], f"Expected block for: {cmd}")
            out = da.run_confirmed_command(cmd, approved=True, root=self.root)
            self.assertFalse(out["ok"])

        # Safe command still refuses without approval
        denied = da.run_confirmed_command("Write-Output 'ok'", approved=False, root=self.root)
        self.assertFalse(denied["ok"])

        # Safe command succeeds with approval
        ok = da.run_confirmed_command("Write-Output 'devmind_ok'", approved=True, root=self.root)
        self.assertTrue(ok["ok"], ok.get("error"))
        self.assertIn("devmind_ok", ok["stdout"])


class VoiceTranscriptionTests(unittest.TestCase):
    def test_transcribe_rejects_empty_and_oversized_audio(self) -> None:
        self.assertFalse(agent.transcribe_audio_bytes(b"")["ok"])
        big = b"0" * (agent.MAX_AUDIO_BYTES + 1)
        self.assertFalse(agent.transcribe_audio_bytes(big)["ok"])

    def test_transcribe_audio_returns_text_and_handles_silence(self) -> None:
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(
            text="Explain how LangGraph works"
        )
        with (
            patch.object(agent, "require_google_api_key", return_value="FAKE_KEY_1234567890"),
            patch("google.genai.Client", return_value=fake_client),
        ):
            res = agent.transcribe_audio_bytes(b"RIFFWAVE", mime_type="audio/wav")
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "Explain how LangGraph works")

        fake_client.models.generate_content.return_value = SimpleNamespace(text="NO_SPEECH")
        with (
            patch.object(agent, "require_google_api_key", return_value="FAKE_KEY_1234567890"),
            patch("google.genai.Client", return_value=fake_client),
        ):
            silent = agent.transcribe_audio_bytes(b"RIFFWAVE", mime_type="audio/wav")
        self.assertFalse(silent["ok"])
        self.assertIn("no clear speech", silent["error"].lower())


if __name__ == "__main__":
    unittest.main()
