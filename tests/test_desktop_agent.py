"""Offline tests for Phase 1 DevMind AI Local Desktop Agent & eval tracker."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals import eval_suite
from src import desktop_agent as da


class DesktopAgentSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text("print('hello devmind')\n", encoding="utf-8")
        (self.root / "notes.md").write_text("# Notes\nDevMind Phase 1 read-only.\n", encoding="utf-8")
        (self.root / ".env").write_text("GOOGLE_API_KEY=SHOULD_NEVER_BE_READ\n", encoding="utf-8")
        (self.root / ".env.example").write_text("GOOGLE_API_KEY=your_key_here\n", encoding="utf-8")
        (self.root / "secrets.toml").write_text("api_key = 'hidden'\n", encoding="utf-8")
        (self.root / "private.key").write_text("PRIVATE KEY\n", encoding="utf-8")
        (self.root / "binary.bin").write_bytes(b"\x00\x01\x02\x03")
        (self.root / "venv").mkdir()
        (self.root / "venv" / "ignored.py").write_text("ignored\n", encoding="utf-8")
        self.logs_dir = self.root / "logs"
        self.audit_log = self.logs_dir / "desktop_agent.jsonl"
        self.patches = [
            patch.object(da, "LOGS_DIR", self.logs_dir),
            patch.object(da, "AUDIT_LOG_PATH", self.audit_log),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_list_workspace_files_excludes_secrets_and_venv(self) -> None:
        res = da.list_workspace_files(root=self.root)
        self.assertTrue(res["ok"])
        files = set(res["files"])
        self.assertIn("app.py", files)
        self.assertIn("notes.md", files)
        self.assertIn(".env.example", files)
        self.assertNotIn(".env", files)
        self.assertNotIn("secrets.toml", files)
        self.assertNotIn("private.key", files)
        self.assertFalse(any("venv/" in f for f in files))

    def test_read_workspace_file_blocks_secrets_traversal_and_binary(self) -> None:
        for secret in [".env", "secrets.toml", "private.key"]:
            res = da.read_workspace_file(secret, root=self.root)
            self.assertFalse(res["ok"], f"Secret {secret} should be blocked")
            self.assertIn("protected", res["error"].lower())

        traversal = da.read_workspace_file("../outside.txt", root=self.root)
        self.assertFalse(traversal["ok"])
        self.assertIn("outside approved root", traversal["error"].lower())

        binary = da.read_workspace_file("binary.bin", root=self.root)
        self.assertFalse(binary["ok"])
        self.assertIn("binary", binary["error"].lower())

        ok_read = da.read_workspace_file("app.py", root=self.root)
        self.assertTrue(ok_read["ok"])
        self.assertIn("hello devmind", ok_read["content"])

    def test_blocks_ignored_paths_and_redacts_inline_credentials(self) -> None:
        for name in ("venv/ignored.py", "credentials-demo.json", "service-account-dev.json"):
            self.assertIn("protected", da.read_workspace_file(name, self.root)["error"])
        secret = "AIza" + "UnitExample0" * 3
        (self.root / "sample.py").write_text("sample_value = " + secret)
        self.assertNotIn(secret, da.read_workspace_file("sample.py", self.root)["content"])
        self.assertNotIn(
            secret, da.search_workspace_text("sample_value", self.root)["matches"][0]["text"]
        )

    def test_search_workspace_text_skips_secrets(self) -> None:
        res = da.search_workspace_text("DevMind", root=self.root)
        self.assertTrue(res["ok"])
        paths = {m["path"] for m in res["matches"]}
        self.assertIn("app.py", paths)
        self.assertIn("notes.md", paths)

        secret_search = da.search_workspace_text("SHOULD_NEVER_BE_READ", root=self.root)
        self.assertTrue(secret_search["ok"])
        self.assertEqual(secret_search["matches"], [])

    def test_build_vision_message_and_analyze_screen_mocked(self) -> None:
        fake_png = b"\x89PNG\r\n\x1a\nFAKEPNG"
        msg = da.build_vision_message("What error is shown?", fake_png)
        self.assertIsInstance(msg.content, list)
        self.assertEqual(msg.content[0]["type"], "text")
        self.assertEqual(msg.content[1]["type"], "image_url")
        self.assertTrue(msg.content[1]["image_url"]["url"].startswith("data:image/png;base64,"))

        fake_llm = MagicMock()
        fake_llm.invoke.return_value = SimpleNamespace(content="I see a terminal showing OK.")
        with patch.object(da, "get_llm", return_value=fake_llm):
            out = da.analyze_screen("Describe screen", png_bytes=fake_png)
        self.assertTrue(out["ok"])
        self.assertIn("OK", out["answer"])

    def test_audit_log_redacts_secrets(self) -> None:
        dummy_key = "AIza" + "LogDummy00" * 3
        da.log_desktop_action("test_event", {"msg": f"key={dummy_key}"})
        self.assertTrue(self.audit_log.exists())
        entry = json.loads(self.audit_log.read_text(encoding="utf-8").strip())
        self.assertNotIn(dummy_key, entry["details"]["msg"])
        self.assertIn("[REDACTED_API_KEY]", entry["details"]["msg"])


class EvalSuiteTests(unittest.TestCase):
    def test_security_eval_passes_all_guardrails(self) -> None:
        sec = eval_suite._run_security_eval()
        self.assertEqual(sec["passed"], sec["total"])
        self.assertEqual(sec["score_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
