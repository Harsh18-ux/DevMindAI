# DevMind AI — Release Notes `v4.0.0`

**Live App:** https://devmindai-harsh.streamlit.app/  
**Public Repository:** https://github.com/Harsh18-ux/DevMindAI  
**License:** MIT

## Highlights
- **Cloud RAG & Agentic Routing:** Google Gemini (`gemini-3.5-flash-lite` + `gemini-embedding-001`), LangGraph history-aware router, follow-up query rewriting, SHA-256 deduplicated ChromaDB indexing, and verified inline page citations.
- **Voice Input & Read Aloud:** Native microphone button inside `st.chat_input` (right beside the send arrow) + zero-dependency **Listen / Stop** Web Speech API playback on every reply.
- **Multi-Format Exports & Bookmarks:** Save important answers with one click, search conversations, give anonymized `👍 / 👎` feedback, and export chats as **Markdown**, **JSON**, or **printable HTML (PDF-ready)**.
- **FastAPI Backend (`v4.0.0`):** `/health`, `/documents`, `/upload`, `/index`, `/ask`, `/transcribe`, `/playbooks`, `/plan`, and `/prompts` with `X-Request-ID`, `X-Process-Time-Ms`, and sliding-window rate limiting.
- **Local Desktop Agent (Windows):** Sandboxed file reading/searching, Gemini Vision `/screen`, unified diff edits with backup/undo (`/write`, `/undo`), blocklist-protected `/run`, multi-step LangGraph `/plan`, reusable `/playbooks`, `/run-playbook`, and optional PyAutoGUI `/gui` wrapper.
- **Observability & Quality:** Local Eval & Telemetry Dashboard (`app/eval_dashboard.py`), deterministic RAG quality harness (`evals/rag_eval.py`), 50-case offline regression benchmark, Docker Compose, GitHub Actions CI, and `scripts/check_release.py` leak guard.
- **Developer Experience:** `DevMindAI.code-workspace`, repaired VS Code settings (`window.restoreWindows: "all"`), 5 debug configurations, and permanent Desktop launcher shortcut.

## Quality Metrics
- **Automated Tests:** 87+ passing offline & integration tests (`100%`)
- **Security Guardrails:** `4/4` (`100%`)
- **Regression Benchmark:** `50/50` (`100%`)
- **RAG Quality Eval:** `Hit@2 = 100%`, `CitationPrecision = 100%`, `ZeroHallucination = True`
- **Pinned Dependencies:** `17` exact pins verified on Python 3.13 (Windows & Linux Docker)
