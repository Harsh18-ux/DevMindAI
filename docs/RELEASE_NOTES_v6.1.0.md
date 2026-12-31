# DevMind AI v6.1.0 — Release Notes (Draft)

**Focus:** P0 Cloud Demo Reliability, Visitor Privacy & Documentation Accuracy  
**Live Demo:** [devmindai-harsh.streamlit.app](https://devmindai-harsh.streamlit.app/)

## Highlights

- **1-Click Sample Document Onboarding:** Bundles the 2-page `app/assets/orion_release_notes.pdf` guide (Project Orion v2.4 release notes) with a **Load sample PDF** sidebar button that saves and auto-indexes in one click, paired with tailored starter questions so visitors can test verified page citations immediately.
- **Hosted Quota Protection & BYO Gemini Key:** Adds `UI_SESSION_REQUEST_LIMIT` (default `20` requests/session) plus an optional sidebar password input backed by thread-safe `contextvars` (`api_key_override()`), ensuring user-supplied keys stay strictly inside their own request context without mutating `os.environ`.
- **Per-Browser-Session Isolation:** Adds validated `session_scope(session_id)` in `src/rag.py`, isolating every Streamlit visitor's uploaded PDFs and ChromaDB collection (`data/s_<hex>` and `<collection>_s_<hex>`) with a **Private Session** sidebar badge.
- **Documentation Accuracy:** Updates `README.md` with a clear **Live on Cloud vs. Local Only** table, Streamlit free-tier wake-up/storage expectations, and accurate session-isolation boundaries.

## Verification

- `scripts/check_release.py`: `17 pins match. Imports, ignored paths and release file checks passed.`
- Automated test suite: **`106 / 106` PASS** (including `test_sample_pdf.py`, `test_session_quota.py`, and `test_session_isolation.py`).
- Live Streamlit Cloud checks verified `Load sample PDF`, `BYO key` / quota controls, **Private Session** badge, clean auto-index alert, and untruncated starter questions.

## Upgrade Notes

- Existing root-library files and `/workspaces/{id}` records are unaffected.
- New Streamlit sessions start in isolated `data/s_<hex>` directories; restart or wake the app cleanly from **Manage app → Reboot app** if upgrading while a container is hot-reloading.
