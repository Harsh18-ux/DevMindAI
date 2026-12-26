"""Offline tests for v6.0.0: workspace RAG isolation, hybrid RRF & SSE streaming."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import api
from evals.rag_eval import _make_pdf
from src import agent, auth, planner, rag, workspaces


class _FixedEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.1, 0.1, 0.1] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.1, 0.1, 0.1]


class V6PlatformTests(unittest.TestCase):
    def test_recent_history_window_and_workspace_removal(self):
        with (
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
            patch.object(auth, "AUTH_DB_PATH", Path(tmp) / "users.sqlite3"),
            patch.object(rag, "DATA_PATH", Path(tmp) / "data"),
            patch.object(rag, "CHROMA_PATH", Path(tmp) / "db"),
            patch.object(rag, "get_embeddings", return_value=_FixedEmbeddings()),
        ):
            api.reset_rate_limiter()
            client = TestClient(api.app)
            account = client.post(
                "/auth/register", json={"username": "test_user", "password": "TestPass1234"}
            ).json()
            headers = {"Authorization": f"Bearer {account['token']}"}
            ws = account["default_workspace"]["id"]
            uri = f"/workspaces/{ws}"
            for i in range(6):
                workspaces.append_workspace_message(account["user"]["id"], ws, "user", f"Q{i}")
            messages = workspaces.get_workspace_messages(account["user"]["id"], ws, limit=2)["messages"]
            self.assertEqual([m["content"] for m in messages], ["Q4", "Q5"])
            upload = client.post(
                uri + "/upload",
                files={"file": ("private.pdf", _make_pdf(["Private notes"]))},
                headers=headers,
            )
            self.assertEqual(upload.status_code, 200)
            self.assertEqual(client.post(uri + "/index", headers=headers).json()["chunks"], 1)
            self.assertEqual(client.get("/documents").json()["pdf_files"], [])
            self.assertEqual(client.delete("/index?delete_files=true").json()["files_deleted"], 0)
            self.assertEqual(
                client.get(uri + "/documents", headers=headers).json()["indexed_files"], ["private.pdf"]
            )
            self.assertEqual(client.delete(uri, headers=headers).status_code, 200)
            with rag.workspace_scope(ws):
                self.assertEqual(rag.get_kb_stats()["chunks"], 0)
                self.assertEqual(rag.list_pdf_files(), [])

    def test_web_planner_queues_local_access_without_calling_desktop(self):
        with patch.object(planner, "analyze_screen") as screen:
            result = planner.execute_step_node(
                {"allow_desktop": False, "steps": [{"tool": "analyze_screen"}]}
            )
            self.assertEqual(result["results"][0]["status"], "blocked")
            screen.assert_not_called()
        with patch.object(planner, "run_plan", return_value={"ok": True}) as plan:
            self.assertEqual(
                TestClient(api.app).post("/plan", json={"goal": "Describe the project"}).status_code, 200
            )
            plan.assert_called_once_with("Describe the project", allow_desktop=False)

    def test_stream_preserves_block_spacing_and_reports_missing_documents(self):
        model = MagicMock()
        model.stream.return_value = [
            SimpleNamespace(content=[{"type": "text", "text": t}]) for t in ("No ", "access.")
        ]
        with (
            patch.object(agent, "get_llm", return_value=model),
            patch.object(agent, "get_kb_stats", return_value={"indexed": False}),
        ):
            events = list(agent.stream_devmind("Read my PDF"))
        self.assertEqual(events[-1]["answer"], "No access.")
        self.assertTrue(events[-1]["retrieval_error"])
        self.assertIn("retrieval failed", model.stream.call_args.args[0][-1].content)

    def test_hybrid_rerank_boosts_exact_technical_match(self) -> None:
        candidates = [
            {
                "content": "General overview of web services.",
                "source": "a.pdf",
                "page": 1,
                "score": 0.10,
                "relevance": 0.9,
            },
            {
                "content": "FastAPI listens on port 8000 for HTTP 503 checks.",
                "source": "b.pdf",
                "page": 2,
                "score": 0.12,
                "relevance": 0.89,
            },
        ]
        ranked = rag.hybrid_rerank("port 8000 HTTP 503", candidates, k=2)
        self.assertEqual(ranked[0]["source"], "b.pdf")
        self.assertIn("rrf_score", ranked[0])

    def test_workspace_scope_isolates_pdfs_and_chromadb(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            data_root = root / "data"
            chroma_root = root / "chroma_db"
            data_root.mkdir()
            with (
                patch.object(rag, "DATA_PATH", data_root),
                patch.object(rag, "CHROMA_PATH", chroma_root),
                patch.object(rag, "COLLECTION_NAME", "v6_iso"),
                patch.object(rag, "get_embeddings", return_value=_FixedEmbeddings()),
                patch.object(rag, "require_google_api_key", return_value="OFFLINE_TEST_KEY_1234"),
            ):
                with rag.workspace_scope(1):
                    self.assertTrue(
                        rag.save_uploaded_pdf("alice.pdf", _make_pdf(["Alice secret design doc."]))["ok"]
                    )
                    self.assertTrue(rag.build_vector_db(reset=False)["ok"])
                    ws1_stats = rag.get_kb_stats()
                with rag.workspace_scope(2):
                    self.assertTrue(
                        rag.save_uploaded_pdf("bob.pdf", _make_pdf(["Bob private notes."]))["ok"]
                    )
                    self.assertTrue(rag.build_vector_db(reset=False)["ok"])
                    ws2_stats = rag.get_kb_stats()

                self.assertEqual(ws1_stats["pdf_files"], ["alice.pdf"])
                self.assertEqual(ws2_stats["pdf_files"], ["bob.pdf"])

                with rag.workspace_scope(1):
                    r1 = rag.retrieve_documents("notes", k=2, raise_on_error=True)
                    self.assertEqual({x["source"] for x in r1}, {"alice.pdf"})
                    self.assertTrue(rag.clear_vector_db(delete_files=True)["ok"])

                # Workspace 2 remains completely intact after Workspace 1 is wiped!
                with rag.workspace_scope(2):
                    self.assertEqual(rag.get_kb_stats()["pdf_files"], ["bob.pdf"])
                    self.assertEqual(rag.get_kb_stats()["chunks"], 1)

    def test_sse_ask_stream_emits_status_token_and_done(self) -> None:
        api.reset_rate_limiter()
        fake_llm = MagicMock()
        fake_llm.stream.return_value = [
            SimpleNamespace(content="Hello "),
            SimpleNamespace(content="world!"),
        ]
        with (
            patch.object(agent, "router_node", return_value={"needs_rag": False}),
            patch.object(agent, "get_llm", return_value=fake_llm),
        ):
            client = TestClient(api.app)
            resp = client.post("/ask/stream", json={"query": "Say hi"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/event-stream", resp.headers.get("content-type", ""))
        events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
        event_types = [e["event"] for e in events]
        self.assertIn("status", event_types)
        self.assertIn("token", event_types)
        self.assertEqual(events[-1]["event"], "done")
        self.assertEqual(events[-1]["answer"], "Hello world!")

    def test_workspace_document_api_enforces_owner_isolation(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            dbp = Path(tmp) / "users.sqlite3"
            with patch.object(auth, "AUTH_DB_PATH", dbp):
                api.reset_rate_limiter()
                client = TestClient(api.app)
                alice = client.post(
                    "/auth/register", json={"username": "u_alice", "password": "Password1234"}
                ).json()
                bob = client.post(
                    "/auth/register", json={"username": "u_bob", "password": "Password1234"}
                ).json()
                ws_id = alice["default_workspace"]["id"]
                self.assertEqual(
                    client.get(
                        f"/workspaces/{ws_id}/documents",
                        headers={"Authorization": f"Bearer {bob['token']}"},
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    client.post(
                        f"/workspaces/{ws_id}/index", headers={"Authorization": f"Bearer {bob['token']}"}
                    ).status_code,
                    404,
                )

    def test_v6_docs_and_screenshot_present(self) -> None:
        self.assertEqual(api.app.version, "6.0.0")
        self.assertTrue((PROJECT_ROOT / "docs" / "DEPLOYMENT_PROD.md").exists())
        self.assertTrue((PROJECT_ROOT / "docs" / "assets" / "devmind_live_ui.png").exists())


if __name__ == "__main__":
    unittest.main()
