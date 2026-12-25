"""Deterministic RAG quality & citation evaluation harness for DevMind AI (Phase 6).

Measures:
- Hit@K (did the expected document and page appear in top-k retrieval?)
- Citation Precision (fraction of inline citations backed by retrieved pages)
- Zero-Hallucination Guard (fabricated citations stripped; empty retrieval uncited)

Usage:
    python -m evals.rag_eval
"""

from __future__ import annotations

import hashlib
import math
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from langchain_core.embeddings import Embeddings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import agent, rag


class _KeywordEmbeddings(Embeddings):
    """Deterministic bag-of-keywords embeddings (dim=8) for offline RAG scoring."""

    _KEYWORDS = [
        ("langgraph", "router", "route", "agent"),
        ("chromadb", "vector", "embedding", "index"),
        ("fastapi", "endpoint", "uvicorn", "port"),
        ("streamlit", "sidebar", "voice", "audio"),
        ("backup", "undo", "diff", "approval"),
        ("playbook", "planner", "step", "workflow"),
        ("citation", "page", "source", "pdf"),
        ("secret", "key", "redact", "gitignore"),
    ]

    def _embed(self, text: str) -> list[float]:
        low = (text or "").lower()
        vec = [float(sum(low.count(w) for w in group)) + 0.05 for group in self._KEYWORDS]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def _make_pdf(pages: list[str]) -> bytes:
    """Create a multi-page ASCII PDF for deterministic RAG evaluation."""
    kids_refs = []
    objs: list[bytes] = [b""]  # 1-indexed placeholder for catalog/pages
    page_obj_ids = []
    next_id = 4  # 1=Catalog, 2=Pages, 3=Font
    for text in pages:
        esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET".encode("latin-1")
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)
        kids_refs.append(f"{page_id} 0 R")
        objs.append(
            f"{page_id} 0 obj << /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> "
            f"/MediaBox [0 0 612 792] /Contents {content_id} 0 R >> endobj\n".encode("latin-1")
        )
        objs.append(
            f"{content_id} 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
            + stream
            + b"\nendstream endobj\n"
        )

    header_objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        f"2 0 obj << /Type /Pages /Kids [{' '.join(kids_refs)}] /Count {len(kids_refs)} >> endobj\n".encode("latin-1"),
        b"3 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    all_objs = header_objs + objs[1:]
    buf = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for obj in all_objs:
        offs.append(len(buf))
        buf.extend(obj)
    xref = len(buf)
    buf.extend(f"xref\n0 {len(offs)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offs[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer << /Size {len(offs)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1")
    )
    return bytes(buf)


def run_rag_eval(k: int = 2) -> dict[str, Any]:
    """Run deterministic Hit@K, citation precision, and zero-hallucination scoring."""
    golden_cases = [
        ("How does LangGraph route agent queries?", "arch.pdf", 1),
        ("What vector embedding database stores chunks?", "arch.pdf", 2),
        ("Which port does FastAPI uvicorn serve on?", "ops.pdf", 1),
        ("How do backup undo approvals protect edits?", "ops.pdf", 2),
    ]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        data_dir = root / "data"
        chroma_dir = root / "chroma_db"
        data_dir.mkdir()
        (data_dir / "arch.pdf").write_bytes(
            _make_pdf(
                [
                    "LangGraph router decides between agent RAG route and direct mode.",
                    "ChromaDB vector embedding index stores deterministic chunk hashes.",
                ]
            )
        )
        (data_dir / "ops.pdf").write_bytes(
            _make_pdf(
                [
                    "FastAPI endpoint runs on uvicorn port 8000.",
                    "Phase 2 creates backup undo snapshot with diff approval before editing.",
                ]
            )
        )
        with (
            patch.object(rag, "DATA_PATH", data_dir),
            patch.object(rag, "CHROMA_PATH", chroma_dir),
            patch.object(rag, "COLLECTION_NAME", "rag_eval_" + hashlib.md5(tmp.encode()).hexdigest()[:8]),
            patch.object(rag, "get_embeddings", return_value=_KeywordEmbeddings()),
            patch.object(rag, "GEMINI_EMBEDDING_MODEL", "keyword-eval-v1"),
            patch.object(rag, "require_google_api_key", return_value="OFFLINE_EVAL_KEY_12345"),
        ):
            build = rag.build_vector_db(reset=False)
            if not build["ok"]:
                return {"ok": False, "error": build["message"], "hit_at_k": 0.0, "citation_precision": 0.0, "zero_hallucination": False}

            hits = 0
            case_results = []
            for query, expected_src, expected_page in golden_cases:
                retrieved = rag.retrieve_documents(query, k=k, raise_on_error=True)
                matched = any(
                    r["source"] == expected_src and int(r["page"]) == expected_page for r in retrieved
                )
                if matched:
                    hits += 1
                case_results.append(
                    {
                        "query": query,
                        "expected": f"{expected_src}, p.{expected_page}",
                        "hit": matched,
                        "top_k": [f"{r['source']}, p.{r['page']}" for r in retrieved],
                    }
                )
            try:
                from chromadb.api.client import SharedSystemClient

                SharedSystemClient.clear_system_cache()
            except Exception:
                pass

    # Citation precision check: fabricated citation must be stripped.
    sample_sources = [{"source": "arch.pdf", "page": 1, "content": "LangGraph router", "relevance": 0.9}]
    cleaned_ans, kept = agent._check_references(
        "LangGraph routes queries [arch.pdf, p.1]. Ignored [ghost.pdf, p.99].",
        sample_sources,
    )
    cit_precision = 1.0 if (len(kept) == 1 and kept[0]["label"] == "arch.pdf, p.1" and "ghost.pdf" not in cleaned_ans) else 0.0

    # Zero-hallucination guard on empty sources.
    empty_ans, empty_kept = agent._check_references(
        "No docs matched. Fabricated [fake.pdf, p.4] must be removed.",
        [],
    )
    zero_hallucination = len(empty_kept) == 0 and "fake.pdf" not in empty_ans

    hit_rate = round(hits / len(golden_cases), 4)
    ok = hit_rate >= 1.0 and cit_precision == 1.0 and zero_hallucination
    return {
        "ok": ok,
        "k": k,
        "cases": len(golden_cases),
        "hits": hits,
        "hit_at_k": hit_rate,
        "citation_precision": cit_precision,
        "zero_hallucination": zero_hallucination,
        "details": case_results,
    }


def main() -> int:
    res = run_rag_eval(k=2)
    print(
        f"RAG Eval: ok={res['ok']} | Hit@{res.get('k', 2)}={res['hit_at_k']*100:.1f}% "
        f"| CitationPrecision={res['citation_precision']*100:.1f}% "
        f"| ZeroHallucination={res['zero_hallucination']}"
    )
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
