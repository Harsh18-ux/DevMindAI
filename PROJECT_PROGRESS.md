# DevMind AI — Project Progress Log

> Live audit, hardening, and verification log for the existing **DevMind AI** repository.

## Current verification

The earlier log below describes previous runs. The following checks apply to this working tree.

### 12. Independent baseline

- Python 3.13.13 passed `pip check` and the original 32 tests. The Gemini catalog returned 34 models, including the exact configured chat and embedding IDs with the expected actions.
- Code review found early deletion during reindex, directory-wide clear, stale search results, loose model matching, and incomplete isolation of API and UI tests. The Docker engine was initially unavailable.

### 13. Gemini and configuration

- Five configuration tests passed after changing key loading and exact model/action checks. Live LangChain calls to `gemini-3.5-flash-lite` returned the requested word and `gemini-embedding-001` produced 3,072 values for both document and query probes.
- Docker Desktop started and its server reported version 29.10.2. No private PDF content was used for these checks.

### 14. Document integrity

- Seven existing RAG tests and ten new regression tests passed with temporary real Chroma stores and deterministic embeddings. Checks included simultaneous duplicate uploads, replacement failures after preflight, incomplete staging, incremental reuse, missing chunk repair, model changes, stale results, scoped clear, encrypted and blank PDFs, and key handling.
- The new index format records model identity and expected chunk counts. Older stores need one explicit full rebuild from their original PDFs. This run did not migrate the working library.

### 15. HTTP and conversational verification

- Thirteen agent and API tests passed. The opt-in `python tests/live_smoke.py` run used a loopback Uvicorn server, Gemini and a temporary Chroma store. It uploaded a two-page PDF, skipped a differently named duplicate, and observed two chunks then zero additions on repeat.
- Both a port question and a follow-up about the release owner returned the expected facts and page 2 of `orion.pdf`. The rewrite resolved Orion. A separate binary search question used direct chat. HTTP deletion removed two chunks and clear reported zero.

### 16. Streamlit workflows and failure handling

- The render smoke test and eight new interaction and API tests passed. Streamlit AppTest exercised a two-turn chat, export control, reset, key-change invalidation, upload, indexing, confirmed delete, re-upload, full rebuild and clear. API tests covered size, conflict, missing chat text, quota, timeouts, fabricated citation labels and degraded health.
- Local Streamlit returned `ok` from its health endpoint. A read-only count of the existing Chroma store found zero embeddings. The bundled browser could not launch its Windows sandbox.

### 17. Browser and container checks

- A fresh headless Chrome profile showed a real Gemini response and a working chat reset. A 390 px viewport revealed an expanded sidebar covering the chat. Changed its initial state to automatic.
- Docker installed and validated the 17 pinned packages on Python 3.13 slim. Image inspection showed only runtime files, no credentials or PDFs, a non-root user and writable storage. Both disposable containers reached healthy status. Streamlit served its health endpoint and home page, and Uvicorn served health and docs. The API correctly reported degraded model access without a key.

### 18. Cross-platform regression run

- All 52 offline tests passed on Windows (14.462 s) and Linux (13.394 s). The Linux run used the final application image with networking disabled and read-only mounts for the tests, evaluator and desktop helper. The new tests include explicit filename scoping and inline credential redaction.
- Ruff checked Python syntax, imports, undefined names and modern type annotations. Both launch modes passed fresh Docker health checks after the final routing changes.

## Earlier project history

---

## Milestones

- [x] **Milestone 1: Codebase Audit & Live Gemini Model Verification**
  - Audited `src/`, `app/`, `tests/`, `data/`, `.vscode/`, `requirements.txt`, `.gitignore`, and git state.
  - Verified live via `google-genai` & `langchain-google-genai`:
    - `gemini-3.5-flash-lite`: Available & working (returns structured content blocks handled by `_extract_text()`).
    - `gemini-embedding-001`: Available & working (3072 dimensions, matches persisted ChromaDB).
    - Baseline `pip check`: `No broken requirements found.`
  - Identified 9 key defects: unpinned deps + unused `langchain-openai`, duplicate indexing risk, silent retrieval error swallowing, misleading clear/upload messages, limited memory without query rewriting, basic citations, missing per-document delete/status UI/API, 5 guarded no-op tests, and missing deployment/CI configs.

- [x] **Milestone 2: Config, Error Handling, API Key Validation & Secret Redaction** (`src/config.py`)
  - Added live `.env` mtime reload (`get_google_api_key()`).
  - Hardened `validate_api_key_format()` (rejects placeholders, angle brackets, whitespace, short keys).
  - Added `validate_api_key_live()` (verifies key + chat/embedding model availability via Gemini `models.list()`).
  - Added `redact_secrets()` and `classify_api_error()` (`invalid_key`, `permission_denied`, `quota`, `model_not_found`, `timeout`, `network`).

- [x] **Milestone 3: RAG Pipeline Hardening, Deduplication & Document Management** (`src/rag.py`)
  - Added `validate_pdf_bytes()` (`%PDF-` magic bytes, readability, size limit), `sanitize_pdf_filename()`, and `save_uploaded_pdf()` (SHA-256 content-hash duplicate protection).
  - Switched to deterministic chunk IDs (`{file_hash[:16]}_p{page}_c{chunk_idx}`) + `file_hash` and `chunk_index` metadata.
  - Added incremental duplicate-safe indexing (`build_vector_db(reset=False)`) with stale-chunk pruning.
  - Protected full rebuild (`reset=True`) with an embedding preflight check before deleting the existing collection.
  - Added `delete_document()` (removes PDF + ChromaDB chunks) and verified `clear_vector_db()` with Chroma handle release (`SharedSystemClient.clear_system_cache()`) and honest failure reporting.
  - Added relevance scores to `retrieve_documents()` with `raise_on_error` support and deduplicated numeric-sorted `extract_citations()`.

- [x] **Milestone 4: Agent Conversational Memory, Query Rewriting & Structured Citations** (`src/agent.py`)
  - Added `normalize_chat_history()` (filters error/config turns, keeps clean 12-message window starting on a user turn).
  - Upgraded `router_node()` to be history-aware.
  - Added `rewrite_query_for_retrieval()` inside `retrieve_node()` so follow-up queries are contextualized before vector search.
  - Eliminated silent retrieval error swallowing — captures and surfaces `retrieval_error` and sets `mode = "RAG Error (Fallback)"`.
  - Returned structured `citations` and `standalone_query` in `ask_devmind()`.

- [x] **Milestone 5: FastAPI Backend Enhancements** (`app/api.py`)
  - Upgraded `/health?live=false`, `/documents` (per-document status), `/upload?overwrite=false` (PDF validation + dedup + 409 conflict handling), `DELETE /documents/{filename}` (400/404 handling), `/index?reset=false`, `DELETE /index?delete_files=false` (500 on incomplete clear), and `/ask` (citations + `standalone_query` + `retrieval_error`).

- [x] **Milestone 6: Streamlit UI Redesign, Document Management & Chat Controls** (`app/ui.py`, `.streamlit/config.toml`)
  - Redesigned UI with dark slate theme, hero card, architecture pills, high-contrast mode badges, inline citation chips, and expandable retrieved chunk cards with relevance percentages.
  - Added sidebar live API key verification button, pending-index alerts, deduplicated session upload tracking (stops rerun spam), per-document status & delete buttons, incremental vs. full rebuild controls, verified KB clear with optional PDF deletion, starter prompt buttons, Markdown chat export, and chat reset.

- [x] **Milestone 7: Pinned Dependencies & Comprehensive Automated Test Suite** (`requirements.txt`, `tests/test_smoke.py`)
  - Removed unused `langchain-openai`, added explicit `google-genai` and `httpx`, pinned all 15 dependencies to exact verified versions.
  - Replaced guarded no-op tests with 22 deterministic offline tests covering config/error handling, secret redaction, PDF validation/dedup, incremental indexing, preflight protection, deletion, clearing, memory normalization, query rewriting, retrieval error surfacing, citations, all FastAPI endpoints, and Streamlit `AppTest` rendering.
  - **Verified:** `Ran 22 tests in 5.721s — OK` | `pip check` → `No broken requirements found.`

- [x] **Milestone 8: Live End-to-End Verification**
  - Live `validate_api_key_live()`: `ok: True`, both models available (`34 models visible`).
  - Real `chroma_db` upgraded cleanly: Run 1 pruned 2 legacy chunks and indexed 2 hashed chunks; Run 2 returned `Knowledge base is already up to date (2 chunks from 1 PDF(s)). No duplicates added.` (`added=0`).
  - Live RAG query returned `RAG + Agent` with 2 verified page citations (`devmind_sample_guide.pdf, p.1` relevance `0.6927`, `p.2` relevance `0.6083`).
  - Live follow-up query (`"Summarize that in two concise bullet points."`) rewrote to `"Summary of DevMind sample guide regarding RAG and LangGraph"` and stayed in `RAG + Agent` mode with citations.
  - Live general query (`"What is the time complexity of binary search?"`) routed to `Direct GenAI`.
  - Live FastAPI + Streamlit HTTP server probes verified:
    - `GET /health` → `status=ok`, `key=True`, `chunks=2`, `unindexed=0`
    - `GET /documents` → `pdf_count=1`, `status=indexed`
    - `GET /docs` → HTTP `200`
    - Streamlit `GET /_stcore/health` → HTTP `200` (`ok`)
    - Streamlit `GET /` → HTTP `200` (`2943` bytes)

- [x] **Milestone 9: `.gitignore`, README, Deployment Files & GitHub Readiness**
  - Hardened `.gitignore` (added `*.env`, `.streamlit/secrets.toml`, `secrets.toml`, `*.key`, `*.pem`, `*.sqlite3*`, `data/*.PDF`, coverage/build artifacts, logs).
  - Updated `.env.example`, `README.md` (architecture diagram, features, API table, testing, Docker/Streamlit Cloud deployment, GitHub checklist).
  - Added `Dockerfile`, `.dockerignore`, and `.github/workflows/ci.yml`.
  - **Docker Build & Runtime Verified (`devmind-ai:latest`, 1.47 GB):**
    - Build context: `149.43 KB` — confirmed no `.env`, `venv/`, `chroma_db/`, or PDFs inside image.
    - In-container `pip check`: `No broken requirements found.`
    - Streamlit container: `/_stcore/health` → HTTP `200` (`ok`), `/` → HTTP `200` (`2943` bytes), Docker `HEALTHCHECK` → `healthy`.
    - FastAPI container override: `/health` → `status=ok`, `key=False`, `chunks=0`, `/docs` → HTTP `200`.

- [x] **Milestone 10: Fresh Re-Audit Polish & Streamlit Cloud Readiness**
  - Added safe `st.secrets` fallback in `src/config.py` (used only when `GOOGLE_API_KEY` is absent from `os.environ` / `.env`, enabling seamless Streamlit Community Cloud deployment).
  - Fixed `.block-container` top padding (`1.4rem` → `3.2rem`) in `app/ui.py` so the hero banner border has clean clearance below Streamlit's top toolbar.
  - Expanded automated test suite from 22 → **26 tests** (added `st.secrets` fallback, numeric citation sorting, stale-chunk pruning on PDF update, and isolated FastAPI upload/duplicate/delete lifecycle).
  - **Fresh Verification Results:**
    - `pip check`: `No broken requirements found.`
    - Automated suite: `Ran 26 tests in 9.881s — OK`
    - Live Gemini API check: `True` (`gemini-3.5-flash-lite` + `gemini-embedding-001`, 34 models visible)
    - Live isolated ChromaDB dedup: Run 1 (`chunks=1, added=1`), Run 2 (`chunks=1, added=0`)
    - Live RAG: `RAG + Agent`, `audit_guide.pdf, p.1` (`relevance=0.6935`), `err=None`
    - Live Follow-up Memory: `RAG + Agent`, rewritten query `DevMind AI technologies audit_guide summary`, `err=None`
    - Live Direct GenAI: `Direct GenAI`, `err=None`
    - Live Streamlit server (`http://localhost:8501`): HTTP `200 (ok)`

- [x] **Milestone 11: 4-Month Roadmap, Eval Tracker & Phase 1 Local Desktop Agent**
  - Pushed clean commit `405987a` to `https://github.com/Harsh18-ux/DevMindAI` and deployed live on Streamlit Community Cloud: `https://devmindai-harsh.streamlit.app/` (`API Key verified live`).
  - Added `ROADMAP_4_MONTHS.md` (4-month phased roadmap, daily/weekly eval routine, Week 1 baseline metrics).
  - Added `evals/eval_suite.py` (automated offline + `--live` evaluator writing `evals/LATEST_REPORT.md` and `evals/eval_history.jsonl`).
  - Built **Phase 1 Local Desktop Agent** (`src/desktop_agent.py`, `run_desktop_agent.ps1`, `tests/test_desktop_agent.py`):
    - Approved-root sandboxed `list_workspace_files`, `read_workspace_file`, and `search_workspace_text`.
    - Hard secret-file & path-traversal blocking (`.env`, `secrets.toml`, `*.key`, `*.pem`, `../`).
    - Native Windows screenshot capture (`PIL.ImageGrab`) + Gemini Vision `analyze_screen()`.
    - Redacted JSONL audit logging (`logs/desktop_agent.jsonl`, git-ignored).
  - Updated `.gitignore` to exclude `logs/` and `evals/screenshots/`.
  - **Verified Eval Run (`eval_suite --live`):**
    - Automated Tests: **`32/32` passed (`100.0%`)** in `12.413s`
    - Security Guardrails: **`4/4` passed (`100.0%`)**
    - Live Gemini API: `True` | Live Screen Capture: `True (1280x720)`

- [x] **Milestone 12: Phase 2 Human-in-the-Loop Desktop Agent & App Voice Input**
  - Added Phase 2 tools in `src/desktop_agent.py`:
    - `preview_file_write()` (unified diff preview, root sandbox, secret/ignored-dir/symlink/binary guards)
    - `apply_file_write()` (requires `approved=True`, atomic write, creates backup snapshot in `logs/backups/`)
    - `list_backups()` & `undo_last_edit()` (requires `approved=True`, restores modified files or removes newly created ones)
    - `preview_command()` & `run_confirmed_command()` (destructive-command blocklist, timeout, `approved=True`, redacted output & audit logs)
    - Added `/write`, `/backups`, `/undo`, and `/run` commands to `run_cli()`.
  - Added native **Voice Input** with zero new dependencies:
    - `transcribe_audio_bytes()` in `src/agent.py` (uses `google-genai` inline `audio/wav` with `gemini-3.5-flash-lite`, 10 MB limit, silence handling, redacted errors).
    - Collapsible **Voice input** (`st.audio_input`) expander in `app/ui.py` above chat input — transcribes spoken questions and submits them directly to DevMind AI.
  - Added `tests/test_phase2_and_voice.py` (4 new tests).
  - **Verified:** `eval_suite --live` → **`56/56` tests passed (`100.0%`)** in `22.953s`, **`4/4` security guardrails**, Live API `True`, Screen `True (1280x720)`; `scripts/check_release.py` → `17 pins match`.

- [x] **Milestone 13: Inline Voice Input, Phase 2 GUI Wrapper, Phase 3 Planner/Playbooks & Phase 4 Benchmark/Dashboard (`v3.0`)**
  - Placed native microphone button directly inside `st.chat_input(..., accept_audio=True)` beside the send arrow in `app/ui.py` (commits `3f3defb`, `a952373`, `23e7502`, `44b99fa` — visually verified live on `https://devmindai-harsh.streamlit.app/`).
  - Added `src/gui_actions.py` (optional `pyautogui` wrapper with `FAILSAFE=True`, bounds check, dry-run preview, mandatory `approved=True`).
  - Added `src/playbooks.py` (seeded reusable playbooks, CRUD with secret redaction, Markdown export).
  - Added `src/planner.py` (bounded multi-step LangGraph `plan → execute_step → finalize`; read-only runs automatically, mutating steps queued in `pending_approvals`).
  - Wired `/plan`, `/playbooks`, and `/gui` into `src/desktop_agent.py` CLI.
  - Added `evals/benchmark.py` (22-case multi-category offline benchmark) and upgraded `evals/eval_suite.py` to track benchmark history.
  - Added local Eval & Telemetry Dashboard (`app/eval_dashboard.py` + `run_eval_dashboard.ps1`).
  - Added `tests/test_phase3_and_phase4.py` (8 new tests).
  - **Verified:** `eval_suite --live` → **`64/64` tests (`100.0%`)**, **`4/4` security (`100.0%`)**, **`22/22` benchmark (`100.0%`, `41.74ms`)**, Live API `True`, Screen `True (1280x720)`, live read-only planner `list_files → read_file` OK, `scripts/check_release.py` → `17 pins match`.

- [x] **Milestone 14: Phase 5 — API Expansion, Playbook Runner & Docker Compose (`v3.1`)**
  - Added `run_playbook()` in `src/planner.py` and `/run-playbook <name>` in `src/desktop_agent.py` CLI.
  - Expanded FastAPI backend (`app/api.py`, `version="3.1.0"`) with:
    - `POST /transcribe` (audio extension/size validation + Gemini transcription)
    - `GET /playbooks`, `POST /playbooks`, `DELETE /playbooks/{name}` (secret-redacted CRUD)
    - `POST /plan` (read-only LangGraph planner; mutating actions queued into `pending_approvals`)
  - Added `docker-compose.yml` for one-command local UI/API deployment (`docker compose config --quiet` exit `0`).
  - Expanded `evals/benchmark.py` with Phase 5 category (`22 → 28` cases) and added `tests/test_phase5_api_and_playbooks.py` (4 new tests).
  - **Verified:** `eval_suite --live` → **`68/68` tests (`100.0%`)** in `35.506s`, **`4/4` security (`100.0%`)**, **`28/28` benchmark (`100.0%`, `127.11ms`)**, Live API `True`, Screen `True (1280x720)`, `scripts/check_release.py` → `17 pins match`, `docker compose config` → exit `0`.

- [x] **Milestone 15: Phase 6 — Read Aloud Voice Reply, RAG Quality Eval & Windows Packaging (`v3.2`)**
  - Added zero-dependency **Listen / Stop** Read Aloud control (`_strip_markdown_for_speech()` + Web Speech API via `st.iframe`) on assistant messages in `app/ui.py` (fixed Streamlit 1.69 deprecation from `components.v1.html` → `st.iframe`).
  - Added deterministic RAG quality harness `evals/rag_eval.py` measuring `Hit@2` (`100.0%`), `CitationPrecision` (`100.0%`), and `ZeroHallucination` (`True`).
  - Added `scripts/build_desktop_exe.ps1` (optional PyInstaller standalone Windows `.exe` builder excluding secrets/data/logs).
  - Expanded `evals/benchmark.py` with Phase 6 category (`28 → 32` cases) and added `tests/test_phase6.py` (3 new tests).
  - **Verified:** `rag_eval` → `ok=True | Hit@2=100.0% | CitationPrecision=100.0% | ZeroHallucination=True`; `eval_suite --live` → **`71/71` tests (`100.0%`)** in `25.886s`, **`4/4` security (`100.0%`)**, **`32/32` benchmark (`100.0%`, `717.01ms`)**, `scripts/check_release.py` → `17 pins match`.

- [x] **Milestone 16: Phases 7 & 8 — Telemetry, Open-Source Release Docs & Hardening (`v3.3.0`)**
  - Added secret-redacting `src/telemetry.py` wired into `ask_devmind()` and a new **Telemetry** tab inside `app/eval_dashboard.py`.
  - Added `docs/ARCHITECTURE.md`, `LICENSE` (MIT), `CONTRIBUTING.md`, and `CHANGELOG.md`.
  - Added `tests/test_phase7_and_phase8.py` (telemetry redaction/corruption resilience, citation-spoofing prompt-injection regression, secret-extension sweep, playbook validation, release docs) and expanded `evals/benchmark.py` (`32 → 36` cases).
  - **Verified:** `eval_suite --live` → **`75/75` tests (`100.0%`)** in `22.364s`, **`4/4` security (`100.0%`)**, **`36/36` benchmark (`100.0%`, `605.54ms`)**, Live API `True`, Screen `True (1280x720)`, `scripts/check_release.py` → `17 pins match`.

- [x] **Milestone 17: Phase 9 — Multi-Format Chat Export & Official Release Tag (`v3.4.0`)**
  - Added `src/export.py` with secret-redacted **Markdown**, structured **JSON**, and XSS-escaped printable **HTML (PDF-ready)** exports (zero new dependencies).
  - Wired export format selector into `app/ui.py` sidebar.
  - Added `tests/test_phase9.py` (4 new tests) and expanded `evals/benchmark.py` (`36 → 40` cases).
  - Tagged release **`v3.4.0`** and pushed to GitHub.

- [x] **Milestone 18: Phase 10 — API Hardening, Prompt Library, Chat Search & Permanent VS Code Setup (`v3.5.0`)**
  - Verified `https://github.com/Harsh18-ux/DevMindAI` is **PUBLIC** (`private=False`, `default_branch=main`).
  - Repaired corrupted `%APPDATA%\Code\User\settings.json` (backup saved as `.bak`), enabled `"window.restoreWindows": "all"`, created `DevMindAI.code-workspace`, updated `.vscode/launch.json` (5 run configs), added Desktop shortcut `DevMind AI (VS Code).lnk`, and opened the workspace in VS Code.
  - Added FastAPI `X-Request-ID`, `X-Process-Time-Ms`, and sliding-window rate-limiting middleware (`app/api.py`, `version="3.5.0"`, `/health` exempt, HTTP `429` + `Retry-After`).
  - Added curated `src/prompts.py` + `GET /prompts` + sidebar **Prompt templates** picker and **conversation search** filter in `app/ui.py`.
  - Added `tests/test_phase10.py` (4 new tests) and expanded `evals/benchmark.py` (`40 → 44` cases).
  - Tagged release **`v3.5.0`** and pushed to public GitHub.

- [x] **Milestone 19: Phases 11 & 12 — Final Portfolio Release (`v4.0.0`)**
  - Added `src/bookmarks.py` (deduplicated, redacted answer bookmarks + Markdown export) and anonymized `👍 / 👎` feedback via `telemetry.record_feedback()`, wired into `app/ui.py`.
  - Added `SECURITY.md` and `docs/RELEASE_NOTES_v4.0.0.md`.
  - Bumped API and JSON export version to `4.0.0`.
  - Added `tests/test_v4_release.py` and expanded `evals/benchmark.py` (`44 → 50` cases).
  - Tagged release **`v4.0.0`** and pushed to public GitHub.

- [x] **Milestone 20: v5.0.0 — User Accounts, Multi-User Workspaces & Modern Web SPA**
  - Added stdlib SQLite authentication (`src/auth.py`: salted PBKDF2-HMAC-SHA256, SHA-256 session token hashes, 7-day expiry, constant-time compare).
  - Added owner-scoped multi-user workspaces, persisted chat history & bookmarks (`src/workspaces.py`).
  - Added FastAPI `/auth/*` and `/workspaces/*` endpoints + mounted zero-Node web SPA at `/web` (`app/api.py`, `version="5.0.0"`).
  - Built `frontend/index.html`, `frontend/styles.css`, `frontend/app.js`, and `run_web_app.ps1` (Node.js not installed locally, so zero-Node ES-module SPA guarantees 100% runnable verification).
  - Added `data_store/` to `.gitignore`, allowlisted new runtime modules & `frontend/` in `.dockerignore`, added `tests/test_v5_accounts_workspaces.py`, expanded benchmark to **56 cases**.
  - Tagged release **`v5.0.0`** and pushed to public GitHub.

- [x] **Milestone 21: v6.0.0 — Per-Workspace RAG Isolation, Hybrid RRF, SSE Streaming & Showcase**
  - Added `workspace_scope(workspace_id)` + pure-Python `hybrid_rerank()` (Reciprocal Rank Fusion) in `src/rag.py`.
  - Added `stream_devmind()` in `src/agent.py` and `POST /ask/stream` (SSE) + per-workspace `/workspaces/{id}/documents|upload|index` in `app/api.py` (`version="6.0.0"`).
  - Updated `frontend/` SPA with Workspace PDFs upload & index controls.
  - Added `docs/assets/devmind_live_ui.png` (embedded in `README.md` with badges) and `docs/DEPLOYMENT_PROD.md`.
  - Added `tests/test_v6_platform.py` (5 new tests) and expanded `evals/benchmark.py` (`56 → 62` cases).
  - Tagged release **`v6.0.0`** and pushed to public GitHub.
