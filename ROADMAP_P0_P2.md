# P0–P2 Roadmap Tracker

Incremental engineering roadmap for **DevMind AI** (`Harsh18-ux/DevMindAI`). Each milestone is implemented, tested, committed with its real timestamp, and pushed one step at a time.

## Milestones

- [x] **1. [P0] Bundled sample PDF + 1-click loader + starter questions**
  - Added 2-page `app/assets/orion_release_notes.pdf` (Project Orion v2.4 release notes), included in `Dockerfile` and `.dockerignore`.
  - Added 1-click **Load sample PDF** button in `app/ui.py` sidebar (auto-indexes when `GOOGLE_API_KEY` is configured; saves safely with instructions when unset).
  - Added 2 sample-specific welcome starter questions when `orion_release_notes.pdf` is indexed.
  - Added `tests/test_sample_pdf.py`.
- [x] **2. [P0] Per-session rate limit & optional BYO Gemini API key** on `app/ui.py`.
  - Added context-local `api_key_override()` and `UI_SESSION_REQUEST_LIMIT` (default `20`) in `src/config.py` so BYO keys never mutate `os.environ` or leak across users.
  - Added sidebar password input (**Use my own Gemini API key (optional)**), hosted quota meter, and quota gating across chat, voice transcription, indexing, sample PDF indexing, and full rebuild in `app/ui.py`.
  - Added `tests/test_session_quota.py`.
- [x] **3. [P0] Session-scoped upload isolation / privacy badge** on `app/ui.py`.
  - Added validated `session_scope(session_id)` in `src/rag.py` isolating each browser session to `data/s_<hex>` and `<collection>_s_<hex>`, and filtered `s_*` directories out of root `list_pdf_files()`.
  - Scoped all Streamlit library/index/chat calls to `state.ui_session_id`, added a **Private Session** sidebar badge, shortened the second Orion starter button to prevent ellipsis truncation, and suppressed the redundant `"Saved ..."` notice during 1-click auto-indexing.
  - Added `tests/test_session_isolation.py` and updated `test_conversation.py` / `test_sample_pdf.py`.
- [x] **4. [P0] Align README (Live on Cloud vs Local Only)** & draft next release notes.
  - Added **Live on Cloud vs. Local Only** comparison table, Streamlit free-tier wake-up/ephemeral-disk note, `UI_SESSION_REQUEST_LIMIT` config row, and updated session-isolation deployment boundary in `README.md`.
  - Drafted `v6.1.0` notes in `CHANGELOG.md` and `docs/RELEASE_NOTES_v6.1.0.md` (existing tags untouched).
- [ ] **5. [P1] Wire `frontend/app.js` to `POST /ask/stream` (SSE token streaming).**
- [ ] **6. [P1] Replace `alert()` / `confirm()` in `frontend/app.js`** with inline toast & confirmation modal UI.
- [ ] **7. [P1] `HttpOnly; SameSite=Lax` cookie auth (+ CSRF, Secure behind HTTPS)** alongside bearer header support.
- [ ] **8. [P1] Click-to-preview PDF excerpt modal** for citations + explicit warning for scanned/image PDFs.
- [ ] **9. [P2] Expanded noisy multi-doc RAG benchmark (40+ Q&As)** reporting Recall@5, MRR, citation precision, and latency percentiles.
- [ ] **10. [P2] Structured JSON logging & Prometheus `/metrics` endpoint** in `app/api.py`.
- [ ] **11. [P2] Persistent storage Compose profile / blueprint & smoke-test scripts.**
- [ ] **12. [P2] Mobile/accessibility polish, final full test + release check audit.**
