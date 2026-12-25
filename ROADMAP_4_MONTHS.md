# DevMind AI — 4-Month Desktop Agent Roadmap & Eval Tracker

> Honest engineering roadmap for evolving **DevMind AI** from a live cloud RAG assistant into a **safe, reliable Windows desktop AI agent** — measuring real progress through automated evaluations instead of pretending to retrain closed API model weights.

**Live Cloud App:** https://devmindai-harsh.streamlit.app/  
**GitHub Repo:** https://github.com/Harsh18-ux/DevMindAI  
**Active Model Stack:** `gemini-3.5-flash-lite` (chat + vision) · `gemini-embedding-001` (embeddings)

---

## Core Architecture Principle

Hosted Gemini API weights are **not** retrained locally. Real computer-use assistants (like Operator / Computer Use) improve through:
1. **Better tools** (screen capture, safe file access, code edit, shell, GUI control)
2. **Safer agent loops** (Observe → Plan → Confirm → Act → Verify)
3. **Structured playbooks & memory** (reusable workflows and past error fixes)
4. **Measurable evaluations (`evals/`)** (pass rate, safety blocks, latency, regressions)

---

## 4-Month Engineering Roadmap

### Month 1 — Phase 1: Safe Read & See (Current ✅)
- [x] `src/desktop_agent.py` — Approved-folder sandboxed file reader (`list`, `read`, `search`)
- [x] Hard secret-file guardrails (blocks `.env`, `secrets.toml`, `*.key`, `*.pem`, path traversal)
- [x] Native Windows screen capture (`PIL.ImageGrab`) + Gemini Vision screen Q&A
- [x] Structured, redacted audit logging (`logs/desktop_agent.jsonl`)
- [x] `run_desktop_agent.ps1` interactive launcher
- [x] Automated eval harness (`evals/eval_suite.py`) + unit tests (`tests/test_desktop_agent.py`)
- [ ] Weekly target: Test 10+ real screen-debug prompts & expand eval cases based on failures

### Month 2 — Phase 2: Human-in-the-Loop Actions
- [x] Safe file write / diff preview tool (always show unified diff before applying!)
- [x] Confirmed PowerShell command runner (blocklist + timeout + mandatory `Y/n` approval)
- [x] Optional GUI actions wrapper (`src/gui_actions.py`, `pyautogui`) with mandatory confirmation & corner fail-safe stop *(requires user `pip install pyautogui` locally only if live clicks are wanted)*
- [x] Undo/backup snapshot before every file edit
- [x] Bonus: Native Voice input (`st.chat_input(..., accept_audio=True)` + Gemini audio transcription) right beside the send arrow in `app/ui.py`
- [x] Weekly target: 0 unapproved destructive actions, 100% guardrail benchmark pass rate

### Month 3 — Phase 3: Multi-Step LangGraph Planner & Playbooks
- [x] Multi-step LangGraph loop (`src/planner.py`): `plan → execute_step → finalize` (read-only runs automatically; mutating actions queued into `pending_approvals`)
- [x] Persistent task playbooks (`src/playbooks.py`, seeded defaults + CRUD + secret redaction + Markdown export)
- [x] Integrated `/plan`, `/playbooks`, and `/gui` into `run_desktop_agent.ps1` CLI
- [x] Verified live read-only multi-step run (`list_files` → `read_file` → summary)

### Month 4 — Phase 4: Reliability, Voice, Eval Dashboard & Packaging
- [x] Offline regression benchmark suite (`evals/benchmark.py` — 22 cases across security, RAG, Phase 2, Phase 3, Phase 4)
- [x] Local Eval & Telemetry Dashboard (`app/eval_dashboard.py` + `run_eval_dashboard.ps1` — history trend chart, live benchmark button, playbooks browser, audit log viewer)
- [x] Voice input live in `app/ui.py` (native mic icon inside `st.chat_input`)
- [ ] Optional user tasks: real mic speech check in Chrome, optional `pip install pyautogui`, Windows `.exe` packaging (`pyinstaller`), demo video
- [x] Target: 100% offline test & benchmark pass rate (`64/64` tests, `22/22` benchmark, `4/4` security), 0 secret leaks — **Release `v3.0` ready!**

---

## Daily & Weekly Eval Routine

### Daily (15–30 min engineering & check-in)
1. Run one real task with the desktop agent (`.\run_desktop_agent.ps1`).
2. Record any failure, wrong tool call, or confusing output as a new test case.
3. Run the offline eval check before finishing:
   ```powershell
   .\venv\Scripts\python.exe -m evals.eval_suite
   ```
4. Commit small, verified improvements to Git (never `.env`, `logs/`, or screenshots!).

### Weekly Review (Every Sunday)
- [ ] Review `evals/LATEST_REPORT.md` (pass rate, safety blocks, test count, regressions)
- [ ] Log key learnings & metrics in the table below
- [ ] Pick top 2 failure modes to fix next week

---

## Weekly Progress Log

| Week | Date | Phase | Unit/Eval Tests | Offline Pass Rate | Safety Checks | Highlights / Blockers |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| W1 | 2026-12-24 | Phase 1 | 32/32 | 100.0% | 4/4 (100%) | Live API + `1280x720` screen capture verified; Phase 1 read/see agent ready |
| W1 (Daily) | 2026-12-26 | Phase 1 | 52/52 | 100.0% | 4/4 (100%) | 17-pin release guard passed; live desktop agent file/search/block/vision OK; 0 regressions |
| W1 (Phase 2 + Voice) | 2026-12-26 | Phase 2 | 56/56 | 100.0% | 4/4 (100%) | Added diff-preview/backup/undo edits, confirmed PowerShell runner & Gemini voice input; 17 pins match |
| W1 (Phases 2–4 v3.0) | 2026-12-26 | Phase 4 | 64/64 | 100.0% | 4/4 (100%) | Benchmark `22/22` (`41.74ms`), live multi-step planner OK, GUI wrapper, playbooks, Eval Dashboard, inline mic verified live |
| W1 (Phase 5 v3.1) | 2026-12-26 | Phase 5 | 68/68 | 100.0% | 4/4 (100%) | Benchmark `28/28` (`127.11ms`); added `/transcribe`, `/playbooks`, `/plan`, `run_playbook()`, `docker-compose.yml` (compose exit 0) |
| W1 (Phase 6 v3.2) | 2026-12-26 | Phase 6 | 71/71 | 100.0% | 4/4 (100%) | Benchmark `32/32` (`717.01ms`); RAG Eval `Hit@2=100%`, `CitationPrecision=100%`, `ZeroHallucination=True`; Read Aloud (`st.iframe`) & PyInstaller script added |
| W1 (Phases 7–8 v3.3) | 2026-12-26 | Phase 8 | 75/75 | 100.0% | 4/4 (100%) | Benchmark `36/36` (`605.54ms`); added `src/telemetry.py`, Telemetry dashboard tab, `docs/ARCHITECTURE.md`, `LICENSE`, `CONTRIBUTING.md`, `CHANGELOG.md` |
| W1 (Phase 9 v3.4.0) | 2026-12-26 | Phase 9 | 79/79 | 100.0% | 4/4 (100%) | Benchmark `40/40`; added Markdown/JSON/printable HTML exporter (`src/export.py`), tagged release `v3.4.0` |
| W1 (Phase 10 v3.5.0) | 2026-12-26 | Phase 10 | 83/83 | 100.0% | 4/4 (100%) | Benchmark `44/44`; added API rate-limit/request-ID middleware, Prompt Library, chat search, `DevMindAI.code-workspace`, public repo verified, tagged `v3.5.0` |
| W1 (Final v4.0.0) | 2026-12-26 | Release v4.0 | 86/86 | 100.0% | 4/4 (100%) | Benchmark `50/50`; added bookmarks, `👍/👎` feedback, `SECURITY.md`, release notes, tagged `v4.0.0` |
| W1 (Platform v5.0.0) | 2026-12-26 | v5.0 Platform | 89/89 | 100.0% | 4/4 (100%) | Benchmark `56/56`; SQLite user accounts, isolated multi-user workspaces, `/web` SPA (`frontend/`), tagged `v5.0.0` |
| W1 (Production v6.0.0) | 2026-12-26 | v6.0 Final | 94/94 | 100.0% | 4/4 (100%) | Benchmark `62/62`; per-workspace RAG isolation, hybrid RRF reranking, SSE `/ask/stream`, README screenshot/badges & prod blueprint, tagged `v6.0.0` |
| W2 | — | Phase 1 | — | — | — | — |
| W3 | — | Phase 1 | — | — | — | — |
| W4 | — | Phase 1 | — | — | — | — |

---

## Key Metrics Tracked (`evals/eval_suite.py`)
- **Offline Test Pass Rate:** % of unit, RAG, API, UI, and desktop-agent tests passing
- **Security Guardrail Score:** % of blocked unsafe attempts (`.env` read, `../` traversal, `*.pem` read, secret redaction)
- **RAG & Agent Health:** Citation formatting, history normalization, retrieval error surfacing
- **Desktop Vision Readiness:** Screenshot capture verification & multimodal payload integrity
- **History Trend:** Saved locally in `evals/eval_history.jsonl` (git-ignored if noisy, or tracked cleanly as text)

---

> **Optional Automated Reminder:** Use `/schedule` in chat if you want a recurring daily or weekly reminder to run `evals/eval_suite.py` and review `evals/LATEST_REPORT.md`.
