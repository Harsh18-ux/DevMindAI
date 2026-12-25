"""Regression tests for real persistence, failure recovery and model validation."""

import io
import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import chromadb
from pypdf import PdfWriter
from test_smoke import IsolatedLibrary, _make_minimal_pdf

from src import config, rag


class LibraryIntegrityTests(IsolatedLibrary):
    def upload(self, name="alpha.pdf", text="Orion only."):
        result = rag.save_uploaded_pdf(name, _make_minimal_pdf(text), allow_overwrite=True)
        self.assertTrue(result["ok"], result)

    def index(self):
        result = rag.build_vector_db(reset=False)
        self.assertTrue(result["ok"], result)
        return result

    def test_concurrent_uploads_store_one_copy(self):
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(self.upload, ["a.pdf", "b.pdf", "c.pdf", "d.pdf"]))
        self.assertEqual(len(rag.list_pdf_files()), 1)

    def test_partial_and_full_failures_after_preflight_preserve_old_vectors(self):
        self.upload()
        self.index()
        self.upload("beta.pdf", "Beta.")
        broken = MagicMock()
        broken.embed_query.return_value = [1.0] * 8
        broken.embed_documents.side_effect = RuntimeError("429 quota")
        with patch.object(rag, "get_embeddings", return_value=broken):
            for full in [True, False]:
                failed = rag.build_vector_db(reset=full)
                self.assertFalse(failed["ok"])
                self.assertEqual(failed["kind"], "quota")
                self.assertEqual(failed["chunks"], 1)
        self.assertEqual(rag.retrieve_documents("Orion")[0]["content"], "Orion only.")
        with chromadb.PersistentClient(path=str(self.chroma_dir)) as client:
            self.assertEqual([c.name for c in client.list_collections()], [rag.COLLECTION_NAME])

    def test_incomplete_candidate_is_not_published(self):
        self.upload()
        self.index()
        self.upload("beta.pdf", "Second page.")
        with patch.object(rag, "_copy_chunks"):
            result = rag.build_vector_db(reset=False)
        self.assertFalse(result["ok"])
        self.assertEqual(rag.get_kb_stats()["indexed_files"], ["alpha.pdf"])

    def test_incremental_update_reuses_vectors_and_excludes_stale_files(self):
        self.upload()
        self.index()
        self.upload("beta.pdf", "beta")
        embeddings = rag.get_embeddings()
        with patch.object(embeddings, "embed_documents", wraps=embeddings.embed_documents) as embed:
            self.assertEqual(self.index()["added_chunks"], 1)
            self.index()
            embed.assert_called_once_with(["beta"])
        self.upload(text="new content")
        self.assertEqual([d["source"] for d in rag.retrieve_documents("Orion")], ["beta.pdf"])
        (self.data_dir / "beta.pdf").unlink()
        self.assertFalse(rag.get_kb_stats()["indexed"])
        self.assertEqual(self.index()["pruned_chunks"], 2)
        self.assertEqual(rag.get_retriever().invoke("content")[0].page_content, "new content")

    def test_missing_chunk_is_repaired(self):
        self.upload(text="orion " * 380)
        total = self.index()["chunks"]
        self.assertGreater(total, 1)
        with chromadb.PersistentClient(path=str(self.chroma_dir)) as client:
            collection = client.get_collection(rag.COLLECTION_NAME)
            collection.delete(ids=collection.get(include=[])["ids"][:1])
        self.assertFalse(rag.get_kb_stats()["indexed"])
        self.assertEqual(self.index()["chunks"], total)

    def test_model_switch_requires_explicit_rebuild(self):
        self.upload()
        self.index()
        with patch.object(rag, "GEMINI_EMBEDDING_MODEL", "other"):
            self.assertFalse(rag.build_vector_db(reset=False)["ok"])
            with self.assertRaisesRegex(RuntimeError, "rebuild"):
                rag.retrieve_documents("query")
            self.assertTrue(rag.build_vector_db(reset=True)["ok"])
            self.assertTrue(rag.get_kb_stats()["indexed"])

    def test_clear_preserves_unrelated_collections_and_failure_preserves_files(self):
        self.upload()
        self.index()
        with chromadb.PersistentClient(path=str(self.chroma_dir)) as client:
            client.create_collection("neighbor")
            with patch.object(type(client), "delete_collection", side_effect=RuntimeError("locked")):
                self.assertFalse(rag.clear_vector_db(delete_files=True)["ok"])
                self.assertTrue((self.data_dir / "alpha.pdf").is_file())
            self.assertTrue(rag.clear_vector_db()["ok"])
            self.assertEqual([c.name for c in client.list_collections()], ["neighbor"])

    def test_rejects_encrypted_invalid_names_and_reports_blank_pages(self):
        for filename in ("A:secret.pdf", "CON.pdf", "subdir/a.pdf", "evil\\a.pdf", "<a>.pdf"):
            self.assertFalse(rag.save_uploaded_pdf(filename, _make_minimal_pdf("X"))["ok"])
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        with io.BytesIO() as stream:
            writer.write(stream)
            self.assertTrue(rag.save_uploaded_pdf("scan.pdf", stream.getvalue())["ok"])
        self.assertFalse(rag.build_vector_db(reset=False)["ok"])
        writer.encrypt("sample")
        with io.BytesIO() as stream:
            writer.write(stream)
            self.assertFalse(rag.save_uploaded_pdf("encrypted.pdf", stream.getvalue())["ok"])

    def test_key_precedence_deletion_and_redaction(self):
        path = self.root / ".env"
        local = "local_key_1234567890"
        with (
            patch.object(config, "ENV_PATH", path),
            patch.object(config, "_read_streamlit_secret", return_value=""),
        ):
            path.write_text(f"GOOGLE_API_KEY={local}")
            os.environ["GOOGLE_API_KEY"] = "deployment_key_12345"
            self.assertEqual(config.get_google_api_key(), "deployment_key_12345")
            del os.environ["GOOGLE_API_KEY"]
            self.assertEqual(config.get_google_api_key(), local)
            self.assertNotIn(local, config.redact_secrets(f"Problem {local}"))
            path.unlink()
            self.assertFalse(config.is_api_key_configured())

    def test_live_catalog_requires_exact_id_and_correct_actions(self):
        with patch("google.genai.Client") as client:
            os.environ["GOOGLE_API_KEY"] = "fake_key_1234567890"
            listing = client.return_value.__enter__.return_value.models.list
            listing.return_value = [
                SimpleNamespace(
                    name=f"models/{config.GEMINI_CHAT_MODEL}-preview",
                    supported_actions=["generateContent"],
                ),
                SimpleNamespace(
                    name=f"models/{config.GEMINI_EMBEDDING_MODEL}", supported_actions=["generateContent"]
                ),
            ]
            result = config.validate_api_key_live()
            self.assertFalse(result["chat_model_available"])
            self.assertFalse(result["embedding_model_available"])
            self.assertFalse(result["ok"])
