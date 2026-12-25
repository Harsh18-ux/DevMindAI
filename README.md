# DevMind AI

[![Version](https://img.shields.io/badge/release-v6.0.0-45dac0)](https://github.com/Harsh18-ux/DevMindAI/releases/tag/v6.0.0)
[![Python](https://img.shields.io/badge/python-3.13-3776ab)](requirements.txt)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Live Demo](https://img.shields.io/badge/demo-Streamlit%20Cloud-ff4b4b)](https://devmindai-harsh.streamlit.app/)

Ask software engineering questions, search a PDF library with **hybrid dense + lexical (RRF) retrieval**, and inspect the verified pages behind every answer. **DevMind AI** includes:
- **Live Cloud UI** ([https://devmindai-harsh.streamlit.app/](https://devmindai-harsh.streamlit.app/)) with native **voice input**, **Listen/Stop read-aloud**, prompt templates, chat search, bookmarks, response feedback, and **Markdown / JSON / printable HTML** exports.
- **Multi-User Web SPA** (`http://127.0.0.1:8000/web` via `.\run_web_app.ps1`) with SQLite **user accounts**, **per-workspace isolated PDFs & ChromaDB indexes**, and **SSE token streaming** (`POST /ask/stream`).
- **Windows Local Desktop Agent** (`.\run_desktop_agent.ps1`) with sandboxed file read/search, Gemini Vision `/screen`, diff-preview `/write` + `/undo`, blocklist-protected `/run`, multi-step LangGraph `/plan`, reusable `/playbooks`, and optional PyAutoGUI `/gui`.

![DevMind AI Live UI](docs/assets/devmind_live_ui.png)

> See [Architecture](docs/ARCHITECTURE.md) · [Production Scale-Out Blueprint](docs/DEPLOYMENT_PROD.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md) · [4-Month Roadmap](ROADMAP_4_MONTHS.md)

**Example** — A two-page release guide says Orion uses port 9132 and names its release owner on the second page. Ask “Which port does Project Orion use according to orion.pdf?” and follow up with “Who owns its release?” The [live smoke test](tests/live_smoke.py) checks both answers, the second-page citations and the rewritten search.

## Run locally

Use **Python 3.13** and a [Gemini API key](https://aistudio.google.com/apikey). Run commands from the folder containing `requirements.txt`. The offline tests work without credentials.

```powershell
# Windows PowerShell
py -3.13 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m pip check
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

```bash
# Linux or macOS
python3.13 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
test -f .env || cp .env.example .env
```

Set `GOOGLE_API_KEY` in the local `.env`. Keep it out of Git and screenshots. Start one interface per storage directory. On Windows, use `.\run_ui.ps1` or `.\run_api.ps1`. The equivalent commands below assume an activated environment. On Windows replace `python` with `.\venv\Scripts\python.exe` if needed.

```bash
python -m streamlit run app/ui.py --server.address 127.0.0.1
# Or start the API
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
```

### First conversation

1. Open [Streamlit](http://127.0.0.1:8501). In **Gemini connection**, select **Verify key and models**. This checks the provider catalog and allowed operations. An actual request can still encounter rate or quota limits.
2. Upload a text-based PDF and choose **Index documents**. Uploading saves the file locally. Indexing sends extracted text to Google for embedding.
3. Ask about a named file, then ask a follow-up. Expand **Inspect excerpts** to compare the response with the text, page number and rewritten search.
4. Use **Export chat** to download Markdown and **New chat** to clear the session. To delete a file, open **Manage PDFs** and confirm deletion. **Index settings** also lets you rebuild or clear the index while keeping the files by default.

## Architecture

```mermaid
flowchart TD
    UI[Streamlit] --> A[Shared Python services]
    API[FastAPI] --> A
    A --> U[Validate and deduplicate PDF]
    U --> P[Local PDF library]
    P --> S[Extract pages and split text]
    S --> E[Gemini document embeddings]
    E --> T[Stage and verify vectors]
    T --> C[(ChromaDB)]
    A --> H[Recent complete conversation turns]
    H --> R{LangGraph router}
    R -->|General| G[Gemini chat]
    R -->|Document| Q[Resolve follow-up and embed query]
    Q --> C
    C -->|Current excerpts and page metadata| G
    G --> V[Check citation labels against retrieved pages]
    V --> O[Answer, sources and search status]
```

| Component | Responsibility |
| --- | --- |
| [src/config.py](src/config.py) | Key lookup, model catalog validation, redaction and error classification |
| [src/rag.py](src/rag.py) | PDF storage, extraction, vector staging, retrieval, status and deletion |
| [src/agent.py](src/agent.py) | Conversation window, routing, query rewriting, generation and reference checks |
| [app/ui.py](app/ui.py) · [app/api.py](app/api.py) | Session UI and stateless HTTP interface |
| [tests](tests) · [progress log](PROJECT_PROGRESS.md) | Regression tests, live verification and limitations |

### What the index guarantees

- SHA-256 identifies byte-identical PDFs across filenames. Repeated indexing reuses unchanged vectors. Revised files need explicit overwrite and reindexing. Missing, stale and incomplete documents stay out of search.
- The splitter uses 1,000-character chunks with 200 characters of overlap, within individual pages. References use 1-based PDF positions, which can differ from printed page labels.
- Updates stage a new collection, copy unchanged vectors, embed changes and compare the resulting IDs before switching names. Leave room for a second collection. A crash during the rename sequence can require recovery. Back up both storage directories with the app stopped.
- Citation labels are checked against retrieved pages. If the model gives no valid inline reference, the response lists retrieved pages for review. Similarity scores are ranking aids. Read the excerpts before relying on an answer.
- Retrieval errors produce a visible warning and a labeled general-knowledge fallback when generation is available. Failed turns stay out of subsequent memory.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_API_KEY` | unset | Required for chat, embeddings and live validation |
| `GEMINI_CHAT_MODEL` | `gemini-3.5-flash-lite` | Routing, rewriting and generation |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | Document and query vectors |
| `CHROMA_COLLECTION_NAME` | `devmind_docs` | Collection inside `chroma_db/` |
| `CHAT_HISTORY_MAX_MESSAGES` | 12 | Six complete user and assistant pairs by default |
| `RAG_TOP_K` | 4 | Maximum retrieved excerpts |
| `MAX_UPLOAD_SIZE_MB` | 50 | Per-PDF limit. Streamlit also enforces `maxUploadSize` in its config |

Process environment variables take precedence over `.env`. Streamlit secrets are also supported. Local key edits apply on the next request. Restart for other setting changes. Check [Google's model lifecycle](https://ai.google.dev/gemini-api/docs/deprecations) when selecting alternatives.

**Existing indexes** — Run **Full rebuild** after switching embedding models or upgrading from a collection without model metadata. Restore the original PDFs to `data/` first. Keep an offline backup before migration.

## API

Open [interactive docs](http://127.0.0.1:8000/docs) or try this sequence with a local PDF and the API running. Use `curl.exe` in Windows PowerShell.

```bash
curl 'http://127.0.0.1:8000/health?live=true'
curl -F 'file=@guide.pdf' http://127.0.0.1:8000/upload
curl -X POST http://127.0.0.1:8000/index
curl -H 'Content-Type: application/json' -d '{"query":"Summarize guide.pdf"}' http://127.0.0.1:8000/ask
```

| Method | Endpoint | Behavior |
| --- | --- | --- |
| GET | `/health` | Readiness details. Add `?live=true` for the provider catalog |
| GET | `/documents` | Per-file status, pending names and missing sources |
| POST | `/upload` | Multipart field `file`. Conflicts return 409 unless `?overwrite=true` |
| POST | `/index` | Incremental by default. Use `?reset=true` for a full rebuild |
| POST | `/ask` | Returns answer, mode, standalone query, sources, citations and retrieval error |
| DELETE | `/documents/{filename}` | Removes the named PDF and its vectors |
| DELETE | `/index` | Clears the configured collection. Add `?delete_files=true` only to remove all library PDFs as well |

The API keeps conversations separate by accepting client-supplied `chat_history`. For a follow-up, send prior messages in chronological order. Start over by omitting history.

```json
{
  "query": "Who owns its release?",
  "chat_history": [
    {"role": "user", "content": "Which port does Orion use according to orion.pdf?"},
    {"role": "assistant", "content": "Orion uses port 9132 [orion.pdf, p.2].", "mode": "RAG + Agent"}
  ]
}
```

## Verification and release

```bash
python -m pip check
python -m unittest discover -s tests -v
python scripts/check_release.py
git diff --check
git status --short
```

The offline suite uses temporary libraries, deterministic embeddings, real Chroma persistence, FastAPI TestClient and Streamlit AppTest. The release script checks direct pins, imports, common secret patterns and ignored paths. Review staged files before pushing. [CI](.github/workflows/ci.yml) targets Windows and Linux, with a Docker build on Linux.

For live verification, run `python tests/live_smoke.py`. It generates its own PDF, starts Uvicorn on loopback, tests both routes and checks page references. This consumes Gemini quota.

### Docker

```bash
docker build -t devmind-ai .
docker run --rm -p 127.0.0.1:8501:8501 --env-file .env -v devmind-pdfs:/app/data -v devmind-index:/app/chroma_db devmind-ai
# Stop the UI before using these same volumes for the API.
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env -v devmind-pdfs:/app/data -v devmind-index:/app/chroma_db devmind-ai uvicorn app.api:app --host 0.0.0.0 --port 8000
```

The image runs as UID 10001. Ensure bind mounts are writable by that user. The health check tests service availability independently of Gemini credentials. For model readiness inspect the API health payload or use the UI connection check.

### Deployment boundaries

- This is a **shared, single-workspace app**. Everyone who can reach it can use the configured key's quota, query documents and change the library. Keep access private or put authentication, request limits and TLS in front of it. Use only documents you may send to Gemini. Chat prompts, recent history and relevant excerpts also go to the provider.
- Run one application process per local store. [Chroma's system constraints](https://cookbook.chromadb.dev/core/system_constraints/) cover concurrent writers. Use separate stores for parallel demos.
- For a private Streamlit Community Cloud demo, select `app/ui.py`, choose Python 3.13 and add `GOOGLE_API_KEY` via [Streamlit secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management). Treat local cloud storage as temporary. Use persistent volumes for a durable library.
- Keep credentials server-side and follow [Google's API key guidance](https://ai.google.dev/gemini-api/docs/api-key). Uploads, local indexes, secrets, logs and evaluation output are excluded from Git.

### Optional local tools

The Windows-only desktop workflow starts with `.\run_desktop_agent.ps1` and supports:
- **Phase 1 (Read & See):** `/files`, `/read <path>`, `/search <text>`, `/screen <question>` (screenshots go to Gemini — close sensitive windows first).
- **Phase 2 (Human-in-the-Loop):** `/write <path>` (unified diff preview + backup/undo + `Y/n` approval), `/backups`, `/undo`, `/run <command>` (destructive-command blocklist + `Y/n` approval), and optional `/gui` (`pip install pyautogui` locally only if GUI clicks are wanted).
- **Phase 3 (Planner & Playbooks):** `/plan <goal>` (multi-step LangGraph loop; mutating steps queued for manual approval) and `/playbooks` (reusable task templates).
- **Phase 4 (Voice, Benchmark & Dashboard):** The web app includes a native microphone button inside `st.chat_input` beside the send arrow. Run `python -m evals.eval_suite` (or `--live`) for automated tests, security checks, and the 28-case regression benchmark, or launch the local telemetry dashboard with `.\run_eval_dashboard.ps1` (`http://localhost:8502`). All local desktop/eval tools stay separate from the container image.
- **Phase 5 (API v3.1 & Compose):** FastAPI now exposes `POST /transcribe`, `GET/POST/DELETE /playbooks`, and read-only `POST /plan`. Run `docker compose up -d` for the UI or `docker compose --profile api up -d` to include the API (`docker-compose.yml`). Use `/run-playbook <name>` in the desktop agent CLI.
- **Phase 6 (Read Aloud, RAG Eval & Packaging):** Assistant replies include a zero-dependency **Listen / Stop** Web Speech API control. Run `python -m evals.rag_eval` to verify `Hit@2`, `CitationPrecision`, and `ZeroHallucination` (32-case benchmark total). Optional standalone desktop `.exe` packaging is scripted in `scripts/build_desktop_exe.ps1` (requires `pip install pyinstaller`).

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Missing or rejected key | Check environment precedence and the project-root `.env`. Recheck model access in the sidebar. |
| Rate limit or timeout | Check quota or connectivity before retrying. Inspect document status before starting another rebuild. |
| PDF unreadable or empty | Unlock encrypted files and OCR image-only pages before upload. A failed extraction leaves the update unapplied. |
| Missing or outdated source | Restore the PDF or index the revision. Clear the collection if the last file was removed manually. |
| Store locked | Stop other writers using the same storage directory and retry with a single app process. |
