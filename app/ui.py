"""Streamlit chat interface and document manager for DevMind AI."""

from __future__ import annotations

import hashlib
import os
import sys
from datetime import datetime
from typing import Any, Dict, List

import streamlit as st

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import ask_devmind
from src.config import (
    GEMINI_CHAT_MODEL,
    GEMINI_EMBEDDING_MODEL,
    is_api_key_configured,
    validate_api_key_live,
)
from src.rag import (
    build_vector_db,
    clear_vector_db,
    delete_document,
    get_kb_stats,
    save_uploaded_pdf,
)

st.set_page_config(
    page_title="DevMind AI — Agentic RAG Assistant",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
    .block-container {
        padding-top: 3.2rem;
        padding-bottom: 2.5rem;
        max-width: 1100px;
    }
    .dm-hero {
        background: linear-gradient(135deg, #111827 0%, #1e293b 55%, #1d4ed8 100%);
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 16px;
        padding: 1.35rem 1.6rem;
        margin-bottom: 1.15rem;
        color: #f8fafc;
        box-shadow: 0 10px 28px rgba(15, 23, 42, 0.18);
    }
    .dm-hero h1 {
        margin: 0;
        font-size: 1.85rem;
        font-weight: 750;
        letter-spacing: -0.02em;
        color: #f8fafc;
    }
    .dm-hero p {
        margin: 0.35rem 0 0.75rem 0;
        color: #cbd5e1;
        font-size: 0.96rem;
    }
    .dm-pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 0.45rem;
    }
    .dm-pill {
        display: inline-block;
        padding: 0.22rem 0.65rem;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 600;
        background: rgba(255, 255, 255, 0.12);
        border: 1px solid rgba(255, 255, 255, 0.2);
        color: #f1f5f9;
    }
    .dm-mode-badge {
        display: inline-block;
        padding: 0.18rem 0.6rem;
        border-radius: 999px;
        font-size: 0.74rem;
        font-weight: 650;
        margin-bottom: 0.45rem;
    }
    .dm-mode-rag {
        background: rgba(59, 130, 246, 0.22);
        color: #93c5fd;
        border: 1px solid rgba(96, 165, 250, 0.45);
    }
    .dm-mode-direct {
        background: rgba(16, 185, 129, 0.2);
        color: #6ee7b7;
        border: 1px solid rgba(52, 211, 153, 0.42);
    }
    .dm-mode-warn {
        background: rgba(245, 158, 11, 0.2);
        color: #fcd34d;
        border: 1px solid rgba(251, 191, 36, 0.45);
    }
    .dm-mode-err {
        background: rgba(239, 68, 68, 0.2);
        color: #fca5a5;
        border: 1px solid rgba(248, 113, 113, 0.45);
    }
    .dm-citation-bar {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
        margin: 0.6rem 0 0.4rem 0;
        align-items: center;
    }
    .dm-citation-chip {
        display: inline-block;
        padding: 0.16rem 0.55rem;
        border-radius: 6px;
        font-size: 0.76rem;
        font-weight: 600;
        background: rgba(59, 130, 246, 0.18);
        border: 1px solid rgba(96, 165, 250, 0.42);
        color: #bfdbfe;
    }
    .dm-source-card {
        padding: 0.65rem 0.85rem;
        border-radius: 10px;
        border: 1px solid rgba(148, 163, 184, 0.35);
        background: rgba(148, 163, 184, 0.08);
        margin-bottom: 0.55rem;
    }
    .dm-doc-status-ok { color: #4ade80; font-weight: 600; font-size: 0.76rem; }
    .dm-doc-status-pending { color: #fbbf24; font-weight: 600; font-size: 0.76rem; }
    .dm-empty-card {
        border: 1px dashed rgba(148, 163, 184, 0.45);
        border-radius: 14px;
        padding: 1.25rem 1.4rem;
        margin-bottom: 1rem;
        background: rgba(148, 163, 184, 0.04);
    }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

# Session state initialization
if "messages" not in st.session_state:
    st.session_state.messages = []
if "processed_uploads" not in st.session_state:
    st.session_state.processed_uploads = set()
if "upload_feedback" not in st.session_state:
    st.session_state.upload_feedback = []
if "live_key_check" not in st.session_state:
    st.session_state.live_key_check = None
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _mode_badge_html(mode: str) -> str:
    if mode == "RAG + Agent":
        cls = "dm-mode-rag"
    elif mode == "Direct GenAI":
        cls = "dm-mode-direct"
    elif mode in {"RAG Fallback (No Docs Matched)", "RAG Error (Fallback)", "Configuration Required"}:
        cls = "dm-mode-warn"
    else:
        cls = "dm-mode-err"
    return f'<span class="dm-mode-badge {cls}">{mode}</span>'


def _render_citations(citations: List[Dict[str, Any]]) -> None:
    if not citations:
        return
    chips = "".join(
        f'<span class="dm-citation-chip">📄 {c.get("label", f"{c.get("source")}, p.{c.get("page")}")}</span>'
        for c in citations
    )
    st.markdown(
        f'<div class="dm-citation-bar"><span style="font-size:0.78rem;font-weight:600;opacity:0.8;">Sources:</span>{chips}</div>',
        unsafe_allow_html=True,
    )


def _render_sources(
    sources: List[Dict[str, Any]],
    standalone_query: str = "",
    original_query: str = "",
) -> None:
    if not sources:
        return
    with st.expander(f"Inspect Retrieved Chunks ({len(sources)})", expanded=False):
        if standalone_query and original_query and standalone_query.strip().lower() != original_query.strip().lower():
            st.caption(f"Contextualized search query: `{standalone_query}`")
        for idx, src in enumerate(sources, start=1):
            relevance = src.get("relevance")
            rel_text = f" · Relevance: **{relevance * 100:.0f}%**" if isinstance(relevance, (int, float)) else ""
            content_preview = src.get("content", "")
            if len(content_preview) > 550:
                content_preview = content_preview[:550] + "..."
            st.markdown(
                f'<div class="dm-source-card"><strong>{idx}. {src.get("source", "unknown.pdf")}</strong> '
                f'— Page {src.get("page", "?")}{rel_text}</div>',
                unsafe_allow_html=True,
            )
            st.caption(content_preview)


def _export_chat_markdown(messages: List[Dict[str, Any]]) -> str:
    lines = [
        "# DevMind AI Conversation Export",
        f"_Exported: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_",
        "",
    ]
    for msg in messages:
        role_label = "User" if msg["role"] == "user" else f"DevMind AI ({msg.get('mode', 'Assistant')})"
        lines.append(f"## {role_label}")
        lines.append(msg.get("content", ""))
        cits = msg.get("citations") or []
        if cits:
            labels = ", ".join(c.get("label", "") for c in cits if c.get("label"))
            lines.append(f"\n**Citations:** {labels}")
        lines.append("")
    return "\n".join(lines)


def _run_chat_turn(prompt: str) -> None:
    history = [
        {"role": m["role"], "content": m["content"], "mode": m.get("mode", "")}
        for m in st.session_state.messages
    ]

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Routing query & generating response..."):
            res = ask_devmind(prompt, chat_history=history)

        st.markdown(_mode_badge_html(res["mode"]), unsafe_allow_html=True)

        if res.get("retrieval_error"):
            st.warning(f"Document retrieval failed: {res['retrieval_error']}")

        if res["error"]:
            st.error(res["answer"])
        else:
            st.markdown(res["answer"])

        citations = res.get("citations", [])
        _render_citations(citations)
        _render_sources(
            res.get("sources", []),
            standalone_query=res.get("standalone_query", ""),
            original_query=prompt,
        )

        st.session_state.messages.append(
            {
                "role": "assistant",
                "mode": res["mode"],
                "content": res["answer"],
                "sources": res.get("sources", []),
                "citations": citations,
                "standalone_query": res.get("standalone_query", ""),
                "original_query": prompt,
                "retrieval_error": res.get("retrieval_error"),
                "error": res.get("error"),
            }
        )


# Read KB stats once per render
stats = get_kb_stats()
key_configured = is_api_key_configured()

# ---------------------------------------------------------------------------
# Sidebar — System Status, Knowledge Base & Document Management
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### System Status")
    if key_configured:
        live_status = st.session_state.live_key_check
        if live_status and live_status.get("ok"):
            st.success("API Key verified live")
        elif live_status and not live_status.get("ok"):
            st.error(live_status.get("message", "Live check failed."))
        else:
            st.info("API Key configured in `.env`")
    else:
        st.warning("API Key missing / placeholder")

    st.caption(f"Chat: `{GEMINI_CHAT_MODEL}`")
    st.caption(f"Embeddings: `{GEMINI_EMBEDDING_MODEL}`")

    if st.button("Verify API Key & Models", use_container_width=True):
        with st.spinner("Checking Gemini API..."):
            st.session_state.live_key_check = validate_api_key_live()
        st.rerun()

    st.divider()
    st.markdown("### Knowledge Base")

    m1, m2, m3 = st.columns(3)
    m1.metric("PDFs", stats["pdf_count"])
    m2.metric("Chunks", stats["chunks"])
    m3.metric("Pending", len(stats.get("unindexed_files", [])))

    if stats.get("error"):
        st.error(f"ChromaDB status error: {stats['error']}")
    elif stats.get("unindexed_files"):
        st.warning(
            f"{len(stats['unindexed_files'])} document(s) pending indexing: "
            + ", ".join(f"`{name}`" for name in stats["unindexed_files"][:4])
        )
    if stats.get("orphaned_sources"):
        st.caption(
            f"Stale indexed sources (missing file): {', '.join(stats['orphaned_sources'])}"
        )

    # Document uploader (deduplicated per session so reruns never re-save/spam)
    allow_overwrite = st.checkbox(
        "Allow overwriting same filename",
        value=False,
        help="Replaces an existing PDF in data/ if you upload a revised version with the same name.",
    )
    uploaded_files = st.file_uploader(
        "Upload PDF document(s)",
        type=["pdf"],
        accept_multiple_files=True,
    )
    if uploaded_files:
        new_feedback = []
        for uf in uploaded_files:
            raw_bytes = bytes(uf.getbuffer())
            upload_token = f"{uf.name}:{hashlib.sha256(raw_bytes).hexdigest()[:16]}:{allow_overwrite}"
            if upload_token in st.session_state.processed_uploads:
                continue
            save_res = save_uploaded_pdf(uf.name, raw_bytes, allow_overwrite=allow_overwrite)
            st.session_state.processed_uploads.add(upload_token)
            if save_res["ok"]:
                level = "info" if save_res["status"] == "duplicate" else "success"
            else:
                level = "error"
            new_feedback.append((level, save_res["message"]))
        if new_feedback:
            st.session_state.upload_feedback = new_feedback
            st.rerun()

    if st.session_state.upload_feedback:
        for level, msg in st.session_state.upload_feedback:
            if level == "success":
                st.success(msg)
            elif level == "info":
                st.info(msg)
            else:
                st.error(msg)
        if st.button("Dismiss upload notices", use_container_width=True):
            st.session_state.upload_feedback = []
            st.rerun()

    col_idx1, col_idx2 = st.columns(2)
    with col_idx1:
        if st.button(
            "Index New",
            type="primary",
            use_container_width=True,
            help="Duplicate-safe incremental indexing (skips unchanged PDFs).",
        ):
            with st.spinner("Indexing new/updated PDFs..."):
                result = build_vector_db(reset=False)
            if result["ok"]:
                st.toast(result["message"], icon="✅")
                st.success(result["message"])
                st.session_state.upload_feedback = []
                st.rerun()
            else:
                st.error(result["message"])
    with col_idx2:
        if st.button(
            "Full Rebuild",
            use_container_width=True,
            help="Re-embeds all PDFs after validating the API key.",
        ):
            with st.spinner("Rebuilding vector index..."):
                result = build_vector_db(reset=True)
            if result["ok"]:
                st.toast(result["message"], icon="✅")
                st.success(result["message"])
                st.session_state.upload_feedback = []
                st.rerun()
            else:
                st.error(result["message"])

    # Per-document management list
    docs_info = stats.get("documents", [])
    if docs_info:
        with st.expander(f"Manage Documents ({len(docs_info)})", expanded=True):
            for doc in docs_info:
                fname = doc["filename"]
                status = doc["status"]
                if status == "indexed":
                    status_html = f'<span class="dm-doc-status-ok">● Indexed ({doc["chunks"]} ch.)</span>'
                elif status == "outdated":
                    status_html = '<span class="dm-doc-status-pending">● Outdated</span>'
                else:
                    status_html = '<span class="dm-doc-status-pending">● Not indexed</span>'

                dcol1, dcol2 = st.columns([4, 1])
                with dcol1:
                    st.markdown(f"**`{fname}`**", unsafe_allow_html=False)
                    st.markdown(
                        f'{status_html} · {doc["pages"]} p. · {_format_size(doc["size_bytes"])}',
                        unsafe_allow_html=True,
                    )
                with dcol2:
                    if st.button("🗑️", key=f"del_{fname}", help=f"Delete {fname} and its chunks"):
                        del_res = delete_document(fname)
                        if del_res["ok"]:
                            st.toast(del_res["message"], icon="🗑️")
                            st.rerun()
                        else:
                            st.error(del_res["message"])

    with st.expander("Reset Knowledge Base", expanded=False):
        also_delete_pdfs = st.checkbox("Also delete PDF files from data/", value=False)
        if st.button("Clear Knowledge Base", use_container_width=True):
            clear_res = clear_vector_db(delete_files=also_delete_pdfs)
            if clear_res["ok"]:
                st.toast(clear_res["message"], icon="🧹")
                st.session_state.upload_feedback = []
                st.rerun()
            else:
                st.error(clear_res["message"])

    st.divider()
    st.markdown("### Conversation")
    msg_count = len(st.session_state.messages)
    st.caption(f"{msg_count} message(s) in current session")

    if msg_count > 0:
        st.download_button(
            label="Export Chat (.md)",
            data=_export_chat_markdown(st.session_state.messages),
            file_name=f"devmind_chat_{datetime.now().strftime('%Y%m%d_%H%M')}.md",
            mime="text/markdown",
            use_container_width=True,
        )
    if st.button("Reset Chat History", use_container_width=True):
        st.session_state.messages = []
        st.session_state.pending_prompt = None
        st.toast("Chat history cleared.", icon="💬")
        st.rerun()

# ---------------------------------------------------------------------------
# Main Workspace — Hero Header, Setup Guidance & Chat
# ---------------------------------------------------------------------------
st.markdown(
    f"""
    <div class="dm-hero">
        <h1>🧠 DevMind AI</h1>
        <p>Agentic Engineering Assistant with Intelligent Routing, Deduplicated RAG, Conversational Memory &amp; Verified Page Citations.</p>
        <div class="dm-pill-row">
            <span class="dm-pill">LangGraph Router</span>
            <span class="dm-pill">ChromaDB ({stats["chunks"]} chunks)</span>
            <span class="dm-pill">{GEMINI_CHAT_MODEL}</span>
            <span class="dm-pill">{GEMINI_EMBEDDING_MODEL}</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if not key_configured:
    st.warning(
        "**Setup required:** `GOOGLE_API_KEY` is not configured. "
        "Open `.env` in the project root, add your Gemini API key, save the file, and refresh."
    )

# Render chat history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "assistant" and msg.get("mode"):
            st.markdown(_mode_badge_html(msg["mode"]), unsafe_allow_html=True)
        if msg.get("retrieval_error"):
            st.warning(f"Document retrieval failed: {msg['retrieval_error']}")
        if msg.get("error"):
            st.error(msg["content"])
        else:
            st.markdown(msg["content"])
        if msg["role"] == "assistant":
            _render_citations(msg.get("citations", []))
            _render_sources(
                msg.get("sources", []),
                standalone_query=msg.get("standalone_query", ""),
                original_query=msg.get("original_query", ""),
            )

# Empty state with starter prompt suggestions
if not st.session_state.messages:
    st.markdown(
        '<div class="dm-empty-card">'
        "<strong>Ready when you are.</strong> Ask a general software engineering question "
        "(routed to <em>Direct GenAI</em>) or ask about your uploaded PDFs "
        "(routed to <em>RAG + Agent</em> with exact page citations)."
        "</div>",
        unsafe_allow_html=True,
    )
    suggestions = [
        "Summarize the uploaded documents with citations",
        "How does LangGraph route between RAG and Direct GenAI?",
        "Compare RAG vs fine-tuning for enterprise docs",
        "List the main best practices mentioned in my PDF",
    ]
    cols = st.columns(2)
    for idx, text in enumerate(suggestions):
        if cols[idx % 2].button(text, key=f"starter_{idx}", use_container_width=True):
            st.session_state.pending_prompt = text
            st.rerun()

# Execute clicked starter prompt or chat input
pending = st.session_state.pending_prompt
if pending:
    st.session_state.pending_prompt = None
    _run_chat_turn(pending)
elif prompt := st.chat_input("Ask DevMind AI anything (supports follow-up questions)..."):
    _run_chat_turn(prompt)
