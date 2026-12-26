"""Offline tests for v5.0.0: SQLite user accounts, isolated workspaces & /web SPA."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import api
from src import auth, rag


class V5AccountsAndWorkspacesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = Path(self.tmp.name) / "test_users.sqlite3"
        self.patches = [
            patch.object(auth, "AUTH_DB_PATH", self.db_path),
            patch.object(rag, "DATA_PATH", Path(self.tmp.name) / "data"),
            patch.object(rag, "CHROMA_PATH", Path(self.tmp.name) / "chroma"),
        ]
        for p in self.patches:
            p.start()
        api.reset_rate_limiter()
        self.client = TestClient(api.app)

    def tearDown(self) -> None:
        api.reset_rate_limiter()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_register_login_hash_and_logout_lifecycle(self) -> None:
        # Reject weak password and invalid username (Pydantic returns 422)
        self.assertEqual(
            self.client.post("/auth/register", json={"username": "a", "password": "strongpassword"}).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/auth/register", json={"username": "alice", "password": "short"}).status_code,
            422,
        )

        # Register cleanly
        reg = self.client.post(
            "/auth/register",
            json={"username": "Alice", "password": "StrongPassword!1", "display_name": "Alice Dev"},
        )
        self.assertEqual(reg.status_code, 200)
        body = reg.json()
        self.assertEqual(body["user"]["username"], "alice")
        self.assertNotIn("password_hash", str(body))
        token = body["token"]

        # Raw password and raw token must NOT be stored in SQLite
        raw_db = self.db_path.read_bytes()
        self.assertNotIn(b"StrongPassword!1", raw_db)
        self.assertNotIn(token.encode("utf-8"), raw_db)

        # Duplicate registration blocked
        dup = self.client.post(
            "/auth/register",
            json={"username": "alice", "password": "AnotherPassword!1"},
        )
        self.assertEqual(dup.status_code, 409)

        # Wrong password rejected
        bad_login = self.client.post(
            "/auth/login",
            json={"username": "alice", "password": "WrongPassword!1"},
        )
        self.assertEqual(bad_login.status_code, 401)

        # Valid token accesses /auth/me
        me = self.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["user"]["username"], "alice")

        # Logout revokes token
        self.assertEqual(
            self.client.post("/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code,
            401,
        )

    def test_multi_user_workspace_isolation_and_persistence(self) -> None:
        alice = self.client.post(
            "/auth/register", json={"username": "alice_ws", "password": "Password1234"}
        ).json()
        bob = self.client.post(
            "/auth/register", json={"username": "bob_ws", "password": "Password1234"}
        ).json()
        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}

        alice_ws = alice["default_workspace"]["id"]
        mocked_reply = {
            "query": "What is RAG?",
            "standalone_query": "What is RAG?",
            "needs_rag": False,
            "mode": "Direct GenAI",
            "context": [],
            "sources": [],
            "citations": [],
            "retrieval_error": None,
            "answer": "RAG retrieves context before generating.",
            "error": None,
        }
        with patch("app.api.ask_devmind", return_value=mocked_reply):
            ask = self.client.post(
                f"/workspaces/{alice_ws}/ask",
                headers=h_alice,
                json={"query": "What is RAG?"},
            )
        self.assertEqual(ask.status_code, 200)

        # Alice sees 2 persisted messages
        msgs = self.client.get(f"/workspaces/{alice_ws}/messages", headers=h_alice).json()["messages"]
        self.assertEqual(len(msgs), 2)

        # Alice adds a bookmark
        bm = self.client.post(
            f"/workspaces/{alice_ws}/bookmarks",
            headers=h_alice,
            json={"content": "RAG retrieves context.", "mode": "Direct GenAI"},
        )
        self.assertEqual(bm.status_code, 200)
        bm_id = bm.json()["bookmark_id"]

        # Bob MUST NOT access, ask, bookmark, or delete Alice's workspace!
        self.assertEqual(self.client.get(f"/workspaces/{alice_ws}/messages", headers=h_bob).status_code, 404)
        self.assertEqual(
            self.client.post(f"/workspaces/{alice_ws}/ask", headers=h_bob, json={"query": "steal"}).status_code,
            404,
        )
        self.assertEqual(self.client.get(f"/workspaces/{alice_ws}/bookmarks", headers=h_bob).status_code, 404)
        self.assertEqual(self.client.delete(f"/workspaces/{alice_ws}", headers=h_bob).status_code, 404)

        # Unauthenticated request rejected
        self.assertEqual(self.client.get("/workspaces").status_code, 401)

        # Alice deletes her bookmark and workspace cleanly
        self.assertEqual(
            self.client.delete(f"/workspaces/{alice_ws}/bookmarks/{bm_id}", headers=h_alice).status_code,
            200,
        )
        self.assertEqual(self.client.delete(f"/workspaces/{alice_ws}", headers=h_alice).status_code, 200)

    def test_web_spa_assets_served(self) -> None:
        html = self.client.get("/web/")
        self.assertEqual(html.status_code, 200)
        self.assertIn("DevMind AI", html.text)
        js = self.client.get("/web/app.js")
        self.assertEqual(js.status_code, 200)
        css = self.client.get("/web/styles.css")
        self.assertEqual(css.status_code, 200)


if __name__ == "__main__":
    unittest.main()
