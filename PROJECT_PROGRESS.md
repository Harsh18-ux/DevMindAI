# DevMind AI — Engineering Summary

Current release: **`v6.0.0`** — [Live App](https://devmindai-harsh.streamlit.app/) · [GitHub](https://github.com/Harsh18-ux/DevMindAI)

## Status

| Area | Status |
| :--- | :--- |
| Pinned dependencies (`requirements.txt`) | 17 exact pins (`pip check` clean) |
| Automated tests (`evals.eval_suite`) | `94/94` passed (`100.0%`) |
| Security guardrails | `4/4` passed (`100.0%`) |
| Offline regression benchmark (`evals/benchmark.py`) | `62/62` passed (`100.0%`) |
| RAG quality eval (`evals/rag_eval.py`) | `Hit@2=100%` · `CitationPrecision=100%` · `ZeroHallucination=True` |
| Release guard (`scripts/check_release.py`) | Passed (ignore rules & secret scan clean) |
| Docker & Compose | Verified (`Dockerfile`, `docker-compose.yml`) |

## Key Components

- **Web UI (`app/ui.py`):** Streamlit chat workspace with voice input beside send arrow, Listen/Stop read-aloud, prompt templates, conversation search, bookmarks, feedback, and Markdown/JSON/HTML exports.
- **API & Multi-User SPA (`app/api.py`, `frontend/`):** FastAPI `v6.0.0` with auth, isolated per-workspace PDFs/ChromaDB collections, SSE streaming (`/ask/stream`), voice transcription (`/transcribe`), playbooks (`/playbooks`), planner (`/plan`), request IDs, and rate limiting.
- **RAG Core (`src/rag.py`, `src/agent.py`):** LangGraph routing, follow-up query rewriting, SHA-256 deduplication, deterministic chunk IDs, preflight-safe rebuilds, hybrid RRF reranking, and verified inline citations.
- **Local Desktop Agent (`src/desktop_agent.py`, `src/planner.py`, `src/playbooks.py`, `src/gui_actions.py`):** Approved-root file tools, Gemini Vision `/screen`, diff preview + backup/undo, command blocklist, multi-step planner, and optional PyAutoGUI wrapper.
