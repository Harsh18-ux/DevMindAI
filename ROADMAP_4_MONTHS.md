# DevMind AI — Roadmap & Evaluation Tracker

Engineering roadmap for **DevMind AI**: cloud RAG assistant, FastAPI platform with multi-user workspaces, and local Windows desktop tooling.

**Live App:** https://devmindai-harsh.streamlit.app/  
**Repository:** https://github.com/Harsh18-ux/DevMindAI  
**Model Stack:** `gemini-3.5-flash-lite` (chat, vision, audio) · `gemini-embedding-001` (embeddings)

---

## Core Design Principles

1. **Tool-Augmented Agents:** Combine Gemini with scoped local tools (screen capture, file inspection, diff edits, shell execution, optional GUI control).
2. **Safety First:** Human confirmation before edits/commands, secret-file guards, and citation grounding.
3. **Measurable Quality:** Track pass rates, security guardrails, retrieval precision, and latency via `evals/`.

---

## Completed Scope

- **Core RAG & Cloud UI:** LangGraph router, history-aware query rewriting, SHA-256 deduplicated ChromaDB, hybrid dense + lexical (RRF) reranking, page citations, Streamlit Cloud UI with voice input & Read Aloud, prompt templates, bookmarks, feedback, and Markdown/JSON/HTML exports.
- **Multi-User Backend & SPA:** SQLite accounts (salted PBKDF2), bearer sessions, isolated per-workspace PDFs/ChromaDB collections, FastAPI `v6.0.0` (with SSE `/ask/stream`, rate limiting, request IDs), and zero-Node `/web` SPA.
- **Local Desktop Agent:** Approved-root file list/read/search, Gemini Vision `/screen`, diff-preview `/write` with backup/undo, blocklist-protected `/run`, multi-step LangGraph `/plan`, reusable `/playbooks`, and optional PyAutoGUI `/gui`.
- **Quality & Ops:** 94 automated tests, 62-case offline benchmark, RAG quality eval (`Hit@2=100%`), local Eval & Telemetry Dashboard, Docker/Compose, GitHub Actions CI, `scripts/check_release.py`, MIT license, and `SECURITY.md`.

## Planned Improvements

- [ ] Swap SQLite/local Chroma/in-memory rate limit for Postgres + `pgvector` + Redis + S3/R2 (see `docs/DEPLOYMENT_PROD.md`)
- [ ] Add OCR fallback for scanned image-only PDFs
- [ ] Expand RAG evaluation against larger real-world PDFs (tables, multi-column layouts)
- [ ] Record a short product walkthrough video for the README

---

## Evaluation Routine

Run offline checks before pushing:
```powershell
.\venv\Scripts\python.exe -m evals.eval_suite
.\venv\Scripts\python.exe scripts\check_release.py
```

## Snapshot

| Date | Release | Automated Tests | Security Guardrails | Benchmark | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-26 | `v6.0.0` | `94/94` (`100%`) | `4/4` (`100%`) | `62/62` (`100%`) | Current release; live API & workspace isolation verified |
