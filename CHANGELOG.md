# Changelog

All notable changes to **DevMind AI** are documented in this file.

## v6.1.0 (Draft) — 2027-01-01 (P0 Cloud Demo Hardening & Documentation Alignment)
- Added bundled 2-page sample PDF (`app/assets/orion_release_notes.pdf`), 1-click **Load sample PDF** auto-indexer, and sample-specific starter questions on `app/ui.py` (`tests/test_sample_pdf.py`).
- Added context-local `api_key_override()` and `UI_SESSION_REQUEST_LIMIT` (`src/config.py`), sidebar BYO Gemini API key input, hosted quota meter, and quota gating across chat, voice transcription, and indexing (`tests/test_session_quota.py`).
- Added validated `session_scope(session_id)` (`src/rag.py`) isolating each Streamlit browser session to `data/s_<hex>` and `<collection>_s_<hex>`, filtered `s_*` dirs from root `list_pdf_files()`, added the **Private Session** badge, shortened the second Orion starter label, and removed the duplicate auto-index notice (`tests/test_session_isolation.py`).
- Closed SQLite connections cleanly via `contextlib.closing`, prevented root library scans from reading `ws_*` folders, fixed streamed block word spacing, and added workspace deletion cleanup (19-file audit included with Milestone 1).
- Updated `README.md` with a **Live on Cloud vs. Local Only** matrix, Streamlit free-tier wake-up note, `UI_SESSION_REQUEST_LIMIT` config row, and accurate session-isolation docs; drafted `docs/RELEASE_NOTES_v6.1.0.md`.

## v6.0.0 — 2026-12-26 (Workspace RAG Isolation, Hybrid RRF, SSE Streaming & Portfolio Showcase)
- Added thread-safe `workspace_scope(workspace_id)` in `src/rag.py` and isolated per-workspace endpoints (`/workspaces/{id}/documents`, `/upload`, `/index`) in `app/api.py`.
- Added pure-Python **hybrid dense + lexical Reciprocal Rank Fusion (RRF)** reranking (`hybrid_rerank()`) inside `retrieve_documents()`.
- Added **SSE token streaming** (`stream_devmind()` + `POST /ask/stream`).
- Added Workspace PDFs upload & index controls to `frontend/` SPA.
- Added verified live UI screenshot (`docs/assets/devmind_live_ui.png`), badges in `README.md`, and `docs/DEPLOYMENT_PROD.md`.
- Expanded tests (`tests/test_v6_platform.py`, **94/94**) and offline benchmark (**62/62** cases); tagged **`v6.0.0`**.

## v5.0.0 — 2026-12-26 (Accounts, Multi-User Workspaces & Web SPA)
- Added SQLite-backed user accounts & opaque bearer sessions (`src/auth.py` — salted PBKDF2-HMAC-SHA256 password hashing, SHA-256 token storage, stdlib only).
- Added owner-scoped multi-user isolated workspaces, persisted chat history, and bookmarks (`src/workspaces.py`).
- Added FastAPI endpoints: `/auth/register`, `/auth/login`, `/auth/me`, `/auth/logout`, `/workspaces` CRUD, `/workspaces/{id}/messages`, `/workspaces/{id}/ask`, and `/workspaces/{id}/bookmarks` (`app/api.py`, `version="5.0.0"`).
- Added modern zero-Node web SPA frontend (`frontend/index.html`, `frontend/styles.css`, `frontend/app.js`) served directly at `/web` with `run_web_app.ps1`.
- Added `data_store/` to `.gitignore`, expanded `.dockerignore`, added `tests/test_v5_accounts_workspaces.py` (**89/89** tests) and **56/56** benchmark cases.
- Tagged official GitHub release **`v5.0.0`**.

## v4.0.0 — 2026-12-26 (Final Portfolio Release — Phases 11 & 12)
- Added session answer **bookmarking / pinning** (`src/bookmarks.py`) with sidebar **Saved answers** viewer & Markdown export.
- Added anonymized `👍 / 👎` **response feedback** logging (`src/telemetry.py` `record_feedback()`).
- Added `SECURITY.md` and `docs/RELEASE_NOTES_v4.0.0.md`.
- Bumped API (`app/api.py`) and JSON export (`src/export.py`) to `4.0.0`.
- Expanded regression benchmark to **50/50** cases and automated tests to **86/86** (`tests/test_v4_release.py`).
- Tagged official GitHub release **`v4.0.0`**.

## v3.5.0 — 2026-12-26 (Phase 10)
- Added FastAPI middleware for `X-Request-ID`, `X-Process-Time-Ms`, and sliding-window per-client rate limiting (`API_RATE_LIMIT_PER_MIN`, HTTP `429` + `Retry-After`, `/health` exempt).
- Added curated **Prompt Templates Library** (`src/prompts.py`, `GET /prompts`, and sidebar picker in `app/ui.py`) plus in-session **conversation search** filter.
- Added `DevMindAI.code-workspace`, repaired VS Code user `settings.json` (`window.restoreWindows: "all"`), updated `.vscode/launch.json`, and created Desktop shortcut **`DevMind AI (VS Code).lnk`**.
- Verified public GitHub repository visibility (`private=False`).
- Expanded tests (`tests/test_phase10.py`, **83/83**) and offline benchmark (**44/44** cases); tagged **`v3.5.0`**.

## v3.4.0 — 2026-12-26 (Phase 9)
- Added secret-redacting multi-format chat exporter (`src/export.py`): **Markdown**, structured **JSON**, and XSS-escaped printable **HTML (PDF-ready)**.
- Added export format selector beside **Export chat** in `app/ui.py`.
- Expanded tests (`tests/test_phase9.py`, **79/79** total) and offline benchmark (**40/40** cases).
- Tagged official GitHub release **`v3.4.0`**.

## v3.3.0 — 2026-12-26 (Phases 7 & 8)
- Added secret-redacting request telemetry (`src/telemetry.py`) wired into `ask_devmind()` and the local Eval & Telemetry Dashboard.
- Added `docs/ARCHITECTURE.md`, `LICENSE` (MIT), `CONTRIBUTING.md`, and `CHANGELOG.md`.
- Expanded security hardening tests (prompt-injection citation spoofing, secret-extension sweep, playbook invalid steps) and regression benchmark to 36 cases.

## v3.2.0 — 2026-12-26 (Phase 6)
- Added zero-dependency **Listen / Stop** Read Aloud button via `st.iframe` + Web Speech API in `app/ui.py`.
- Added deterministic RAG quality harness (`evals/rag_eval.py`: `Hit@2`, `CitationPrecision`, `ZeroHallucination`).
- Added optional PyInstaller packaging script (`scripts/build_desktop_exe.ps1`).

## v3.1.0 — 2026-12-26 (Phase 5)
- Added `run_playbook()` and `/run-playbook <name>` desktop CLI command.
- Expanded FastAPI backend (`app/api.py`) with `POST /transcribe`, `GET/POST/DELETE /playbooks`, and read-only `POST /plan`.
- Added `docker-compose.yml` for one-command local UI/API launch.

## v3.0.0 — 2026-12-26 (Phases 1–4)
- Deployed live to Streamlit Community Cloud (`https://devmindai-harsh.streamlit.app/`) with native microphone voice input inside `st.chat_input`.
- Added local desktop agent (`src/desktop_agent.py`), multi-step LangGraph planner (`src/planner.py`), reusable playbooks (`src/playbooks.py`), optional PyAutoGUI wrapper (`src/gui_actions.py`), regression benchmark (`evals/benchmark.py`), and local Eval Dashboard (`app/eval_dashboard.py`).

## v2.0.0 — 2026-12-23
- Complete audit & hardening: pinned dependencies, SHA-256 PDF deduplication, deterministic chunk IDs, preflight-safe rebuilds, conversational memory with query rewriting, grounded citations, redesigned Streamlit UI, and CI workflow.
