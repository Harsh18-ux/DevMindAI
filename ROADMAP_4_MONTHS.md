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
- [ ] Optional GUI actions (`pyautogui`) with mandatory confirmation & corner fail-safe stop
- [x] Undo/backup snapshot before every file edit
- [x] Bonus: Voice input (`st.audio_input` + Gemini audio transcription) in `app/ui.py`
- [ ] Weekly target: 0 unapproved destructive actions, 90%+ tool-selection accuracy

### Month 3 — Phase 3: Multi-Step LangGraph Planner & Playbooks
- [ ] Multi-step LangGraph loop: `plan → execute_tool → inspect_result → retry/ask_user → finish`
- [ ] Persistent task playbooks (save successful workflows as reusable templates)
- [ ] Context-aware VS Code, terminal error debugging, and browser workflows
- [ ] Weekly target: Complete 5+ multi-step developer tasks end-to-end with < 10% retry failures

### Month 4 — Phase 4: Reliability, Voice, Eval Dashboard & Packaging
- [ ] Full regression benchmark (50+ offline & live test tasks)
- [ ] Latency, token-cost, and error-rate dashboard inside local UI
- [ ] Optional push-to-talk voice command input
- [ ] Windows packaging (`.exe` / system-tray quick launcher) & polished portfolio demo video
- [ ] Weekly target: 95%+ offline eval pass rate, 0 secret leaks, portfolio release `v3.0`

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
