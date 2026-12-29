"""Conversation, API failure and interactive Streamlit regression checks."""

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
from test_smoke import PROJECT_ROOT, IsolatedLibrary, _make_minimal_pdf

from app.api import app
from src import agent, rag


class ConversationTests(IsolatedLibrary):
    def test_named_document_scope_and_unknown_name(self):
        for name in ["guide.pdf", "dev-guide.pdf"]:
            rag.save_uploaded_pdf(name, _make_minimal_pdf("Contents of " + name))
        self.assertTrue(rag.build_vector_db()["ok"])
        with patch.object(agent, "get_llm") as model:
            model.return_value.invoke.return_value.content = "From the guide [dev-guide.pdf, p.1]."
            result = agent.ask_devmind("Read dev-guide.pdf")
            self.assertEqual([s["source"] for s in result["sources"]], ["dev-guide.pdf"])
            unknown = agent.ask_devmind("Read other.pdf")
            self.assertTrue(unknown["retrieval_error"])
            self.assertFalse(unknown["citations"])

    def test_history_drops_failed_pairs_and_keeps_complete_turns(self):
        raw = [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "bad question"},
            {"role": "assistant", "content": "failed", "mode": "Error"},
            {"role": "user", "content": "next"},
            {"role": "assistant", "content": "reply"},
            {"role": "user", "content": "orphan"},
        ]
        self.assertEqual(agent.normalize_chat_history(raw), raw[:2] + raw[4:6])
        self.assertEqual(agent.normalize_chat_history(raw, max_messages=3), raw[4:6])
        self.assertEqual(agent.normalize_chat_history(raw, max_messages=0), [])

    def test_citations_exclude_fabricated_pages_and_deduplicate(self):
        sources = [{"source": "guide.pdf", "page": page} for page in [1, 1, 2]]
        text, citations = agent._check_references("Answer [guide.pdf, p.1]. [wrong.pdf, p.5]", sources)
        self.assertNotIn("wrong", text)
        self.assertEqual([c["label"] for c in citations], ["guide.pdf, p.1"])
        text, citations = agent._check_references("Review", sources)
        self.assertIn("Retrieved pages for review", text)
        self.assertEqual(len(citations), 2)
        self.assertEqual(agent._check_references("Direct [guide.pdf, p.2]", []), ("Direct", []))

    def test_storage_failures_and_empty_retrieval_are_visible(self):
        llm = MagicMock()
        llm.invoke.return_value.content = "General knowledge only."
        with patch.object(agent, "get_llm", return_value=llm):
            for stats in [
                {"indexed": False, "error": "Index is locked."},
                {"indexed": False, "pdf_files": []},
                {"indexed": True, "pdf_files": ["guide.pdf"]},
            ]:
                with (
                    patch.object(agent, "get_kb_stats", return_value=stats),
                    patch.object(agent, "retrieve_documents", return_value=[]),
                ):
                    result = agent.ask_devmind("Summarize my PDF")
                self.assertIn("Fallback", result["mode"])
                self.assertTrue(result["retrieval_error"])
                self.assertFalse(result["citations"])

    def test_api_errors_do_not_report_success_or_leak_keys(self):
        client = TestClient(app)
        self.assertEqual(client.post("/ask", json={"query": "  "}).status_code, 422)
        self.assertEqual(client.get("/health").json()["status"], "degraded")
        key = "dummy_testing_key_123456789"
        os.environ["GOOGLE_API_KEY"] = key
        with patch.object(agent, "get_llm") as model:
            for exc, expected in [
                (ValueError(key), 502),
                (RuntimeError("429 quota"), 429),
                (TimeoutError("timed out"), 504),
            ]:
                model.return_value.invoke.side_effect = exc
                reply = client.post("/ask", json={"query": "test"})
                self.assertEqual(reply.status_code, expected)
                self.assertNotIn(key, reply.text)
            model.return_value.invoke.side_effect = None
            model.return_value.invoke.return_value.content = []
            self.assertEqual(client.post("/ask", json={"query": "test"}).status_code, 502)
        with patch("app.api.validate_api_key_live", return_value={"ok": False}):
            self.assertEqual(client.get("/health?live=true").json()["status"], "degraded")

    def test_api_upload_limits_overwrite_index_query_and_clear(self):
        client = TestClient(app)
        files = {"file": ("guide.pdf", _make_minimal_pdf("Updated."), "application/pdf")}
        with patch("app.api.MAX_UPLOAD_SIZE_BYTES", 40):
            self.assertEqual(client.post("/upload", files=files).status_code, 413)
        rag.save_uploaded_pdf("guide.pdf", _make_minimal_pdf("Original."))
        self.assertEqual(client.post("/upload", files=files).status_code, 409)
        self.assertEqual(client.post("/upload?overwrite=true", files=files).json()["status"], "updated")
        self.assertEqual(client.post("/index").json()["added_chunks"], 1)
        self.assertEqual(client.post("/index").json()["added_chunks"], 0)
        with patch.object(agent, "get_llm") as model:
            model.return_value.invoke.return_value.content = "Updated [guide.pdf, p.1]"
            answer = client.post("/ask", json={"query": "Read guide.pdf"}).json()
        self.assertEqual(answer["sources"][0]["content"], "Updated.")
        self.assertEqual(answer["citations"][0]["page"], 1)
        self.assertEqual(client.delete("/index").json()["chunks_remaining"], 0)
        self.assertEqual(client.get("/documents").json()["unindexed_files"], ["guide.pdf"])
        self.assertEqual(client.delete("/index?delete_files=true").json()["files_deleted"], 1)


class StreamlitInteractionTests(IsolatedLibrary):
    def setUp(self):
        super().setUp()
        os.environ["GOOGLE_API_KEY"] = "temporary_streamlit_key"
        self.ui = AppTest.from_file(str(PROJECT_ROOT / "app/ui.py"), default_timeout=25).run()
        self.assertFalse(self.ui.exception)

    def test_chat_follow_up_export_and_reset(self):
        llm = MagicMock()
        llm.invoke.side_effect = [SimpleNamespace(content="A queue."), SimpleNamespace(content="FIFO.")]
        with patch.object(agent, "get_llm", return_value=llm):
            self.ui.chat_input[0].set_value("What is a queue?").run()
            self.ui.chat_input[0].set_value("Which order?").run()
        self.assertFalse(self.ui.exception)
        sent = llm.invoke.call_args.args[0]
        self.assertEqual(
            [msg.content for msg in sent[1:]], ["What is a queue?", "A queue.", "Which order?"]
        )
        self.assertEqual(len(self.ui.chat_message), 4)
        self.assertEqual(len(self.ui.get("download_button")), 1)
        self.ui.button(key="reset_chat").click().run()
        self.assertFalse(self.ui.session_state["messages"])
        self.assertFalse(self.ui.chat_message)

    def test_upload_index_delete_and_reupload(self):
        sid = self.ui.session_state["ui_session_id"]
        file = ("notes.pdf", _make_minimal_pdf("Testing the Streamlit library."), "application/pdf")
        self.ui.file_uploader[0].set_value(file).run()
        with rag.session_scope(sid):
            self.assertEqual(rag.get_kb_stats()["unindexed_files"], ["notes.pdf"])
        self.ui.button(key="index").click().run()
        with rag.session_scope(sid):
            self.assertEqual(rag.get_kb_stats()["chunks"], 1)
        # Root library stays isolated from session uploads.
        self.assertEqual(rag.get_kb_stats()["pdf_count"], 0)
        self.ui.button(key="delete_notes.pdf").click().run()
        with rag.session_scope(sid):
            self.assertEqual(rag.get_kb_stats()["pdf_count"], 0)
        self.ui.file_uploader[0].set_value(file).run()
        self.ui.button(key="rebuild").click().run()
        with rag.session_scope(sid):
            self.assertTrue(rag.get_kb_stats()["indexed"])
        self.ui.button(key="clear").click().run()
        self.assertFalse(self.ui.exception)
        with rag.session_scope(sid):
            self.assertEqual(rag.get_kb_stats()["unindexed_files"], ["notes.pdf"])

    def test_live_badge_expires_on_key_change(self):
        with patch(
            "src.config.validate_api_key_live", return_value={"ok": True, "message": "Test verified."}
        ):
            self.ui.button(key="verify").click().run()
        self.assertTrue(self.ui.session_state["live_key_check"]["ok"])
        os.environ["GOOGLE_API_KEY"] = ""
        self.ui.run()
        self.assertIsNone(self.ui.session_state["live_key_check"])
        self.assertTrue(self.ui.chat_input[0].disabled)
