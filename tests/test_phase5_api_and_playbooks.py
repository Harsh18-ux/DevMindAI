"""Offline unit tests for Phase 5 API endpoints and playbook runner."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.api import app
from src import planner, playbooks


class Phase5PlaybookRunnerTests(unittest.TestCase):
    def test_run_playbook_executes_read_only_and_queues_mutating(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Demo\n", encoding="utf-8")
            pb_path = root / "playbooks.json"

            missing = planner.run_playbook("no_such_pb", root=root, playbooks_path=pb_path)
            self.assertFalse(missing["ok"])

            playbooks.save_playbook(
                "audit_pb",
                "Inspect repo then queue command",
                [
                    {"tool": "list_files", "arg": ""},
                    {"tool": "read_file", "arg": "README.md"},
                    {"tool": "run_command", "arg": "Write-Output hi"},
                ],
                path=pb_path,
            )
            with patch.object(planner, "get_llm", side_effect=RuntimeError("offline")):
                res = planner.run_playbook("audit_pb", root=root, playbooks_path=pb_path)

            self.assertTrue(res["ok"])
            self.assertEqual(len(res["results"]), 3)
            self.assertEqual(res["results"][0]["status"], "done")
            self.assertEqual(res["results"][1]["status"], "done")
            self.assertEqual(res["results"][2]["status"], "awaiting_approval")
            self.assertEqual(len(res["pending_approvals"]), 1)


class Phase5FastApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_transcribe_validation_and_mocked_success(self) -> None:
        bad = self.client.post("/transcribe", files={"file": ("notes.txt", b"abc", "text/plain")})
        self.assertEqual(bad.status_code, 400)

        with patch("app.api.transcribe_audio_bytes", return_value={"ok": True, "text": "Hello DevMind", "error": None}):
            ok = self.client.post("/transcribe", files={"file": ("q.wav", b"RIFFWAVE", "audio/wav")})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["text"], "Hello DevMind")

    def test_playbooks_crud_endpoints_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "playbooks.json"
            with patch.object(playbooks, "PLAYBOOKS_PATH", store):
                listed = self.client.get("/playbooks")
                self.assertEqual(listed.status_code, 200)
                self.assertGreaterEqual(listed.json()["count"], 3)

                created = self.client.post(
                    "/playbooks",
                    json={
                        "name": "api_test_pb",
                        "description": "Created via API",
                        "steps": [{"tool": "list_files", "arg": ""}],
                        "tags": ["api"],
                    },
                )
                self.assertEqual(created.status_code, 200)
                self.assertEqual(created.json()["playbook"]["name"], "api_test_pb")

                deleted = self.client.delete("/playbooks/api_test_pb")
                self.assertEqual(deleted.status_code, 200)

                missing = self.client.delete("/playbooks/api_test_pb")
                self.assertEqual(missing.status_code, 404)

    def test_plan_endpoint_validation_and_mocked_run(self) -> None:
        empty = self.client.post("/plan", json={"goal": "   "})
        self.assertEqual(empty.status_code, 422)

        mocked = {
            "ok": True,
            "goal": "Inspect repo",
            "steps": [{"tool": "list_files", "arg": ""}],
            "results": [{"step": 1, "tool": "list_files", "status": "done", "ok": True, "output": "README.md"}],
            "pending_approvals": [],
            "summary": "Found README.md",
            "error": None,
        }
        with patch("src.planner.run_plan", return_value=mocked):
            ok = self.client.post("/plan", json={"goal": "Inspect repo"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["summary"], "Found README.md")


if __name__ == "__main__":
    unittest.main()
