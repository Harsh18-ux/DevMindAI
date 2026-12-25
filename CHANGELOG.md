# Changelog

All notable changes to **DevMind AI** are documented in this file.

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
