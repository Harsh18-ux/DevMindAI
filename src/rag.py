"""RAG pipeline using pypdf, RecursiveCharacterTextSplitter, and ChromaDB."""

from __future__ import annotations

import hashlib
import io
import math
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

import chromadb
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from src.config import (
    CHROMA_PATH,
    COLLECTION_NAME,
    DATA_PATH,
    DEFAULT_RETRIEVAL_K,
    GEMINI_EMBEDDING_MODEL,
    MAX_UPLOAD_SIZE_BYTES,
    MAX_UPLOAD_SIZE_MB,
    classify_api_error,
    require_google_api_key,
)


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    """Create the Gemini embeddings client (requires valid GOOGLE_API_KEY)."""
    api_key = require_google_api_key()
    return GoogleGenerativeAIEmbeddings(
        model=GEMINI_EMBEDDING_MODEL,
        google_api_key=api_key,
    )


def compute_bytes_hash(content: bytes) -> str:
    """Return the SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(content).hexdigest()


def compute_file_hash(file_path: Path) -> str:
    """Return the SHA-256 hex digest of a file on disk."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def sanitize_pdf_filename(filename: str) -> str:
    """Validate and return a safe single-segment PDF filename."""
    if not filename or "/" in filename or "\\" in filename or ".." in Path(filename).parts:
        # Allow callers passing full paths from browser uploads only via .name when safe
        candidate = Path(filename or "").name
        if not candidate or candidate in {".", ".."} or "/" in candidate or "\\" in candidate:
            raise ValueError("Invalid filename.")
        # Reject explicit traversal strings
        if ".." in filename:
            raise ValueError("Invalid filename: path traversal is not allowed.")
        filename = candidate
    safe_name = Path(filename).name.strip()
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("Invalid filename.")
    if not safe_name.lower().endswith(".pdf"):
        raise ValueError("Only PDF files (.pdf) are supported.")
    return safe_name


def validate_pdf_bytes(filename: str, content: bytes) -> Tuple[bool, str]:
    """Validate filename, size, PDF header magic bytes, and basic readability."""
    try:
        sanitize_pdf_filename(filename)
    except ValueError as exc:
        return False, str(exc)

    if not content:
        return False, "Uploaded file is empty."
    if len(content) > MAX_UPLOAD_SIZE_BYTES:
        return False, f"File exceeds the {MAX_UPLOAD_SIZE_MB} MB upload limit."
    if b"%PDF-" not in content[:1024]:
        return False, "File does not appear to be a valid PDF (missing %PDF- header)."

    try:
        reader = PdfReader(io.BytesIO(content))
        if len(reader.pages) == 0:
            return False, "PDF contains zero pages."
    except Exception as exc:
        return False, f"Could not parse PDF file: {exc}"

    return True, "Valid PDF."


def list_pdf_files() -> List[Path]:
    """Return all PDF files found under the data directory."""
    if not DATA_PATH.exists():
        return []
    return sorted(
        p for p in DATA_PATH.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"
    )


def save_uploaded_pdf(
    filename: str,
    content: bytes,
    allow_overwrite: bool = False,
) -> Dict[str, Any]:
    """Validate and save an uploaded PDF into data/, preventing duplicate content."""
    ok, validation_msg = validate_pdf_bytes(filename, content)
    if not ok:
        return {
            "ok": False,
            "status": "invalid",
            "filename": Path(filename or "").name,
            "size_bytes": len(content or b""),
            "message": validation_msg,
        }

    safe_name = sanitize_pdf_filename(filename)
    file_hash = compute_bytes_hash(content)
    DATA_PATH.mkdir(parents=True, exist_ok=True)

    # Prevent saving duplicate content under the same or a different filename.
    for existing in list_pdf_files():
        try:
            existing_hash = compute_file_hash(existing)
        except OSError:
            continue
        if existing_hash == file_hash:
            return {
                "ok": True,
                "status": "duplicate",
                "filename": existing.name,
                "uploaded_as": safe_name,
                "size_bytes": len(content),
                "file_hash": file_hash,
                "message": (
                    f"'{safe_name}' has identical content to existing file '{existing.name}'. "
                    "Skipped duplicate save."
                ),
            }

    target = DATA_PATH / safe_name
    existed = target.exists()
    if existed and not allow_overwrite:
        return {
            "ok": False,
            "status": "exists",
            "filename": safe_name,
            "size_bytes": len(content),
            "file_hash": file_hash,
            "message": (
                f"A different file named '{safe_name}' already exists in data/. "
                "Enable overwrite or rename the file before uploading."
            ),
        }

    target.write_bytes(content)
    status = "updated" if existed else "saved"
    action = "Updated" if existed else "Saved"
    return {
        "ok": True,
        "status": status,
        "filename": safe_name,
        "size_bytes": len(content),
        "file_hash": file_hash,
        "message": f"{action} '{safe_name}'. Click 'Index Documents' to add it to ChromaDB.",
    }


def _get_chroma_collection_snapshot() -> Tuple[int, Dict[str, Dict[str, Any]], str | None]:
    """Read chunk counts and per-source hashes from ChromaDB without calling Gemini."""
    if not CHROMA_PATH.exists():
        return 0, {}, None

    try:
        client = chromadb.PersistentClient(path=str(CHROMA_PATH))
        existing_names = [c.name for c in client.list_collections()]
        if COLLECTION_NAME not in existing_names:
            return 0, {}, None
        collection = client.get_collection(COLLECTION_NAME)
        total = collection.count()
        if total == 0:
            return 0, {}, None

        records = collection.get(include=["metadatas"])
        per_source: Dict[str, Dict[str, Any]] = {}
        for meta in records.get("metadatas") or []:
            meta = meta or {}
            src = str(meta.get("source", "unknown.pdf"))
            entry = per_source.setdefault(src, {"chunks": 0, "hashes": set(), "pages": set()})
            entry["chunks"] += 1
            if meta.get("file_hash"):
                entry["hashes"].add(str(meta["file_hash"]))
            if meta.get("page") is not None:
                entry["pages"].add(meta["page"])
        return total, per_source, None
    except Exception as exc:
        return 0, {}, str(exc)


def _count_pdf_pages(pdf_path: Path) -> int:
    try:
        return len(PdfReader(str(pdf_path)).pages)
    except Exception:
        return 0


def _load_pdf_documents(
    pdf_files: List[Path],
    file_hashes: Dict[Path, str],
) -> Tuple[List[Document], List[str]]:
    """Extract text page-by-page from PDFs with 1-based page and hash metadata."""
    documents: List[Document] = []
    skipped: List[str] = []

    for pdf_path in pdf_files:
        try:
            reader = PdfReader(str(pdf_path))
            extracted_any = False
            doc_hash = file_hashes[pdf_path]
            for page_index, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                if not text:
                    continue
                extracted_any = True
                documents.append(
                    Document(
                        page_content=text,
                        metadata={
                            "source": pdf_path.name,
                            "page": page_index,
                            "path": str(pdf_path),
                            "file_hash": doc_hash,
                        },
                    )
                )
            if not extracted_any:
                skipped.append(f"{pdf_path.name} (no extractable text — scanned image PDF?)")
        except Exception as exc:
            skipped.append(f"{pdf_path.name} ({exc})")

    return documents, skipped


def _build_chunks_with_ids(documents: List[Document]) -> Tuple[List[Document], List[str]]:
    """Split documents into chunks and assign deterministic, duplicate-proof IDs."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(documents)
    ids: List[str] = []
    counters: Dict[Tuple[str, int], int] = {}

    for chunk in chunks:
        doc_hash = str(chunk.metadata.get("file_hash", ""))
        page = int(chunk.metadata.get("page", 1))
        key = (doc_hash, page)
        chunk_idx = counters.get(key, 0)
        counters[key] = chunk_idx + 1
        chunk.metadata["chunk_index"] = chunk_idx
        if doc_hash:
            chunk_id = f"{doc_hash[:16]}_p{page}_c{chunk_idx}"
        else:
            content_digest = hashlib.sha256(chunk.page_content.encode("utf-8")).hexdigest()[:16]
            chunk_id = f"{content_digest}_p{page}_c{chunk_idx}"
        ids.append(chunk_id)

    return chunks, ids


def get_kb_stats() -> Dict[str, Any]:
    """Return detailed knowledge base counts and per-document index status."""
    pdf_files = list_pdf_files()
    total_chunks, per_source, chroma_error = _get_chroma_collection_snapshot()

    documents_info: List[Dict[str, Any]] = []
    unindexed_files: List[str] = []
    present_names = {p.name for p in pdf_files}

    for pdf_path in pdf_files:
        try:
            size_bytes = pdf_path.stat().st_size
            file_hash = compute_file_hash(pdf_path)
        except OSError:
            size_bytes = 0
            file_hash = ""
        indexed_entry = per_source.get(pdf_path.name)
        if indexed_entry and indexed_entry["chunks"] > 0:
            hashes = indexed_entry["hashes"]
            if not hashes or file_hash in hashes:
                status = "indexed"
            else:
                status = "outdated"
                unindexed_files.append(pdf_path.name)
            indexed_chunks = indexed_entry["chunks"]
        else:
            status = "unindexed"
            indexed_chunks = 0
            unindexed_files.append(pdf_path.name)

        documents_info.append(
            {
                "filename": pdf_path.name,
                "size_bytes": size_bytes,
                "file_hash": file_hash[:12] if file_hash else "",
                "pages": _count_pdf_pages(pdf_path),
                "chunks": indexed_chunks,
                "indexed": status == "indexed",
                "status": status,
            }
        )

    orphaned_sources = sorted(src for src in per_source if src not in present_names)

    return {
        "pdf_count": len(pdf_files),
        "pdf_files": [p.name for p in pdf_files],
        "chunks": total_chunks,
        "indexed": total_chunks > 0,
        "documents": documents_info,
        "unindexed_files": unindexed_files,
        "orphaned_sources": orphaned_sources,
        "collection_name": COLLECTION_NAME,
        "error": chroma_error,
    }


def delete_document(filename: str) -> Dict[str, Any]:
    """Delete a PDF from data/ and remove its indexed chunks from ChromaDB."""
    try:
        safe_name = sanitize_pdf_filename(filename)
    except ValueError as exc:
        return {"ok": False, "message": str(exc), "removed_chunks": 0, "file_deleted": False}

    target = DATA_PATH / safe_name
    file_existed = target.exists()
    removed_chunks = 0
    file_deleted = False

    if CHROMA_PATH.exists():
        try:
            client = chromadb.PersistentClient(path=str(CHROMA_PATH))
            existing_names = [c.name for c in client.list_collections()]
            if COLLECTION_NAME in existing_names:
                collection = client.get_collection(COLLECTION_NAME)
                matches = collection.get(where={"source": safe_name}, include=[])
                matched_ids = matches.get("ids") or []
                if matched_ids:
                    collection.delete(ids=matched_ids)
                    removed_chunks = len(matched_ids)
        except Exception as exc:
            return {
                "ok": False,
                "message": f"Failed to remove chunks for '{safe_name}' from ChromaDB: {exc}",
                "removed_chunks": 0,
                "file_deleted": False,
            }

    if file_existed:
        try:
            target.unlink()
            file_deleted = True
        except OSError as exc:
            return {
                "ok": False,
                "message": (
                    f"Removed {removed_chunks} chunk(s), but failed to delete file '{safe_name}': {exc}"
                ),
                "removed_chunks": removed_chunks,
                "file_deleted": False,
            }

    if not file_existed and removed_chunks == 0:
        return {
            "ok": False,
            "message": f"Document '{safe_name}' was not found in data/ or ChromaDB.",
            "removed_chunks": 0,
            "file_deleted": False,
        }

    return {
        "ok": True,
        "filename": safe_name,
        "removed_chunks": removed_chunks,
        "file_deleted": file_deleted,
        "message": f"Deleted '{safe_name}' ({removed_chunks} indexed chunk(s) removed).",
    }


def _release_chroma_handles() -> None:
    """Release cached ChromaDB client handles so Windows can remove files cleanly."""
    try:
        from chromadb.api.client import SharedSystemClient

        SharedSystemClient.clear_system_cache()
    except Exception:
        pass


def clear_vector_db(delete_files: bool = False) -> Dict[str, Any]:
    """Delete persisted ChromaDB collection cleanly and verify it is empty."""
    errors: List[str] = []
    files_deleted = 0

    if CHROMA_PATH.exists():
        try:
            client = chromadb.PersistentClient(path=str(CHROMA_PATH))
            existing_names = [c.name for c in client.list_collections()]
            if COLLECTION_NAME in existing_names:
                client.delete_collection(COLLECTION_NAME)
            del client
        except Exception as exc:
            errors.append(f"Could not delete Chroma collection: {exc}")

        _release_chroma_handles()

        try:
            shutil.rmtree(CHROMA_PATH)
        except OSError as exc:
            # On Windows, sqlite/hnsw handles may linger briefly; verify chunk count honestly.
            remaining_chunks, _, snap_err = _get_chroma_collection_snapshot()
            if remaining_chunks > 0 or snap_err:
                errors.append(f"Could not remove chroma_db directory: {exc}")

    if delete_files and DATA_PATH.exists():
        for pdf_path in list_pdf_files():
            try:
                pdf_path.unlink()
                files_deleted += 1
            except OSError as exc:
                errors.append(f"Could not delete {pdf_path.name}: {exc}")

    remaining_chunks, _, snap_err = _get_chroma_collection_snapshot()
    if snap_err:
        errors.append(f"Verification error: {snap_err}")
    if remaining_chunks > 0:
        errors.append(f"ChromaDB still contains {remaining_chunks} chunk(s) after clear attempt.")

    if errors:
        return {
            "ok": False,
            "chunks_remaining": remaining_chunks,
            "files_deleted": files_deleted,
            "message": "Clear incomplete: " + " | ".join(errors),
        }

    msg = "Vector database cleared (0 chunks remaining)."
    if delete_files:
        msg = f"Vector database cleared and {files_deleted} PDF file(s) deleted."
    return {
        "ok": True,
        "chunks_remaining": 0,
        "files_deleted": files_deleted,
        "message": msg,
    }


def _prune_stale_chunks(valid_sources: set[str], current_hashes: Dict[str, str]) -> int:
    """Delete chunks whose source PDF was removed or modified since last indexing."""
    if not CHROMA_PATH.exists():
        return 0
    try:
        client = chromadb.PersistentClient(path=str(CHROMA_PATH))
        if COLLECTION_NAME not in [c.name for c in client.list_collections()]:
            return 0
        collection = client.get_collection(COLLECTION_NAME)
        records = collection.get(include=["metadatas"])
        stale_ids: List[str] = []
        for doc_id, meta in zip(records.get("ids") or [], records.get("metadatas") or []):
            meta = meta or {}
            src = str(meta.get("source", ""))
            stored_hash = str(meta.get("file_hash", ""))
            if src not in valid_sources:
                stale_ids.append(doc_id)
            elif stored_hash and stored_hash != current_hashes.get(src):
                stale_ids.append(doc_id)
            elif not stored_hash:
                # Legacy chunk indexed before hash metadata existed — re-index cleanly.
                stale_ids.append(doc_id)
        if stale_ids:
            collection.delete(ids=stale_ids)
        return len(stale_ids)
    except Exception:
        return 0


def build_vector_db(reset: bool = True) -> Dict[str, Any]:
    """Load PDFs from data/, deduplicate, chunk text, and persist into ChromaDB.

    When reset=False, performs incremental duplicate-safe indexing (skips unchanged
    files whose SHA-256 hash is already stored and removes stale chunks).
    When reset=True, validates API key and extracts PDFs *before* deleting the old
    collection so a failed rebuild never wipes a working knowledge base.
    """
    if not DATA_PATH.exists():
        DATA_PATH.mkdir(parents=True, exist_ok=True)
        return {
            "ok": False,
            "message": f"'{DATA_PATH.name}/' folder was missing and has been created. Add PDF files and try again.",
            "files": [],
            "chunks": 0,
            "added_chunks": 0,
            "skipped": [],
            "duplicates": [],
        }

    pdf_files = list_pdf_files()
    if not pdf_files:
        return {
            "ok": False,
            "message": "No PDF files found in data/. Upload or drop at least one PDF before indexing.",
            "files": [],
            "chunks": 0,
            "added_chunks": 0,
            "skipped": [],
            "duplicates": [],
        }

    # Validate API key before modifying any persisted ChromaDB collection.
    try:
        embeddings = get_embeddings()
    except ValueError as exc:
        return {
            "ok": False,
            "message": str(exc),
            "files": [p.name for p in pdf_files],
            "chunks": 0,
            "added_chunks": 0,
            "skipped": [],
            "duplicates": [],
        }

    # Compute content hashes and deduplicate identical PDFs across filenames.
    unique_files: List[Path] = []
    file_hashes: Dict[Path, str] = {}
    seen_hashes: Dict[str, str] = {}
    duplicates: List[str] = []

    for pdf_path in pdf_files:
        try:
            doc_hash = compute_file_hash(pdf_path)
        except OSError as exc:
            duplicates.append(f"{pdf_path.name} (unreadable: {exc})")
            continue
        if doc_hash in seen_hashes:
            duplicates.append(f"{pdf_path.name} (duplicate of {seen_hashes[doc_hash]})")
            continue
        seen_hashes[doc_hash] = pdf_path.name
        file_hashes[pdf_path] = doc_hash
        unique_files.append(pdf_path)

    valid_sources = {p.name for p in unique_files}
    source_hash_map = {p.name: file_hashes[p] for p in unique_files}

    files_to_index = unique_files
    skipped_existing: List[str] = []
    pruned_chunks = 0

    if not reset:
        pruned_chunks = _prune_stale_chunks(valid_sources, source_hash_map)
        _, existing_per_source, _ = _get_chroma_collection_snapshot()
        files_to_index = []
        for pdf_path in unique_files:
            entry = existing_per_source.get(pdf_path.name)
            if entry and entry["chunks"] > 0 and file_hashes[pdf_path] in entry["hashes"]:
                skipped_existing.append(pdf_path.name)
            else:
                files_to_index.append(pdf_path)

        if not files_to_index:
            total_now, _, _ = _get_chroma_collection_snapshot()
            msg = (
                f"Knowledge base is already up to date ({total_now} chunks from "
                f"{len(skipped_existing)} PDF(s)). No duplicates added."
            )
            if pruned_chunks:
                msg += f" Removed {pruned_chunks} stale chunk(s)."
            if duplicates:
                msg += f" Skipped duplicate(s): {', '.join(duplicates)}."
            return {
                "ok": True,
                "message": msg,
                "files": skipped_existing,
                "chunks": total_now,
                "added_chunks": 0,
                "pruned_chunks": pruned_chunks,
                "skipped": [],
                "duplicates": duplicates,
                "already_indexed": True,
            }

    # Extract and split BEFORE deleting the existing collection on full rebuild.
    documents, skipped = _load_pdf_documents(files_to_index, file_hashes)
    if not documents:
        detail = f" Skipped: {', '.join(skipped)}" if skipped else ""
        return {
            "ok": False,
            "message": f"Could not extract text from any PDF to index.{detail}",
            "files": [p.name for p in files_to_index],
            "chunks": 0,
            "added_chunks": 0,
            "skipped": skipped,
            "duplicates": duplicates,
        }

    chunks, chunk_ids = _build_chunks_with_ids(documents)

    if reset and CHROMA_PATH.exists():
        # Probe embeddings once BEFORE wiping the old index so bad keys/quota never destroy data.
        try:
            _ = embeddings.embed_query("devmind index preflight")
        except Exception as exc:
            classified = classify_api_error(exc)
            return {
                "ok": False,
                "message": f"Embedding API preflight failed (existing index preserved): {classified['message']}",
                "files": [p.name for p in files_to_index],
                "chunks": 0,
                "added_chunks": 0,
                "skipped": skipped,
                "duplicates": duplicates,
            }
        try:
            client = chromadb.PersistentClient(path=str(CHROMA_PATH))
            if COLLECTION_NAME in [c.name for c in client.list_collections()]:
                client.delete_collection(COLLECTION_NAME)
        except Exception:
            shutil.rmtree(CHROMA_PATH, ignore_errors=True)

    try:
        if reset:
            Chroma.from_documents(
                documents=chunks,
                embedding=embeddings,
                ids=chunk_ids,
                collection_name=COLLECTION_NAME,
                persist_directory=str(CHROMA_PATH),
            )
        else:
            db = Chroma(
                collection_name=COLLECTION_NAME,
                persist_directory=str(CHROMA_PATH),
                embedding_function=embeddings,
            )
            db.add_documents(documents=chunks, ids=chunk_ids)
    except Exception as exc:
        classified = classify_api_error(exc)
        return {
            "ok": False,
            "message": f"Failed to build vector database: {classified['message']}",
            "files": [p.name for p in files_to_index],
            "chunks": 0,
            "added_chunks": 0,
            "skipped": skipped,
            "duplicates": duplicates,
        }

    total_now, _, _ = _get_chroma_collection_snapshot()
    indexed_files = sorted({doc.metadata["source"] for doc in documents})
    if reset:
        msg = f"Rebuilt index: {total_now} chunk(s) from {len(indexed_files)} PDF(s)."
    else:
        msg = f"Indexed {len(chunks)} new chunk(s) from {len(indexed_files)} PDF(s) (total: {total_now} chunks)."
    if skipped_existing:
        msg += f" Unchanged skipped: {len(skipped_existing)}."
    if pruned_chunks:
        msg += f" Removed {pruned_chunks} stale chunk(s)."
    if duplicates:
        msg += f" Duplicate(s) ignored: {', '.join(duplicates)}."
    if skipped:
        msg += f" Unreadable/empty skipped: {', '.join(skipped)}."

    return {
        "ok": True,
        "message": msg,
        "files": indexed_files,
        "chunks": total_now,
        "added_chunks": len(chunks),
        "pruned_chunks": pruned_chunks,
        "skipped": skipped,
        "duplicates": duplicates,
        "already_indexed": False,
    }


def _get_vectorstore() -> Chroma:
    """Return a Chroma vectorstore handle for an existing indexed collection."""
    stats = get_kb_stats()
    if stats.get("error"):
        raise RuntimeError(f"ChromaDB error: {stats['error']}")
    if not stats["indexed"]:
        raise FileNotFoundError(
            "Knowledge base is empty or not yet indexed. Upload PDFs and click 'Index Documents'."
        )
    return Chroma(
        collection_name=COLLECTION_NAME,
        persist_directory=str(CHROMA_PATH),
        embedding_function=get_embeddings(),
    )


def get_retriever(k: int = DEFAULT_RETRIEVAL_K):
    """Return a Chroma retriever for the persisted knowledge base."""
    db = _get_vectorstore()
    return db.as_retriever(search_kwargs={"k": k})


def _distance_to_relevance(distance: float) -> float:
    """Convert a non-negative Chroma distance metric to a human-friendly 0..1 score."""
    try:
        val = float(distance)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(val) or math.isinf(val):
        return 0.0
    if val < 0:
        return 0.0
    return round(1.0 / (1.0 + val), 4)


def retrieve_documents(
    query: str,
    k: int = DEFAULT_RETRIEVAL_K,
    raise_on_error: bool = False,
) -> List[Dict[str, Any]]:
    """Retrieve matching chunks with filename, 1-based page metadata, and relevance scores."""
    try:
        db = _get_vectorstore()
        scored_docs = db.similarity_search_with_score(query, k=k)
    except FileNotFoundError:
        if raise_on_error:
            raise
        return []
    except Exception:
        if raise_on_error:
            raise
        return []

    results: List[Dict[str, Any]] = []
    for doc, distance in scored_docs:
        page_raw = doc.metadata.get("page", "?")
        results.append(
            {
                "content": doc.page_content,
                "source": doc.metadata.get("source", "unknown.pdf"),
                "page": page_raw,
                "chunk_index": doc.metadata.get("chunk_index"),
                "score": round(float(distance), 4) if distance is not None else None,
                "relevance": _distance_to_relevance(distance) if distance is not None else None,
            }
        )
    return results


def extract_citations(sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return deduplicated document + page citations from retrieved chunks."""
    seen: set[Tuple[str, str]] = set()
    citations: List[Dict[str, Any]] = []
    for item in sources or []:
        source = str(item.get("source", "unknown.pdf"))
        page = item.get("page", "?")
        key = (source, str(page))
        if key in seen:
            continue
        seen.add(key)
        citations.append(
            {
                "source": source,
                "page": page,
                "label": f"{source}, p.{page}",
                "relevance": item.get("relevance"),
            }
        )
    citations.sort(
        key=lambda c: (
            c["source"].lower(),
            int(c["page"]) if str(c["page"]).isdigit() else 10**9,
            str(c["page"]),
        )
    )
    return citations


if __name__ == "__main__":
    result = build_vector_db(reset=False)
    print(result["message"])
