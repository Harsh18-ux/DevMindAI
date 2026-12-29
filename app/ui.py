"""Streamlit chat interface and document manager for DevMind AI."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any
from uuid import uuid4

import streamlit as st

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import ask_devmind, transcribe_audio_bytes
from src.bookmarks import add_bookmark, export_bookmarks_markdown, remove_bookmark
from src.export import export_chat_html, export_chat_json, export_chat_markdown
from src.prompts import list_prompt_templates
from src.telemetry import record_feedback
from src.config import (
    GEMINI_CHAT_MODEL,
    GEMINI_EMBEDDING_MODEL,
    UI_SESSION_REQUEST_LIMIT,
    api_key_override,
    get_google_api_key,
    is_api_key_configured,
    validate_api_key_format,
    validate_api_key_live,
)
from src.rag import (
    build_vector_db,
    clear_vector_db,
    delete_document,
    get_kb_stats,
    save_uploaded_pdf,
    session_scope,
)

st.set_page_config(
    page_title="DevMind AI · Engineering workspace",
    page_icon=":material/code_blocks:",
    layout="wide",
    initial_sidebar_state="auto",
)

SAMPLE_PDF_NAME = "orion_release_notes.pdf"
SAMPLE_PDF_PATH = Path(__file__).resolve().parent / "assets" / SAMPLE_PDF_NAME

st.markdown(
    """
<style>
    .block-container {max-width: 970px; padding-top: 4.4rem; padding-bottom: 2rem;}
    [data-testid="stSidebar"] {border-right: 1px solid #273342;}
    [data-testid="stSidebarUserContent"] {padding-top: 1.75rem;}
    .dm-brand {display: flex; align-items: center; gap: .7rem; margin-bottom: .5rem;
               font-size: 1.18rem; font-weight: 700; letter-spacing: -.035em;}
    .dm-mark {background: #45dac0; color: #09262a; display:inline-grid; place-items:center;
              border-radius: 10px; height: 36px; width: 36px; font: 800 16px monospace;}
    .dm-kicker {color:#63e4cd; font-size:.73rem; letter-spacing:.14em; font-weight:700;}
    .dm-welcome {margin: 6vh 0 1.5rem;}
    .dm-welcome h1 {font-size:clamp(2rem,4.3vw,3.45rem); line-height:1.1;
                    letter-spacing:-.055em; font-weight:720; padding: .8rem 0;}
    .dm-welcome p {max-width: 590px; color:#afbed0; font-size:1.04rem; line-height:1.6;}
    .dm-mode-badge, .dm-citation-chip {display: inline-block; font-weight: 600; font-size: .8rem;
                    border-radius: 6px; padding: .2rem .55rem; margin-bottom: .4rem;}
    .dm-mode-rag {background:#113d37; color:#78efd6;}
    .dm-mode-direct, .dm-citation-chip {background:#1a304e; color:#b4d4ff;}
    .dm-mode-warn {background:#402d1d; color:#ffd79c;}
    .dm-mode-err {background:#41232d; color:#ffbcc2;}
    .dm-citation-bar {display:flex; flex-wrap:wrap; gap:.45rem; margin-top:.7rem;}
    .dm-source-card {color:#ccdbea; font-size:.87rem; overflow-wrap:anywhere;}
    .st-key-starters button {min-height:4.1rem; justify-content:flex-start; text-align:left;
                             background:#141f2e; padding:.85rem 1rem; border:1px solid #304055;}
    .st-key-starters button:hover {background:#192b3a; border-color:#45dac0;}
    .st-key-starters button [data-testid="stIconMaterial"] {color:#58e1cb;}
    [data-testid="stChatMessage"] {border-radius:14px; padding:1.05rem;}
    @media(max-width:650px){.dm-welcome{margin-top:1rem;} .block-container{padding-top:3.8rem;}}
</style>
""",
    unsafe_allow_html=True,
)

state = st.session_state
state.setdefault("messages", [])
state.setdefault("bookmarks", [])
state.setdefault("feedback", {})
state.setdefault("upload_version", 0)
state.setdefault("voice_error", None)
state.setdefault("notices", [])
state.setdefault("pending_prompt", None)
state.setdefault("live_key_check", None)
state.setdefault("byo_api_key", "")
state.setdefault("byo_api_key_error", None)
state.setdefault("session_requests_used", 0)
state.setdefault("ui_session_id", uuid4().hex[:16])


def _sync_byo_key() -> None:
    raw = (state.get("byo_api_key_input") or "").strip()
    if not raw:
        state.byo_api_key = ""
        state.byo_api_key_error = None
        return
    ok, msg = validate_api_key_format(raw)
    if ok:
        state.byo_api_key = raw
        state.byo_api_key_error = None
    else:
        state.byo_api_key = ""
        state.byo_api_key_error = msg.replace("GOOGLE_API_KEY", "Your API key").replace(
            " Open .env in the project root and paste your real Gemini API key.", ""
        )


def _using_byo_key() -> bool:
    return bool((state.get("byo_api_key") or "").strip())


def _quota_remaining() -> int:
    return max(0, UI_SESSION_REQUEST_LIMIT - int(state.get("session_requests_used", 0)))


def _can_spend_quota() -> bool:
    return _using_byo_key() or _quota_remaining() > 0


def _consume_hosted_quota() -> None:
    if not _using_byo_key():
        state.session_requests_used = int(state.get("session_requests_used", 0)) + 1


_sync_byo_key()
with api_key_override(state.byo_api_key):
    key_id = hashlib.sha256(get_google_api_key().encode()).hexdigest()
if state.get("key_id") != key_id:
    state.key_id = key_id
    state.live_key_check = None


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
    return f'<span class="dm-mode-badge {cls}">{escape(mode)}</span>'


def _render_citations(citations: list[dict[str, Any]]) -> None:
    if not citations:
        return
    chips = "".join(f'<span class="dm-citation-chip">{escape(c["label"])}</span>' for c in citations)
    st.markdown(f'<div class="dm-citation-bar">{chips}</div>', unsafe_allow_html=True)


def _render_sources(
    sources: list[dict[str, Any]],
    standalone_query: str = "",
    original_query: str = "",
) -> None:
    if not sources:
        return
    with st.expander(f"Inspect excerpts ({len(sources)})", expanded=False):
        if (
            standalone_query
            and original_query
            and standalone_query.strip().lower() != original_query.strip().lower()
        ):
            st.caption(f"Contextualized search query: `{standalone_query}`")
        for idx, src in enumerate(sources, start=1):
            relevance = src.get("relevance")
            rel_text = f" · Similarity {relevance:.2f}" if isinstance(relevance, (int, float)) else ""
            content_preview = src.get("content", "")
            if len(content_preview) > 550:
                content_preview = content_preview[:550] + "..."
            st.markdown(
                f'<div class="dm-source-card"><strong>{idx}. {escape(src.get("source", "unknown.pdf"))}</strong> '
                f"— Page {escape(str(src.get('page', '?')))}{rel_text}</div>",
                unsafe_allow_html=True,
            )
            st.text(content_preview)


def _strip_markdown_for_speech(text: str, max_chars: int = 2000) -> str:
    """Clean Markdown formatting so browser text-to-speech reads answers naturally."""
    cleaned = re.sub(r"```[\s\S]*?```", " Code block omitted. ", text or "")
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"[#*_>~]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_chars]


def _render_read_aloud(text: str) -> None:
    """Render a zero-dependency browser Web Speech API Listen/Stop button."""
    spoken = _strip_markdown_for_speech(text)
    if not spoken:
        return
    payload = json.dumps(spoken)
    html = f"""
    <div style="display:flex;gap:8px;align-items:center;font-family:system-ui,sans-serif;margin:2px 0;">
      <button id="playBtn" style="background:#141f2e;color:#78efd6;border:1px solid #304055;border-radius:7px;padding:4px 10px;font-size:12px;font-weight:600;cursor:pointer;">
        &#128266; Listen
      </button>
      <button id="stopBtn" style="background:#141f2e;color:#b4c2d4;border:1px solid #304055;border-radius:7px;padding:4px 10px;font-size:12px;cursor:pointer;">
        &#9209; Stop
      </button>
      <span id="status" style="color:#8ea0b5;font-size:11px;"></span>
    </div>
    <script>
      const text = {payload};
      const statusEl = document.getElementById("status");
      document.getElementById("playBtn").onclick = () => {{
        if (!("speechSynthesis" in window)) {{
          statusEl.textContent = "Speech not supported in this browser.";
          return;
        }}
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(text);
        u.rate = 1.0;
        u.onstart = () => statusEl.textContent = "Speaking...";
        u.onend = () => statusEl.textContent = "";
        u.onerror = () => statusEl.textContent = "Could not play audio.";
        window.speechSynthesis.speak(u);
      }};
      document.getElementById("stopBtn").onclick = () => {{
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
        statusEl.textContent = "";
      }};
    </script>
    """
    st.iframe(html, height=40)


def _export_chat_markdown(messages: list[dict[str, Any]]) -> str:
    return export_chat_markdown(messages)


def _run_chat_turn(prompt: str) -> None:
    if not _can_spend_quota():
        state.notices.append(
            (
                "warning",
                f"Session demo limit reached ({UI_SESSION_REQUEST_LIMIT} requests). "
                "Add your own Gemini API key in Gemini connection to keep chatting.",
            )
        )
        st.rerun()
    history = [{k: m.get(k, "") for k in ("role", "content", "mode")} for m in state.messages]
    _consume_hosted_quota()
    with (
        st.spinner("Checking context and drafting a response…"),
        api_key_override(state.byo_api_key),
        session_scope(state.ui_session_id),
    ):
        result = ask_devmind(prompt, chat_history=history)
    state.messages.extend(
        [
            {"role": "user", "content": prompt},
            {
                "role": "assistant",
                "content": result["answer"],
                "original_query": prompt,
                **{
                    k: result.get(k)
                    for k in (
                        "mode",
                        "sources",
                        "citations",
                        "standalone_query",
                        "retrieval_error",
                        "error",
                    )
                },
            },
        ]
    )
    st.rerun()


def _notice(result: dict) -> None:
    level = "success" if result["ok"] else "error"
    if result.get("status") == "duplicate" or result.get("already_indexed"):
        level = "info"
    state.notices.append((level, result["message"]))
    if result.get("warning"):
        state.notices.append(("warning", result["warning"]))


def _manage_document(doc: dict) -> None:
    name = doc["filename"]
    with st.container(border=True):
        st.text(name)
        status = {
            "indexed": f"Indexed · {doc['chunks']} chunks",
            "outdated": "Reindex needed",
            "unindexed": "Pending",
            "duplicate": f"Copy of {doc['duplicate_of']}",
        }[doc["status"]]
        st.caption(f"{status} · {doc['pages']} pages · {_format_size(doc['size_bytes'])}")
        with st.popover("Delete", icon=":material/delete_outline:"):
            st.write("Permanently delete this PDF and its indexed excerpts?")
            st.text(name)
            if st.button("Confirm deletion", key=f"delete_{name}", type="primary"):
                with session_scope(state.ui_session_id):
                    _notice(delete_document(name))
                st.rerun()


with session_scope(state.ui_session_id):
    stats = get_kb_stats()
with api_key_override(state.byo_api_key):
    key_configured = is_api_key_configured()
quota_blocked = key_configured and not _can_spend_quota()
chat_disabled = (not key_configured) or quota_blocked
pending = len(stats["unindexed_files"])
ready = len(stats["indexed_files"])
with st.sidebar:
    st.markdown(
        '<div class="dm-brand"><span class="dm-mark">&lt;/&gt;</span>DevMind AI</div>',
        unsafe_allow_html=True,
    )
    if st.button(
        "New chat",
        icon=":material/add:",
        width="stretch",
        key="reset_chat",
        help="Clear this conversation and keep your library",
    ):
        state.messages = []
        state.feedback = {}
        state.pending_prompt = None
        st.rerun()
    if state.messages:
        export_fmt = st.selectbox(
            "Export format",
            ["Markdown", "JSON", "HTML (PDF-ready)"],
            key="export_fmt",
            label_visibility="collapsed",
        )
        stamp = f"{datetime.now():%Y%m%d_%H%M}"
        if export_fmt == "JSON":
            data, mime, fname = export_chat_json(state.messages), "application/json", f"devmind_{stamp}.json"
        elif export_fmt == "HTML (PDF-ready)":
            data, mime, fname = export_chat_html(state.messages), "text/html", f"devmind_{stamp}.html"
        else:
            data, mime, fname = export_chat_markdown(state.messages), "text/markdown", f"devmind_{stamp}.md"
        st.download_button(
            "Export chat",
            data=data,
            mime=mime,
            file_name=fname,
            icon=":material/download:",
            width="stretch",
        )
    with st.expander("Prompt templates", icon=":material/auto_awesome:", expanded=False):
        for tpl in list_prompt_templates():
            if st.button(
                tpl["title"],
                key=f"tpl_{tpl['id']}",
                width="stretch",
                disabled=chat_disabled,
                help=tpl["category"],
            ):
                state.pending_prompt = tpl["prompt"].strip()
                st.rerun()
    if state.bookmarks:
        with st.expander(f"Saved answers ({len(state.bookmarks)})", icon=":material/bookmark:", expanded=False):
            for bm in state.bookmarks:
                st.caption(f"**{bm['mode']}** · {bm['saved_at']}")
                st.text(bm["content"][:180] + ("…" if len(bm["content"]) > 180 else ""))
                if st.button("Remove", key=f"rm_bm_{bm['id']}", icon=":material/close:"):
                    state.bookmarks = remove_bookmark(state.bookmarks, bm["id"])
                    st.rerun()
            st.download_button(
                "Export saved (.md)",
                data=export_bookmarks_markdown(state.bookmarks),
                file_name=f"devmind_saved_{datetime.now():%Y%m%d_%H%M}.md",
                mime="text/markdown",
                width="stretch",
            )
    st.divider()
    st.markdown("#### Document library")
    st.caption(f"{ready} indexed  ·  {pending} pending  ·  {stats['chunks']} stored chunks")
    for level, message in state.notices:
        getattr(st, level)(message)
    state.notices = []
    if stats["error"]:
        st.error(stats["error"])
    if stats["orphaned_sources"]:
        st.warning("Some source PDFs are missing. Their excerpts are excluded from searches.")
    if pending:
        st.caption("Index pending PDFs to include them in answers.")
    replace = st.checkbox(
        "Replace existing filenames", key="overwrite", help="Only enable when uploading a revision."
    )
    uploaded = st.file_uploader(
        "Add PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key=f"upload_{state.upload_version}",
        label_visibility="collapsed",
    )
    if uploaded:
        with session_scope(state.ui_session_id):
            for file in uploaded:
                _notice(save_uploaded_pdf(file.name, file.getvalue(), allow_overwrite=replace))
        # Reset the widget so a rerun cannot restore a document the user deleted.
        state.upload_version += 1
        st.rerun()

    if st.button(
        "Index documents",
        key="index",
        type="primary",
        width="stretch",
        icon=":material/library_add:",
        disabled=not stats["pdf_count"] or chat_disabled,
    ):
        _consume_hosted_quota()
        with (
            st.spinner("Indexing changed PDFs…"),
            api_key_override(state.byo_api_key),
            session_scope(state.ui_session_id),
        ):
            _notice(build_vector_db(reset=False))
        st.rerun()

    if SAMPLE_PDF_PATH.exists():
        sample_loaded = SAMPLE_PDF_NAME in stats["indexed_files"]
        if st.button(
            "Sample PDF loaded" if sample_loaded else "Load sample PDF",
            key="load_sample_pdf",
            width="stretch",
            icon=":material/description:",
            disabled=sample_loaded,
            help="Loads the bundled 2-page Project Orion Release Notes PDF so you can test RAG citations right away.",
        ):
            with session_scope(state.ui_session_id):
                saved = save_uploaded_pdf(
                    SAMPLE_PDF_NAME,
                    SAMPLE_PDF_PATH.read_bytes(),
                    allow_overwrite=False,
                )
            if saved["ok"] and key_configured and _can_spend_quota():
                _consume_hosted_quota()
                with (
                    st.spinner("Indexing Project Orion sample PDF…"),
                    api_key_override(state.byo_api_key),
                    session_scope(state.ui_session_id),
                ):
                    idx_res = build_vector_db(reset=False)
                _notice(idx_res)
            else:
                _notice(saved)
                if saved["ok"] and quota_blocked:
                    state.notices.append(
                        (
                            "warning",
                            "Sample PDF saved, but the session demo quota is reached. Add your own key to index it.",
                        )
                    )
                elif saved["ok"]:
                    state.notices.append(
                        (
                            "info",
                            "Sample PDF saved. Set GOOGLE_API_KEY and click Index documents to search it.",
                        )
                    )
            st.rerun()

    if stats["documents"]:
        with st.expander(f"Manage PDFs ({stats['pdf_count']})", expanded=True):
            for document in stats["documents"]:
                _manage_document(document)

    with st.expander("Index settings", icon=":material/tune:"):
        st.caption("A full rebuild embeds every PDF again and can use additional Gemini quota.")
        if st.button(
            "Full rebuild",
            key="rebuild",
            width="stretch",
            disabled=not stats["pdf_count"] or chat_disabled,
        ):
            _consume_hosted_quota()
            with (
                st.spinner("Rebuilding the library…"),
                api_key_override(state.byo_api_key),
                session_scope(state.ui_session_id),
            ):
                _notice(build_vector_db(reset=True))
            st.rerun()
        delete_files = st.checkbox("Also delete all PDFs", key="delete_pdfs")
        with st.popover("Clear index", width="stretch"):
            st.warning(
                "Delete the index and every uploaded PDF?"
                if delete_files
                else "Clear the index and keep the PDFs?"
            )
            if st.button("Confirm clear", key="clear", type="primary"):
                with session_scope(state.ui_session_id):
                    _notice(clear_vector_db(delete_files=delete_files))
                st.rerun()

    with st.expander(
        "Gemini connection", icon=":material/cloud:", expanded=not key_configured or quota_blocked
    ):
        st.caption(f"Chat · {GEMINI_CHAT_MODEL}")
        st.caption(f"Search · {GEMINI_EMBEDDING_MODEL}")
        st.text_input(
            "Use my own Gemini API key (optional)",
            type="password",
            key="byo_api_key_input",
            on_change=_sync_byo_key,
            placeholder="Paste key (kept in this session only)",
            help="Overrides the hosted key for your browser session only. Never written to disk or shared.",
        )
        if state.byo_api_key_error:
            st.warning(state.byo_api_key_error)
        elif _using_byo_key():
            st.caption("Using your session API key (hosted quota bypassed).")
        else:
            st.caption(
                f"Hosted quota: {int(state.session_requests_used)} / {UI_SESSION_REQUEST_LIMIT} requests used this session."
            )
        if st.button("Verify key and models", width="stretch", key="verify"):
            with st.spinner("Checking the model catalog…"), api_key_override(state.byo_api_key):
                state.live_key_check = validate_api_key_live()
        if state.live_key_check:
            check = state.live_key_check
            (st.success if check["ok"] else st.error)(check["message"])
        elif key_configured:
            st.caption("Key configured. Live access unchecked.")
        else:
            st.warning("Add GOOGLE_API_KEY to your environment or Streamlit secrets.")
    st.markdown(
        '<div class="dm-citation-bar"><span class="dm-mode-badge dm-mode-rag">Private Session</span></div>',
        unsafe_allow_html=True,
    )
    st.caption("Uploads, index, and chat history are isolated to this browser session.")


if not key_configured:
    st.warning("Set GOOGLE_API_KEY in .env or Streamlit secrets to enable chat and indexing.")
elif quota_blocked:
    st.warning(
        f"Session demo limit reached ({UI_SESSION_REQUEST_LIMIT} requests). "
        "Enter your own Gemini API key in Gemini connection to continue."
    )
if not state.messages:
    intro = (
        "Ask about your indexed PDFs and inspect the cited pages, or start with a software engineering question."
        if ready
        else "Ask a software engineering question, or add a PDF to your library and index it for answers with page citations."
    )
    st.markdown(
        '<div class="dm-welcome"><div class="dm-kicker">ENGINEERING ASSISTANT</div>'
        f"<h1>What are you working on?</h1><p>{intro}</p></div>",
        unsafe_allow_html=True,
    )
    sample_ready = SAMPLE_PDF_NAME in stats["indexed_files"]
    if sample_ready:
        suggestions = [
            ("Which port does Project Orion use in production?", "dns"),
            ("Who owns Orion's release and rollback?", "verified_user"),
            ("Summarize my PDFs with page citations", "description"),
            ("Compare RAG and fine-tuning", "compare_arrows"),
        ]
    else:
        suggestions = [
            ("Summarize my PDFs with page citations", "description")
            if ready
            else ("Explain how vector search works", "search"),
            ("Compare RAG and fine-tuning", "compare_arrows"),
            ("List the key steps in my documents", "checklist")
            if ready
            else ("Design a scalable REST API", "account_tree"),
            ("Show a Python debugging example", "bug_report"),
        ]
    with st.container(key="starters"):
        columns = st.columns(2)
        for i, (question, icon) in enumerate(suggestions):
            if columns[i % 2].button(
                question,
                icon=f":material/{icon}:",
                width="stretch",
                key=f"starter_{i}",
                disabled=chat_disabled,
            ):
                state.pending_prompt = question

chat_search = ""
if len(state.messages) >= 2:
    chat_search = st.text_input(
        "Filter conversation",
        placeholder="Search this conversation…",
        key="chat_search",
        label_visibility="collapsed",
    ).strip().lower()

for msg_idx, msg in enumerate(state.messages):
    if chat_search and chat_search not in str(msg.get("content", "")).lower():
        continue
    with st.chat_message(
        msg["role"], avatar=":material/person:" if msg["role"] == "user" else ":material/code:"
    ):
        if msg.get("mode"):
            st.markdown(_mode_badge_html(msg["mode"]), unsafe_allow_html=True)
        if msg.get("retrieval_error"):
            st.warning(f"Document search unavailable. {msg['retrieval_error']}")
        if msg.get("error"):
            st.error(msg["content"])
        else:
            st.markdown(msg["content"])
        if msg["role"] == "assistant":
            _render_citations(msg["citations"])
            _render_sources(msg["sources"], msg["standalone_query"], msg["original_query"])
            if not msg.get("error"):
                _render_read_aloud(msg["content"])
                ac1, ac2, ac3, _ = st.columns([2, 1, 1, 5])
                if ac1.button("Save", key=f"bm_{msg_idx}", icon=":material/bookmark_add:", help="Save answer"):
                    updated, added = add_bookmark(
                        state.bookmarks,
                        msg["content"],
                        mode=msg.get("mode") or "Assistant",
                        citations=msg.get("citations"),
                    )
                    state.bookmarks = updated
                    st.toast("Answer saved." if added else "Already saved.")
                    st.rerun()
                if ac2.button("👍", key=f"up_{msg_idx}", help="Helpful response"):
                    state.feedback[msg_idx] = "up"
                    if record_feedback("up", mode=msg.get("mode") or "Assistant"):
                        st.toast("Thanks for the feedback!")
                    else:
                        st.warning("Feedback could not be saved.")
                if ac3.button("👎", key=f"dn_{msg_idx}", help="Needs improvement"):
                    state.feedback[msg_idx] = "down"
                    if record_feedback("down", mode=msg.get("mode") or "Assistant"):
                        st.toast("Feedback logged.")
                    else:
                        st.warning("Feedback could not be saved.")

if state.voice_error:
    st.warning(state.voice_error)
    state.voice_error = None

typed = st.chat_input(
    "Ask about your code or documents…",
    max_chars=8000,
    accept_audio=True,
    audio_sample_rate=16000,
    disabled=chat_disabled,
)
prompt = state.pending_prompt
if typed is not None:
    if isinstance(typed, str):
        typed_text = typed.strip()
        audio_file = None
    else:
        typed_text = (getattr(typed, "text", "") or "").strip()
        audio_file = getattr(typed, "audio", None)

    if audio_file is not None:
        if not _can_spend_quota():
            state.voice_error = (
                f"Session demo limit reached ({UI_SESSION_REQUEST_LIMIT} requests). "
                "Add your own Gemini API key to use voice input."
            )
            st.rerun()
        audio_bytes = audio_file.getvalue()
        mime_type = getattr(audio_file, "type", None) or "audio/wav"
        _consume_hosted_quota()
        with st.spinner("Transcribing your voice…"), api_key_override(state.byo_api_key):
            tx = transcribe_audio_bytes(audio_bytes, mime_type=mime_type)
        if tx["ok"]:
            prompt = f"{typed_text}\n\n{tx['text']}".strip() if typed_text else tx["text"]
        else:
            state.voice_error = tx["error"]
            prompt = typed_text or None
            if not prompt:
                st.rerun()
    elif typed_text:
        prompt = typed_text

if prompt and prompt.strip():
    state.pending_prompt = None
    _run_chat_turn(prompt.strip())
