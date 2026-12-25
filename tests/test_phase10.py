"""Offline tests for Phase 10: API request-ID/rate-limit middleware & prompt library."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import api
from src import prompts


class Phase10Tests(unittest.TestCase):
    def setUp(self) -> None:
        api.reset_rate_limiter()
        self.client = TestClient(api.app)

    def tearDown(self) -> None:
        api.reset_rate_limiter()

    def test_request_id_and_process_time_headers(self) -> None:
        r1 = self.client.get("/health")
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.headers.get("X-Request-ID"))
        self.assertTrue(r1.headers.get("X-Process-Time-Ms"))

        r2 = self.client.get("/health", headers={"X-Request-ID": "custom-trace-123"})
        self.assertEqual(r2.headers.get("X-Request-ID"), "custom-trace-123")

    def test_rate_limiter_enforces_429_and_exempts_health(self) -> None:
        with patch.object(api, "RATE_LIMIT_PER_MIN", 2):
            self.assertEqual(self.client.get("/prompts").status_code, 200)
            self.assertEqual(self.client.get("/prompts").status_code, 200)
            blocked = self.client.get("/prompts")
            self.assertEqual(blocked.status_code, 429)
            self.assertTrue(blocked.headers.get("Retry-After"))
            # Health endpoint remains reachable even when client is rate-limited
            self.assertEqual(self.client.get("/health").status_code, 200)

    def test_prompt_templates_library_and_endpoint(self) -> None:
        all_tpl = prompts.list_prompt_templates()
        self.assertGreaterEqual(len(all_tpl), 6)
        rag_tpl = prompts.list_prompt_templates(category="RAG")
        self.assertEqual(len(rag_tpl), 1)
        self.assertIsNotNone(prompts.get_prompt_template("debug_traceback"))
        self.assertIsNone(prompts.get_prompt_template("unknown_id"))

        resp = self.client.get("/prompts?category=Security")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)

    def test_vscode_workspace_file_valid(self) -> None:
        ws = PROJECT_ROOT / "DevMindAI.code-workspace"
        self.assertTrue(ws.exists())
        text = ws.read_text(encoding="utf-8")
        self.assertIn("DevMind AI", text)
        self.assertIn("venv", text)


if __name__ == "__main__":
    unittest.main()
