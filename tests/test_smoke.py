"""Comprehensive offline unit & integration tests for DevMind AI.

Every test runs deterministically without requiring a live Gemini API key and
uses isolated temporary directories so real data/ and chroma_db/ are never modified.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api import app
from src import agent, config, rag

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_minimal_pdf(text: str) -> bytes:
    """Create a minimal valid single-page PDF containing extractable ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
    ]
    header = b"%PDF-1.4\n"
    buf = bytearray(header)
    offsets = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_start = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(buf)


class _DeterministicFakeEmbeddings(Embeddings):
    """Lightweight offline embeddings (dim=8) for real ChromaDB round-trip tests."""

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * 8
        for idx, ch in enumerate((text or "").lower().encode("utf-8")):
            vec[idx % 8] += (ch % 31) / 31.0
        norm = sum(v * v for v in vec) ** 0.5 or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class ConfigAndErrorTests(unittest.TestCase):
    def test_validate_api_key_format_rejects_placeholders(self) -> None:
        for bad in [
            "",
            "your_gemini_api_key_here",
            "changeme",
            "<YOUR_KEY>",
            "short",
            "abc def 1234567890",
        ]:
            ok, msg = config.validate_api_key_format(bad)
            self.assertFalse(ok, f"Expected failure for {bad!r}")
            self.assertTrue(msg)

    def test_validate_api_key_format_accepts_realistic_key(self) -> None:
        ok, _ = config.validate_api_key_format("FAKE_TEST_KEY_1234567890_ABCDEFG")
        self.assertTrue(ok)

    def test_redact_secrets_masks_keys(self) -> None:
        fake_env_key = "SUPER_SECRET_TEST_KEY_9876543210"
        fake_google_token = "AIza" + "TestDummy0" * 3
        with patch.dict(os.environ, {"GOOGLE_API_KEY": fake_env_key}):
            raw = f"Request failed with key {fake_env_key} and {fake_google_token}"
            redacted = config.redact_secrets(raw)
        self.assertNotIn(fake_env_key, redacted)
        self.assertNotIn(fake_google_token, redacted)
        self.assertIn("[REDACTED_API_KEY]", redacted)

    def test_classify_api_error_categories(self) -> None:
        self.assertEqual(
            config.classify_api_error(RuntimeError("401 API_KEY_INVALID"))["kind"], "invalid_key"
        )
        self.assertEqual(
            config.classify_api_error(RuntimeError("429 RESOURCE_EXHAUSTED quota"))["kind"], "quota"
        )
        self.assertEqual(
            config.classify_api_error(RuntimeError("404 model not found"))["kind"], "model_not_found"
        )
        self.assertEqual(config.classify_api_error(RuntimeError("request timed out"))["kind"], "timeout")
        self.assertEqual(config.classify_api_error(RuntimeError("Connection error"))["kind"], "network")

    def test_streamlit_secrets_fallback_when_env_unset(self) -> None:
        env_without_key = {k: v for k, v in os.environ.items() if k != "GOOGLE_API_KEY"}
        with (
            patch.dict(os.environ, env_without_key, clear=True),
            patch.object(config, "dotenv_values", return_value={}),
            patch.object(config, "_read_streamlit_secret", return_value="FAKE_STREAMLIT_SECRET_123456"),
        ):
            self.assertEqual(config.get_google_api_key(), "FAKE_STREAMLIT_SECRET_123456")


class IsolatedLibrary(unittest.TestCase):
    """Keep API and Streamlit tests off the developer's PDFs and vector store."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.chroma_dir = self.root / "chroma_db"
        self.data_dir.mkdir()
        self.patches = [
            patch.dict(os.environ, {"GOOGLE_API_KEY": ""}),
            patch.object(rag, "DATA_PATH", self.data_dir),
            patch.object(rag, "CHROMA_PATH", self.chroma_dir),
            patch.object(rag, "COLLECTION_NAME", "test_devmind_docs"),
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
            # ChromaDB HNSW mmap files may stay held by the Rust runtime on Windows until process exit.
            pass


class RagPipelineTests(IsolatedLibrary):
    def test_save_uploaded_pdf_validates_and_deduplicates(self) -> None:
        bad = rag.save_uploaded_pdf("fake.pdf", b"not really a pdf")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["status"], "invalid")

        traversal = rag.save_uploaded_pdf("../../evil.pdf", _make_minimal_pdf("hi"))
        self.assertFalse(traversal["ok"])

        pdf_bytes = _make_minimal_pdf("LangGraph routes between RAG and Direct GenAI.")
        first = rag.save_uploaded_pdf("guide.pdf", pdf_bytes)
        self.assertTrue(first["ok"])
        self.assertEqual(first["status"], "saved")

        # Duplicate content under a different filename is skipped cleanly.
        dup = rag.save_uploaded_pdf("guide_copy.pdf", pdf_bytes)
        self.assertTrue(dup["ok"])
        self.assertEqual(dup["status"], "duplicate")
        self.assertEqual(dup["filename"], "guide.pdf")
        self.assertEqual(len(rag.list_pdf_files()), 1)

        # Different content with same filename requires allow_overwrite=True.
        other_bytes = _make_minimal_pdf("Updated second revision content.")
        conflict = rag.save_uploaded_pdf("guide.pdf", other_bytes, allow_overwrite=False)
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["status"], "exists")

        updated = rag.save_uploaded_pdf("guide.pdf", other_bytes, allow_overwrite=True)
        self.assertTrue(updated["ok"])
        self.assertEqual(updated["status"], "updated")

    def test_build_vector_db_empty_returns_clean_error(self) -> None:
        res = rag.build_vector_db(reset=False)
        self.assertFalse(res["ok"])
        self.assertIn("No PDF", res["message"])

    def test_indexing_is_duplicate_proof_and_supports_retrieval_and_delete(self) -> None:
        pdf1 = _make_minimal_pdf("DevMind AI uses LangGraph routing and ChromaDB retrieval.")
        pdf2 = _make_minimal_pdf("FastAPI exposes REST endpoints for upload, index, and ask.")
        rag.save_uploaded_pdf("guide.pdf", pdf1)
        rag.save_uploaded_pdf("api_docs.pdf", pdf2)

        # First incremental build indexes both PDFs.
        first = rag.build_vector_db(reset=False)
        self.assertTrue(first["ok"], first["message"])
        self.assertEqual(first["chunks"], 2)
        self.assertEqual(first["added_chunks"], 2)

        # Second incremental build MUST NOT duplicate chunks!
        second = rag.build_vector_db(reset=False)
        self.assertTrue(second["ok"])
        self.assertEqual(second["chunks"], 2)
        self.assertEqual(second["added_chunks"], 0)
        self.assertTrue(second.get("already_indexed"))

        # Identical duplicate PDF copied manually is skipped during full rebuild.
        (self.data_dir / "guide_duplicate.pdf").write_bytes(pdf1)
        rebuild = rag.build_vector_db(reset=True)
        self.assertTrue(rebuild["ok"])
        self.assertEqual(rebuild["chunks"], 2)
        self.assertEqual(len(rebuild["duplicates"]), 1)

        # Retrieval returns page metadata and relevance scores.
        results = rag.retrieve_documents("LangGraph routing ChromaDB", k=2, raise_on_error=True)
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("source", results[0])
        self.assertEqual(results[0]["page"], 1)
        self.assertIsNotNone(results[0]["relevance"])

        citations = rag.extract_citations(results)
        self.assertGreaterEqual(len(citations), 1)
        self.assertIn("label", citations[0])

        # Delete individual document removes file AND its chunks.
        deleted = rag.delete_document("guide.pdf")
        self.assertTrue(deleted["ok"])
        self.assertEqual(deleted["removed_chunks"], 1)
        self.assertFalse((self.data_dir / "guide.pdf").exists())
        stats_after = rag.get_kb_stats()
        self.assertEqual(stats_after["chunks"], 1)

        # Clear removes all remaining chunks and verifies 0 remain.
        cleared = rag.clear_vector_db(delete_files=True)
        self.assertTrue(cleared["ok"], cleared["message"])
        self.assertEqual(cleared["chunks_remaining"], 0)
        self.assertEqual(rag.get_kb_stats()["chunks"], 0)
        self.assertEqual(rag.get_kb_stats()["pdf_count"], 0)

    def test_retrieve_graceful_when_unindexed_and_raises_when_requested(self) -> None:
        self.assertEqual(rag.retrieve_documents("anything"), [])
        with self.assertRaises(FileNotFoundError):
            rag.retrieve_documents("anything", raise_on_error=True)

    def test_full_rebuild_preserves_index_when_embedding_preflight_fails(self) -> None:
        rag.save_uploaded_pdf("keep.pdf", _make_minimal_pdf("Important indexed knowledge."))
        first = rag.build_vector_db(reset=False)
        self.assertTrue(first["ok"])
        self.assertEqual(rag.get_kb_stats()["chunks"], 1)

        broken_emb = MagicMock()
        broken_emb.embed_query.side_effect = RuntimeError("401 API_KEY_INVALID")
        with patch.object(rag, "get_embeddings", return_value=broken_emb):
            failed = rag.build_vector_db(reset=True)
        self.assertFalse(failed["ok"])
        self.assertIn("preserved", failed["message"].lower())
        self.assertEqual(rag.get_kb_stats()["chunks"], 1)

    def test_extract_citations_sorts_pages_numerically(self) -> None:
        sources = [
            {"source": "guide.pdf", "page": 10, "relevance": 0.7},
            {"source": "guide.pdf", "page": 2, "relevance": 0.8},
            {"source": "guide.pdf", "page": 2, "relevance": 0.6},
            {"source": "alpha.pdf", "page": 1, "relevance": 0.9},
        ]
        cits = rag.extract_citations(sources)
        self.assertEqual(
            [c["label"] for c in cits], ["alpha.pdf, p.1", "guide.pdf, p.2", "guide.pdf, p.10"]
        )

    def test_incremental_indexing_prunes_stale_chunks_on_modify(self) -> None:
        rag.save_uploaded_pdf("notes.pdf", _make_minimal_pdf("Version one of notes."))
        r1 = rag.build_vector_db(reset=False)
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["chunks"], 1)

        rag.save_uploaded_pdf(
            "notes.pdf",
            _make_minimal_pdf("Version two updated notes with new info."),
            allow_overwrite=True,
        )
        stats_before = rag.get_kb_stats()
        self.assertEqual(stats_before["documents"][0]["status"], "outdated")

        r2 = rag.build_vector_db(reset=False)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["pruned_chunks"], 1)
        self.assertEqual(r2["chunks"], 1)
        self.assertEqual(rag.get_kb_stats()["documents"][0]["status"], "indexed")


class AgentWorkflowTests(unittest.TestCase):
    def test_extract_text_handles_string_and_blocks(self) -> None:
        self.assertEqual(agent._extract_text("RAG"), "RAG")
        self.assertEqual(
            agent._extract_text([{"type": "text", "text": "Hello", "extras": {"sig": "x"}}, "World"]),
            "Hello\nWorld",
        )

    def test_normalize_chat_history_filters_errors_and_trims(self) -> None:
        raw = [
            {"role": "assistant", "content": "orphaned greeting"},
            {"role": "user", "content": "Q1"},
            {"role": "assistant", "content": "bad error", "mode": "Error"},
            {"role": "assistant", "content": "A1", "mode": "Direct GenAI"},
            {"role": "user", "content": "Q2"},
            {"role": "assistant", "content": "A2", "mode": "RAG + Agent"},
            {"role": "user", "content": "   "},
        ]
        cleaned = agent.normalize_chat_history(raw, max_messages=4)
        self.assertEqual(
            cleaned,
            [
                {"role": "user", "content": "Q1"},
                {"role": "assistant", "content": "A1"},
                {"role": "user", "content": "Q2"},
                {"role": "assistant", "content": "A2"},
            ],
        )

    def test_router_short_circuits_when_unindexed(self) -> None:
        with patch.object(agent, "get_kb_stats", return_value={"indexed": False, "pdf_files": []}):
            decision = agent.router_node({"query": "Explain dependency injection"})
        self.assertEqual(decision, {"needs_rag": False})

    def test_retrieve_node_surfaces_errors_instead_of_swallowing(self) -> None:
        with (
            patch.object(agent, "rewrite_query_for_retrieval", return_value="test query"),
            patch.object(
                agent, "retrieve_documents", side_effect=RuntimeError("Chroma connection failed")
            ),
        ):
            out = agent.retrieve_node({"query": "test query", "chat_history": []})
        self.assertEqual(out["sources"], [])
        self.assertEqual(out["citations"], [])
        self.assertIn("Chroma connection failed", out["retrieval_error"])

    def test_ask_devmind_empty_query(self) -> None:
        res = agent.ask_devmind("   ")
        self.assertEqual(res["mode"], "Error")
        self.assertIsNotNone(res["error"])

    def test_ask_devmind_missing_key_handled_cleanly(self) -> None:
        with (
            patch.dict(os.environ, {"GOOGLE_API_KEY": ""}, clear=False),
            patch.object(agent, "get_kb_stats", return_value={"indexed": False, "pdf_files": []}),
        ):
            res = agent.ask_devmind("What is LangGraph?")
        self.assertEqual(res["mode"], "Configuration Required")
        self.assertIn("GOOGLE_API_KEY", res["answer"])

    def test_full_agent_rag_memory_rewrite_and_citations(self) -> None:
        fake_llm = MagicMock()
        fake_llm.invoke.side_effect = [
            SimpleNamespace(content="RAG"),  # router
            SimpleNamespace(content="DevMind AI ChromaDB architecture"),  # query rewrite
            SimpleNamespace(content="DevMind uses ChromaDB [guide.pdf, p.2]."),  # generate
        ]
        fake_sources = [
            {
                "content": "ChromaDB stores embeddings.",
                "source": "guide.pdf",
                "page": 2,
                "relevance": 0.91,
            },
            {"content": "Extra detail on page 2.", "source": "guide.pdf", "page": 2, "relevance": 0.85},
        ]
        with (
            patch.object(
                agent, "get_kb_stats", return_value={"indexed": True, "pdf_files": ["guide.pdf"]}
            ),
            patch.object(agent, "get_llm", return_value=fake_llm),
            patch.object(agent, "retrieve_documents", return_value=fake_sources),
        ):
            res = agent.ask_devmind(
                "Explain that further",
                chat_history=[
                    {"role": "user", "content": "Tell me about DevMind AI architecture"},
                    {"role": "assistant", "content": "It uses LangGraph and ChromaDB."},
                ],
            )
        self.assertEqual(res["mode"], "RAG + Agent")
        self.assertEqual(res["standalone_query"], "DevMind AI ChromaDB architecture")
        self.assertEqual(len(res["citations"]), 1)
        self.assertEqual(res["citations"][0]["label"], "guide.pdf, p.2")
        self.assertIsNone(res["retrieval_error"])
        self.assertIsNone(res["error"])


class FastApiEndpointTests(IsolatedLibrary):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(app)

    def test_health_and_documents(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        body = health.json()
        self.assertIn(body["status"], {"ok", "degraded"})
        self.assertIn("knowledge_base", body)
        self.assertNotIn("GOOGLE_API_KEY", str(body))

        docs = self.client.get("/documents")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("documents", docs.json())
        self.assertIn("unindexed_files", docs.json())

    def test_upload_rejects_non_pdf_and_fake_pdf(self) -> None:
        non_pdf = self.client.post(
            "/upload",
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        self.assertEqual(non_pdf.status_code, 400)

        fake_pdf = self.client.post(
            "/upload",
            files={"file": ("fake.pdf", b"not a real pdf", "application/pdf")},
        )
        self.assertEqual(fake_pdf.status_code, 400)

    def test_delete_document_handles_missing_and_traversal(self) -> None:
        missing = self.client.delete("/documents/does_not_exist_12345.pdf")
        self.assertEqual(missing.status_code, 404)

        bad_ext = self.client.delete("/documents/notes.txt")
        self.assertEqual(bad_ext.status_code, 400)

    def test_ask_returns_503_when_key_missing(self) -> None:
        with patch.dict(os.environ, {"GOOGLE_API_KEY": ""}, clear=False):
            res = self.client.post("/ask", json={"query": "What is ChromaDB?"})
        self.assertEqual(res.status_code, 503)

    def test_ask_returns_structured_citations(self) -> None:
        mocked = {
            "query": "What is DevMind?",
            "standalone_query": "What is DevMind?",
            "needs_rag": True,
            "mode": "RAG + Agent",
            "context": ["ctx"],
            "sources": [{"content": "DevMind", "source": "guide.pdf", "page": 1, "relevance": 0.9}],
            "citations": [
                {"source": "guide.pdf", "page": 1, "label": "guide.pdf, p.1", "relevance": 0.9}
            ],
            "retrieval_error": None,
            "answer": "DevMind is an assistant [guide.pdf, p.1].",
            "error": None,
        }
        with patch("app.api.ask_devmind", return_value=mocked):
            res = self.client.post("/ask", json={"query": "What is DevMind?"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["mode"], "RAG + Agent")
        self.assertEqual(data["citations"][0]["label"], "guide.pdf, p.1")

    def test_upload_duplicate_and_delete_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir) / "data"
            chroma_dir = Path(tmpdir) / "chroma_db"
            data_dir.mkdir()
            pdf_bytes = _make_minimal_pdf("API upload lifecycle test document.")
            with (
                patch.object(rag, "DATA_PATH", data_dir),
                patch.object(rag, "CHROMA_PATH", chroma_dir),
                patch.object(rag, "COLLECTION_NAME", "test_api_lifecycle"),
            ):
                up1 = self.client.post(
                    "/upload",
                    files={"file": ("lifecycle.pdf", pdf_bytes, "application/pdf")},
                )
                self.assertEqual(up1.status_code, 200)
                self.assertEqual(up1.json()["status"], "saved")

                up_dup = self.client.post(
                    "/upload",
                    files={"file": ("lifecycle_copy.pdf", pdf_bytes, "application/pdf")},
                )
                self.assertEqual(up_dup.status_code, 200)
                self.assertEqual(up_dup.json()["status"], "duplicate")

                del_res = self.client.delete("/documents/lifecycle.pdf")
                self.assertEqual(del_res.status_code, 200)
                self.assertTrue(del_res.json()["file_deleted"])


class StreamlitUiSmokeTests(IsolatedLibrary):
    def test_streamlit_app_renders_without_exceptions(self) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(PROJECT_ROOT / "app" / "ui.py"), default_timeout=20)
        at.run()
        self.assertEqual(len(at.exception), 0, f"Streamlit raised: {at.exception}")
        self.assertGreater(len(at.sidebar.button), 0)


if __name__ == "__main__":
    unittest.main()
