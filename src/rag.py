"""RAG pipeline using pypdf, RecursiveCharacterTextSplitter, and ChromaDB."""

from __future__ import annotations

import hashlib
import io
import math
import re
import tempfile
import threading
from collections import Counter
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any
from uuid import uuid4

import chromadb
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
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
    redact_secrets,
    require_google_api_key,
)

_store_lock = threading.RLock()


def _serialized(operation):
    """Serialize access to the embedded store across UI sessions and API workers in one process."""

    @wraps(operation)
    def locked(*args, **kwargs):
        with _store_lock:
            return operation(*args, **kwargs)

    return locked


@contextmanager
def workspace_scope(workspace_id: int):
    """Temporarily isolate DATA_PATH and COLLECTION_NAME to a single user workspace."""
    if not isinstance(workspace_id, int) or workspace_id < 1:
        raise ValueError("workspace_id must be a positive integer.")
    global DATA_PATH, COLLECTION_NAME
    with _store_lock:
        prev_data = DATA_PATH
        prev_col = COLLECTION_NAME
        workspace = prev_data / f"ws_{workspace_id}"
        if workspace.is_symlink() or workspace.is_junction():
            raise ValueError("Linked workspace directories are unsupported.")
        DATA_PATH = workspace
        COLLECTION_NAME = f"{prev_col}_ws_{workspace_id}"
        try:
            yield {"workspace_id": workspace_id, "data_path": DATA_PATH, "collection_name": COLLECTION_NAME}
        finally:
            DATA_PATH = prev_data
            COLLECTION_NAME = prev_col


_SESSION_ID_RE = re.compile(r"^[a-f0-9]{12,32}$")


@contextmanager
def session_scope(session_id: str):
    """Temporarily isolate DATA_PATH and COLLECTION_NAME to a single browser session."""
    cleaned = (session_id or "").strip().lower()
    if not _SESSION_ID_RE.fullmatch(cleaned):
        raise ValueError("session_id must be 12-32 lowercase hex characters.")
    global DATA_PATH, COLLECTION_NAME
    with _store_lock:
        prev_data = DATA_PATH
        prev_col = COLLECTION_NAME
        session_dir = prev_data / f"s_{cleaned}"
        if session_dir.is_symlink() or session_dir.is_junction():
            raise ValueError("Linked session directories are unsupported.")
        DATA_PATH = session_dir
        COLLECTION_NAME = f"{prev_col}_s_{cleaned}"
        try:
            yield {"session_id": cleaned, "data_path": DATA_PATH, "collection_name": COLLECTION_NAME}
        finally:
            DATA_PATH = prev_data
            COLLECTION_NAME = prev_col


_LEX_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")


def hybrid_rerank(
    query: str,
    candidates: list[dict[str, Any]],
    k: int = DEFAULT_RETRIEVAL_K,
    rrf_k: int = 60,
) -> list[dict[str, Any]]:
    """Fuse dense vector rank with exact lexical token overlap using Reciprocal Rank Fusion."""
    if not candidates or len(candidates) <= 1:
        return candidates[:k]

    query_tokens = set(_LEX_TOKEN_RE.findall((query or "").lower()))
    if not query_tokens:
        return candidates[:k]

    # Dense vector ranking follows incoming candidate order (lowest distance first).
    vec_rank = {idx: rank for rank, idx in enumerate(range(len(candidates)), start=1)}

    def _lex_score(text: str) -> float:
        doc_tokens = _LEX_TOKEN_RE.findall((text or "").lower())
        if not doc_tokens:
            return 0.0
        counts = Counter(doc_tokens)
        return sum(1.0 + math.log(counts[t]) for t in query_tokens if counts[t] > 0)

    lex_scores = [(idx, _lex_score(item.get("content", ""))) for idx, item in enumerate(candidates)]
    lex_ordered = sorted(lex_scores, key=lambda pair: (-pair[1], pair[0]))
    lex_rank = {idx: rank for rank, (idx, _) in enumerate(lex_ordered, start=1)}

    fused: list[tuple[float, int, dict[str, Any]]] = []
    for idx, item in enumerate(candidates):
        lex_val = dict(lex_scores)[idx]
        # Give lexical rank weight only when query tokens actually match the chunk.
        score = 1.0 / (rrf_k + vec_rank[idx])
        if lex_val > 0:
            score += 1.0 / (rrf_k + lex_rank[idx])
        enriched = {**item, "rrf_score": round(score, 6)}
        fused.append((score, idx, enriched))

    fused.sort(key=lambda t: (-t[0], t[1]))
    return [item for _, _, item in fused[:k]]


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
    safe_name = (filename or "").strip()
    if (
        not safe_name
        or len(safe_name.encode("utf-8")) > 240
        or re.search(r'[\x00-\x1f<>:"/\\|?*\[\]]', safe_name)
        or re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", safe_name.split(".")[0].rstrip())
    ):
        raise ValueError("Invalid filename. Use a single portable PDF filename.")
    if not safe_name.lower().endswith(".pdf") or not safe_name[:-4].strip(". "):
        raise ValueError("Only PDF files (.pdf) are supported.")
    return safe_name


def validate_pdf_bytes(filename: str, content: bytes) -> tuple[bool, str]:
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
        if reader.is_encrypted:
            return False, "Encrypted PDFs are unsupported. Upload an unlocked copy."
        if len(reader.pages) == 0:
            return False, "PDF contains zero pages."
    except Exception:
        return False, "Could not parse PDF file. Check that it opens in a PDF reader."

    return True, "Valid PDF."


@_serialized
def list_pdf_files() -> list[Path]:
    """Return all PDF files found under the data directory."""
    if not DATA_PATH.exists():
        return []
    return sorted(
        p
        for p in DATA_PATH.rglob("*")
        if p.is_file()
        # The shared API and Streamlit root library must never enumerate private workspace/session PDFs.
        and not re.fullmatch(r"ws_[0-9]+", p.relative_to(DATA_PATH).parts[0], re.IGNORECASE)
        and not re.fullmatch(r"s_[a-f0-9]{12,32}", p.relative_to(DATA_PATH).parts[0], re.IGNORECASE)
        and p.suffix.lower() == ".pdf"
        and not p.is_symlink()
        and p.resolve().is_relative_to(DATA_PATH.resolve())
    )


def _source(path: Path) -> str:
    return path.relative_to(DATA_PATH).as_posix()


@_serialized
def save_uploaded_pdf(
    filename: str,
    content: bytes,
    allow_overwrite: bool = False,
) -> dict[str, Any]:
    try:
        return _save_pdf(filename, content, allow_overwrite)
    except OSError as exc:
        return {
            "ok": False,
            "status": "storage_error",
            "message": f"Could not save PDF: {redact_secrets(str(exc))}",
        }


def _save_pdf(
    filename: str,
    content: bytes,
    allow_overwrite: bool = False,
) -> dict[str, Any]:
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
        existing_hash = compute_file_hash(existing)
        if existing_hash == file_hash:
            return {
                "ok": True,
                "status": "duplicate",
                "filename": _source(existing),
                "uploaded_as": safe_name,
                "size_bytes": len(content),
                "file_hash": file_hash,
                "message": (
                    f"'{safe_name}' has identical content to existing file '{_source(existing)}'. "
                    "Skipped duplicate save."
                ),
            }

    target = DATA_PATH / safe_name
    if target.is_symlink():
        return {"ok": False, "status": "invalid", "message": "Cannot replace a linked file."}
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

    with tempfile.NamedTemporaryFile(dir=DATA_PATH, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.close()
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    status = "updated" if existed else "saved"
    action = "Updated" if existed else "Saved"
    return {
        "ok": True,
        "status": status,
        "filename": safe_name,
        "size_bytes": len(content),
        "file_hash": file_hash,
        "message": f"{action} '{safe_name}'. Index the library to make it searchable.",
    }


def _collection(client):
    if COLLECTION_NAME in {item.name for item in client.list_collections()}:
        return client.get_collection(COLLECTION_NAME)
    return None


def _snapshot(collection) -> dict[str, dict[str, Any]]:
    """Read metadata without loading documents or embeddings."""
    if collection is None:
        return {}
    records = collection.get(include=["metadatas"])
    per_source = {}
    for chunk_id, meta in zip(records["ids"], records["metadatas"], strict=True):
        meta = meta or {}
        source = meta.get("source", "")
        entry = per_source.setdefault(source, {"ids": [], "hashes": set(), "expected": set()})
        entry["ids"].append(chunk_id)
        entry["hashes"].add(meta.get("file_hash"))
        entry["expected"].add(meta.get("chunk_count"))
    if collection.count() != len(records["ids"]):
        raise RuntimeError("Incomplete index metadata. Retry or rebuild the index.")
    return per_source


def _current(entry, digest: str) -> bool:
    return bool(
        entry and digest and entry["hashes"] == {digest} and entry["expected"] == {len(entry["ids"])}
    )


def _model_matches(collection) -> bool:
    return (
        collection is None
        or (collection.metadata or {}).get("embedding_model") == GEMINI_EMBEDDING_MODEL
    )


def _count_pdf_pages(pdf_path: Path) -> int:
    try:
        return len(PdfReader(str(pdf_path)).pages)
    except Exception:
        return 0


def _load_pdf_documents(
    pdf_files: list[Path],
    file_hashes: dict[Path, str],
) -> tuple[list[Document], list[str]]:
    """Extract text page-by-page from PDFs with 1-based page and hash metadata."""
    documents: list[Document] = []
    skipped: list[str] = []

    for pdf_path in pdf_files:
        try:
            reader = PdfReader(str(pdf_path))
            if reader.is_encrypted:
                raise ValueError("Encrypted PDF")
            pages = []
            doc_hash = file_hashes[pdf_path]
            for page_index, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                if not text:
                    continue
                pages.append(
                    Document(
                        page_content=text,
                        metadata={
                            "source": _source(pdf_path),
                            "page": page_index,
                            "file_hash": doc_hash,
                        },
                    )
                )
            documents.extend(pages)
            if not pages:
                skipped.append(f"{pdf_path.name} (no extractable text — scanned image PDF?)")
        except Exception as exc:
            skipped.append(f"{_source(pdf_path)} ({redact_secrets(str(exc))})")

    return documents, skipped


def _build_chunks_with_ids(documents: list[Document]) -> tuple[list[Document], list[str]]:
    """Split documents into chunks and assign deterministic, duplicate-proof IDs."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(documents)
    ids: list[str] = []
    counters: dict[tuple[str, int], int] = {}

    for chunk in chunks:
        doc_hash = str(chunk.metadata.get("file_hash", ""))
        page = int(chunk.metadata.get("page", 1))
        key = (doc_hash, page)
        chunk_idx = counters.get(key, 0)
        counters[key] = chunk_idx + 1
        chunk.metadata["chunk_index"] = chunk_idx
        if doc_hash:
            chunk_id = f"{doc_hash}_p{page}_c{chunk_idx}"
        else:
            content_digest = hashlib.sha256(chunk.page_content.encode("utf-8")).hexdigest()[:16]
            chunk_id = f"{content_digest}_p{page}_c{chunk_idx}"
        ids.append(chunk_id)

    counts = Counter(c.metadata["source"] for c in chunks)
    for chunk in chunks:
        chunk.metadata["chunk_count"] = counts[chunk.metadata["source"]]
    return chunks, ids


@_serialized
def get_kb_stats() -> dict[str, Any]:
    """Report physical counts separately from documents safe to search."""
    pdf_files, records, errors = [], {}, []
    compatible = True
    try:
        pdf_files = list_pdf_files()
        if CHROMA_PATH.exists():
            with chromadb.PersistentClient(path=str(CHROMA_PATH)) as client:
                collection = _collection(client)
                records = _snapshot(collection)
                compatible = _model_matches(collection)
    except Exception as exc:
        errors.append(redact_secrets(str(exc)) or "Cannot read the document index.")

    docs, indexed, pending = [], [], []
    seen = {}
    for path in pdf_files:
        name = _source(path)
        try:
            size, digest = path.stat().st_size, compute_file_hash(path)
        except OSError:
            size, digest = 0, ""
            errors.append(f"Could not read {name}.")
        entry = records.get(name)
        duplicate = seen.get(digest)
        if duplicate:
            status = "duplicate"
        elif compatible and _current(entry, digest):
            indexed.append(name)
            status = "indexed"
        else:
            pending.append(name)
            status = "outdated" if entry else "unindexed"
        if digest:
            seen.setdefault(digest, name)
        docs.append(
            {
                "filename": name,
                "size_bytes": size,
                "file_hash": digest[:12],
                "pages": _count_pdf_pages(path),
                "chunks": len(entry["ids"]) if entry else 0,
                "indexed": status == "indexed",
                "status": status,
                "duplicate_of": duplicate,
            }
        )

    if not compatible and records:
        errors.append("Embedding model changed or index predates model tracking. Run Full rebuild.")
    names = [d["filename"] for d in docs]
    return {
        "pdf_count": len(names),
        "pdf_files": names,
        "chunks": sum(len(entry["ids"]) for entry in records.values()),
        "indexed": bool(indexed),
        "indexed_files": indexed,
        "documents": docs,
        "unindexed_files": pending,
        "orphaned_sources": sorted(set(records) - set(names)),
        "collection_name": COLLECTION_NAME,
        "error": " ".join(errors) or None,
    }


@_serialized
def delete_document(filename: str) -> dict[str, Any]:
    """Remove a known source. Never construct an unlink path from request text."""
    removed = 0
    failure = {"ok": False, "removed_chunks": 0, "file_deleted": False}
    try:
        paths = {_source(p): p for p in list_pdf_files()}
        if filename not in paths:
            try:
                filename = sanitize_pdf_filename(filename)
            except ValueError as exc:
                return {**failure, "status": "invalid", "message": str(exc)}
        target = paths.get(filename)
        if CHROMA_PATH.exists():
            with chromadb.PersistentClient(path=str(CHROMA_PATH)) as client:
                collection = _collection(client)
                if collection is not None:
                    where = {"source": filename}
                    matches = collection.get(where=where, include=[])["ids"]
                    if matches:
                        collection.delete(where=where)
                        if collection.get(where=where, include=[])["ids"]:
                            raise RuntimeError("Some chunks remain in the index.")
                        removed = len(matches)
        if target:
            target.unlink()
        elif not removed:
            return {**failure, "status": "missing", "message": "Document not found."}
    except Exception as exc:
        return {
            **failure,
            "removed_chunks": removed,
            "status": "storage_error",
            "message": f"Deletion incomplete ({removed} chunks removed). {redact_secrets(str(exc))}",
        }
    return {
        "ok": True,
        "filename": filename,
        "removed_chunks": removed,
        "file_deleted": bool(target),
        "message": f"Deleted {filename} and {removed} indexed chunks.",
    }


@_serialized
def clear_vector_db(delete_files: bool = False) -> dict[str, Any]:
    """Clear only our named collection. Keep PDFs if Chroma cannot confirm deletion."""
    deleted, remaining = 0, None
    try:
        if CHROMA_PATH.exists():
            with chromadb.PersistentClient(path=str(CHROMA_PATH)) as client:
                if _collection(client) is not None:
                    client.delete_collection(COLLECTION_NAME)
                if _collection(client) is not None:
                    raise RuntimeError("Collection still exists after deletion.")
        remaining = 0
        if delete_files:
            for path in list_pdf_files():
                path.unlink()
                deleted += 1
    except Exception as exc:
        return {
            "ok": False,
            "chunks_remaining": remaining,
            "files_deleted": deleted,
            "message": f"Clear incomplete ({deleted} PDFs deleted). {redact_secrets(str(exc))}",
        }
    return {
        "ok": True,
        "chunks_remaining": 0,
        "files_deleted": deleted,
        "message": f"Index cleared. {deleted} PDF files deleted.",
    }


def _copy_chunks(old, stage, ids: list[str]) -> None:
    """Copy retained vectors in bounded batches without contacting Gemini."""
    for offset in range(0, len(ids), 128):
        batch = old.get(ids=ids[offset : offset + 128], include=["documents", "metadatas", "embeddings"])
        stage.add(**{k: batch[k] for k in ("ids", "documents", "metadatas", "embeddings")})


def _publish(client, old, stage, expected_ids: set[str]) -> str | None:
    """Verify the candidate before renaming. Restore the old name on swap failure."""
    if set(stage.get(include=[])["ids"]) != expected_ids or stage.count() != len(expected_ids):
        raise RuntimeError("Staged chunk verification failed.")
    backup_name = f"devmind-backup-{uuid4().hex}"
    if old is not None:
        old.modify(name=backup_name)
    try:
        stage.modify(name=COLLECTION_NAME)
    except Exception:
        if old is not None:
            old.modify(name=COLLECTION_NAME)
        raise
    if old is not None:
        try:
            client.delete_collection(backup_name)
        except Exception:
            return f"Index replaced, but backup collection {backup_name} could not be removed."
    return None


def _stage_index(client, old, keep: list[str], chunks: list[Document], ids: list[str], reset: bool):
    stage_name = f"devmind-build-{uuid4().hex}"
    stage = client.create_collection(stage_name, metadata={"embedding_model": GEMINI_EMBEDDING_MODEL})
    try:
        _copy_chunks(old, stage, keep)
        if chunks:
            embeddings = get_embeddings()
            if reset and old is not None:
                embeddings.embed_query("devmind index preflight")
            for offset in range(0, len(chunks), 64):
                batch = chunks[offset : offset + 64]
                texts = [chunk.page_content for chunk in batch]
                vectors = embeddings.embed_documents(texts)
                if len(vectors) != len(batch):
                    raise RuntimeError("Gemini returned an incomplete vector batch.")
                stage.add(
                    ids=ids[offset : offset + 64],
                    documents=texts,
                    embeddings=vectors,
                    metadatas=[chunk.metadata for chunk in batch],
                )
        return _publish(client, old, stage, set(keep + ids))
    except Exception:
        if stage_name in {item.name for item in client.list_collections()}:
            client.delete_collection(stage_name)
        raise


@_serialized
def build_vector_db(reset: bool = False) -> dict[str, Any]:
    """Prepare a complete replacement before retiring any existing vectors."""
    result = {
        "ok": False,
        "files": [],
        "chunks": None,
        "added_chunks": 0,
        "duplicates": [],
        "skipped": [],
        "pruned_chunks": 0,
    }
    previous_id = None
    try:
        DATA_PATH.mkdir(parents=True, exist_ok=True)
        paths = list_pdf_files()
        if not paths:
            return {**result, "kind": "input", "message": "No PDF files found. Upload a PDF first."}
        hashes, seen = {}, {}
        for path in paths:
            digest = compute_file_hash(path)
            if digest in seen:
                result["duplicates"].append(f"{_source(path)} (duplicate of {seen[digest]})")
                continue
            seen[digest] = _source(path)
            hashes[path] = digest

        with chromadb.PersistentClient(path=str(CHROMA_PATH)) as client:
            old = _collection(client)
            previous_id = old.id if old is not None else None
            records = _snapshot(old)
            before = sum(len(entry["ids"]) for entry in records.values())
            result["chunks"] = before
            if not reset and before and not _model_matches(old):
                return {
                    **result,
                    "kind": "conflict",
                    "message": "Model metadata differs. Run Full rebuild.",
                }
            keep, changed = [], []
            for path, digest in hashes.items():
                entry = records.get(_source(path))
                if not reset and _current(entry, digest):
                    keep.extend(entry["ids"])
                else:
                    changed.append(path)

            documents, skipped = _load_pdf_documents(changed, hashes)
            if skipped:
                return {
                    **result,
                    "skipped": skipped,
                    "kind": "input",
                    "message": "No changes applied. Check unreadable or scanned PDFs: "
                    + ", ".join(skipped),
                }
            chunks, ids = _build_chunks_with_ids(documents)
            pruned = before - len(keep)
            unchanged = not changed and not pruned
            warning = None
            if not unchanged:
                if not ids and not keep:
                    raise ValueError("No extractable PDF text.")
                warning = _stage_index(client, old, keep, chunks, ids, reset)

            total = len(keep) + len(ids)
            if unchanged:
                message = f"Index already up to date. {total} chunks."
            else:
                message = (
                    f"Indexed {len(ids)} chunks. {total} searchable chunks across {len(hashes)} PDFs."
                )
            if result["duplicates"]:
                message += f" Ignored {len(result['duplicates'])} duplicate PDFs."
            return {
                **result,
                "ok": True,
                "already_indexed": unchanged,
                "message": message,
                "warning": warning,
                "files": list(seen.values()),
                "chunks": total,
                "added_chunks": len(ids),
                "pruned_chunks": pruned,
            }
    except Exception as exc:
        error = classify_api_error(exc)
        try:
            with chromadb.PersistentClient(path=str(CHROMA_PATH)) as client:
                current = _collection(client)
                preserved = (
                    current is not None
                    and current.id == previous_id
                    and current.count() == result["chunks"]
                )
        except Exception:
            preserved = False
        detail = " Existing index preserved." if preserved else " Check the library status."
        return {
            **result,
            "kind": error["kind"],
            "message": f"Indexing failed. {error['message']}{detail}",
        }


class _LibraryRetriever(BaseRetriever):
    k: int

    def _get_relevant_documents(self, query: str, *, run_manager):
        return [
            Document(
                page_content=item["content"], metadata={k: v for k, v in item.items() if k != "content"}
            )
            for item in retrieve_documents(query, self.k, raise_on_error=True)
        ]


def get_retriever(k: int = DEFAULT_RETRIEVAL_K):
    """A LangChain retriever that rechecks freshness on every invocation."""
    return _LibraryRetriever(k=k)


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


@_serialized
def retrieve_documents(
    query: str,
    k: int = DEFAULT_RETRIEVAL_K,
    raise_on_error: bool = False,
    *,
    filenames: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Only an empty library may return [] without querying. Backend errors propagate."""
    stats = get_kb_stats()
    if stats["error"]:
        raise RuntimeError(stats["error"])
    if not stats["indexed"]:
        if raise_on_error:
            raise FileNotFoundError(
                "No current documents are indexed. Upload a PDF and index the library."
            )
        return []

    selected = stats["indexed_files"]
    if filenames:
        selected = [name for name in selected if name in filenames]
        if not selected:
            raise FileNotFoundError("The requested PDF is unavailable or needs indexing.")
    with chromadb.PersistentClient(path=str(CHROMA_PATH)) as client:
        db = Chroma(
            collection_name=COLLECTION_NAME,
            client=client,
            embedding_function=get_embeddings(),
            create_collection_if_not_exists=False,
        )
        fetch_k = min(max(k * 2, k), stats["chunks"])
        scored_docs = db.similarity_search_with_score(query, k=fetch_k, filter={"source": {"$in": selected}})
    results: list[dict[str, Any]] = []
    for doc, distance in scored_docs:
        page_raw = doc.metadata.get("page")
        if not isinstance(page_raw, int) or page_raw < 1 or not doc.metadata.get("source"):
            raise RuntimeError("Missing source or page metadata. Rebuild the library.")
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
    return hybrid_rerank(query, results, k=k)


def extract_citations(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return deduplicated document + page citations from retrieved chunks."""
    seen: set[tuple[str, str]] = set()
    citations: list[dict[str, Any]] = []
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
