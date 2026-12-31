# DevMind AI

[![Version](https://img.shields.io/badge/release-v6.0.0-45dac0)](https://github.com/Harsh18-ux/DevMindAI/releases/tag/v6.0.0)
[![Python](https://img.shields.io/badge/python-3.13-3776ab)](requirements.txt)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Live Demo](https://img.shields.io/badge/demo-Streamlit%20Cloud-ff4b4b)](https://devmindai-harsh.streamlit.app/)

Ask software engineering questions, search PDFs with vector and keyword ranking, and inspect the pages behind document answers. DevMind AI combines the two rankings using reciprocal rank fusion (RRF).

![DevMind AI Live UI](docs/assets/devmind_live_ui.png)

> See [Architecture](docs/ARCHITECTURE.md) · [Production Scale-Out Blueprint](docs/DEPLOYMENT_PROD.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md) · [P0–P2 Roadmap](ROADMAP_P0_P2.md) · [4-Month Roadmap](ROADMAP_4_MONTHS.md)

### Live on Cloud vs. Local Only

| Feature | Live Cloud Demo ([devmindai-harsh.streamlit.app](https://devmindai-harsh.streamlit.app/)) | Local Only (`run_web_app.ps1` / `run_desktop_agent.ps1`) |
| :--- | :---: | :---: |
| Hybrid dense + lexical (RRF) RAG & verified page citations | Live | Available |
| 1-click **Load sample PDF** (`orion_release_notes.pdf`) + starter questions | Live | Available |
| Per-browser-session PDF & ChromaDB isolation (**Private Session**) | Live | Available |
| Hosted request quota (`20`/session) + optional BYO Gemini API key | Live | Available |
| Native voice input (chat bar mic), Read Aloud, prompt templates, bookmarks & MD/JSON/HTML exports | Live | Available |
| SQLite user accounts & persistent multi-workspace web app (`/web`) | Local / self-hosted | Available |
| SSE token streaming endpoint (`POST /ask/stream`) | Local / self-hosted API | Available |
| Windows desktop agent (`/files`, `/screen`, diff `/write` + `/undo`, `/plan`, `/playbooks`, optional `/gui`) | Not hosted | Local Windows CLI |
| Eval & telemetry dashboard (`run_eval_dashboard.ps1`) | Not hosted | Local (`:8502`) |

> **Hosting note:** The public demo runs on Streamlit Community Cloud's free tier, so it may take ~30–60 seconds to wake after inactivity and uses temporary disk storage. Click **Load sample PDF** after waking to index the bundled 2-page Project Orion release guide in one click.

**Example** — Click **Load sample PDF** to index the bundled 2-page [orion_release_notes.pdf](app/assets/orion_release_notes.pdf), which puts production port `9132`, release owner `Aarav Mehta`, and the rollback command on page 2. Ask “Which port does Project Orion use in production?” and follow up with “Who owns its release?” The separate opt-in [live smoke test](tests/live_smoke.py) generates its own two-page synthetic Orion PDF (`Mira Sol`, port `9132`) to verify both answers, page 2 citations, and query rewriting end to end.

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
| [app/ui.py](app/ui.py) · [app/api.py](app/api.py) | Streamlit session UI, shared library endpoints and authenticated workspace API |
| [src/auth.py](src/auth.py) · [src/workspaces.py](src/workspaces.py) | SQLite accounts, bearer sessions, workspace history and bookmarks |
| [frontend](frontend) | Account-based browser interface served by FastAPI |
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
| `UI_SESSION_REQUEST_LIMIT` | 20 | Hosted Streamlit requests per browser session before requiring a BYO Gemini key |
| `API_RATE_LIMIT_PER_MIN` | 60 | Requests per client IP, per API process, excluding health probes |
| `DEVMIND_DB_PATH` | `data_store/devmind_users.sqlite3` | Process environment override for the account database |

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

The shared `/ask` and `/ask/stream` routes accept client-supplied `chat_history`. For a follow-up, send prior messages in chronological order. Start over by omitting history. Streaming clients should render the final `done` event as authoritative because it contains the checked references and any retrieval warning.

```json
{
  "query": "Who owns its release?",
  "chat_history": [
    {"role": "user", "content": "Which port does Orion use according to orion.pdf?"},
    {"role": "assistant", "content": "Orion uses port 9132 [orion.pdf, p.2].", "mode": "RAG + Agent"}
  ]
}
```

### Account workspaces

Open [the web client](http://127.0.0.1:8000/web/) while the API is running. Register or sign in, select a workspace, then upload and index a PDF. Each workspace has a separate file directory, vector collection, history and bookmarks. The web client uses the workspace request endpoint. For custom clients, use `POST /auth/register` or `POST /auth/login` and send the returned token in an `Authorization: Bearer <token>` header.

The authenticated routes under `/workspaces/{id}` include `/upload`, `/documents`, `/index`, `/ask`, `/messages` and `/bookmarks`. The server supplies recent chat history. Clear a conversation with `DELETE /workspaces/{id}/messages`. Deleting the workspace itself removes its PDFs, vectors and account records for that workspace. Reserve `data/ws_<id>/` for workspace files.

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
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env -v devmind-api-pdfs:/app/data -v devmind-api-index:/app/chroma_db -v devmind-accounts:/app/data_store -v devmind-api-logs:/app/logs devmind-ai uvicorn app.api:app --host 0.0.0.0 --port 8000
```

The image runs as UID 10001. Ensure bind mounts are writable by that user. The health check tests service availability independently of Gemini credentials. For model readiness inspect the API health payload or use the UI connection check.

Compose runs Streamlit with `docker compose up --build -d`. Use `docker compose --profile api up --build -d` for both interfaces. They use separate volumes. When upgrading from the previous shared-volume Compose file, stop both services and back up PDFs, indexes and account data together. Existing API data does not automatically move to the new volumes. Restore matching account and workspace data before accepting traffic.

### Deployment boundaries

- **Streamlit isolates each browser session (`data/s_<hex>/` and `<collection>_s_<hex>`), while top-level API routes share the root library within each installation.** Keep API access private or protect the entire deployment with authentication, request limits and TLS. Account sign-in protects the `/workspaces/{id}` routes. Visitors on the hosted Streamlit demo can supply their own session-scoped Gemini API key (stored only in `contextvars` memory for that request, never written to disk or `os.environ`). Upload only material you may send to Gemini. The provider receives extracted text, prompts, recent history and relevant excerpts.
- The API planner cannot read local files or capture the server desktop. Use the local CLI for those actions. Playbook storage and unscoped API routes are shared across the installation.
- Run one application process per local store. [Chroma's system constraints](https://cookbook.chromadb.dev/core/system_constraints/) cover concurrent writers. Use separate stores for parallel demos.
- For a private Streamlit Community Cloud demo, select `app/ui.py`, choose Python 3.13 and add `GOOGLE_API_KEY` via [Streamlit secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management). Treat local cloud storage as temporary. Use persistent volumes for a durable library.
- Keep credentials server-side and follow [Google's API key guidance](https://ai.google.dev/gemini-api/docs/api-key). Uploads, local indexes, secrets, logs and evaluation output are excluded from Git.

### Optional local tools

Start the Windows desktop CLI with `.\run_desktop_agent.ps1`. Use `/files`, `/read` and `/search` for project inspection. Review previews before approving `/write`, `/undo`, `/run` or optional `/gui` actions. The CLI supports `/backups`, `/plan`, `/playbooks` and `/run-playbook`. The `/screen` command sends a screenshot to Gemini. Close sensitive windows first.

Run `python -m evals.eval_suite` for the offline report and `python -m evals.rag_eval` for the controlled retrieval benchmark. The optional `--live` evaluation also captures the local screen. The dashboard runs via `.\run_eval_dashboard.ps1` at [localhost](http://localhost:8502/). Optional GUI actions require PyAutoGUI, and `scripts/build_desktop_exe.ps1` uses PyInstaller.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Missing or rejected key | Check environment precedence and the project-root `.env`. Recheck model access in the sidebar. |
| Rate limit or timeout | Check quota or connectivity before retrying. Inspect document status before starting another rebuild. |
| PDF unreadable or empty | Unlock encrypted files and OCR image-only pages before upload. A failed extraction leaves the update unapplied. |
| Missing or outdated source | Restore the PDF or index the revision. Clear the collection if the last file was removed manually. |
| Store locked | Stop other writers using the same storage directory and retry with a single app process. |
