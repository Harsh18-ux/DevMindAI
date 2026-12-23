# 🧠 DevMind AI

**Agentic Engineering Assistant — Google Gemini + LangGraph Routing + Deduplicated ChromaDB RAG + Conversational Memory + Streamlit UI & FastAPI Backend**

DevMind AI intelligently decides whether to answer questions using general software engineering knowledge (**Direct GenAI**) or by searching your uploaded PDF knowledge base (**RAG + Agent**), rewriting follow-up questions with conversation memory and returning grounded **document source citations with 1-based page numbers**.

---

## Architecture Overview

```mermaid
flowchart LR
    U[User] --> UI[Streamlit UI\napp/ui.py]
    U --> API[FastAPI REST API\napp/api.py]
    UI --> A[LangGraph Agent\nsrc/agent.py]
    API --> A

    A --> R{History-Aware\nRouter Node}
    R -->|DIRECT / Empty KB| G[Gemini Generate Node\ngemini-3.5-flash-lite]
    R -->|RAG| RW[Follow-Up Query Rewriter\n+ Retrieve Node]
    RW --> DB[(ChromaDB\nchroma_db/)]
    DB -.->|Chunks + Scores + Citations| G
    RW -.->|Explicit retrieval_error| G
    G --> U

    PDF[Validated PDFs\ndata/] --> DEDUP[SHA-256 Deduplication\n+ Deterministic Chunk IDs]
    DEDUP --> EMB[Gemini Embeddings\ngemini-embedding-001]
    EMB --> DB
```

---

## Key Features

- **Verified Gemini Models:** Uses `gemini-3.5-flash-lite` for routing/rewriting/generation and `gemini-embedding-001` (3072-dim) for semantic embeddings, both configurable via `.env`.
- **History-Aware Agentic Routing (LangGraph):** Automatically routes between `DIRECT` and `RAG` modes using recent conversation history, and skips unnecessary calls when no documents are indexed.
- **Conversational Memory & Follow-Up Query Rewriting:** Filters out prior error messages, maintains a clean multi-turn window (`CHAT_HISTORY_MAX_MESSAGES=12`), and rewrites ambiguous follow-ups (e.g., *"Summarize that further"*) into standalone search queries for ChromaDB.
- **Duplicate-Proof RAG Pipeline:**
  - Validates uploaded files for `.pdf` extension, `%PDF-` magic bytes, readability, and size limits (`MAX_UPLOAD_SIZE_MB=50`).
  - SHA-256 content hashing detects duplicate PDFs even under different filenames.
  - Deterministic chunk IDs (`{hash}_p{page}_c{chunk}`) make incremental indexing (`reset=False`) completely idempotent.
  - Full rebuilds (`reset=True`) run an embedding preflight check *before* replacing the existing collection so a bad key or quota error never wipes working data.
- **Grounded Citations & Transparent Retrieval:** Displays deduplicated citation chips (`filename.pdf, p.2`), inline bracketed citations, relevance scores, and expandable retrieved chunk previews — and surfaces explicit `retrieval_error` warnings instead of failing silently.
- **Full Document Management & Chat Controls:** Per-document status (`Indexed` / `Outdated` / `Not indexed`), individual PDF + chunk deletion, incremental vs. full rebuild indexing, verified database clearing, chat reset, and Markdown chat export.
- **Hardened Security & Error Handling:** Live `.env` refresh, placeholder/format API key validation, optional live Gemini key/model check, secret redaction on all errors, path-traversal protection, and clear classification of invalid keys, quota limits (`429`), missing models (`404`), timeouts, and network errors.
- **Pinned Dependencies & Automated CI:** Exact pinned versions in `requirements.txt`, comprehensive offline unit/integration/API/Streamlit tests in `tests/test_smoke.py`, `Dockerfile`, and GitHub Actions CI.

---

## Project Structure

```text
DevMindAI/
├── .github/workflows/
│   └── ci.yml                 # Automated CI (pip check + offline test suite)
├── .streamlit/
│   └── config.toml            # Theme & hardened Streamlit server settings
├── app/
│   ├── ui.py                  # Polished Streamlit chat UI & document manager
│   └── api.py                 # FastAPI REST backend
├── data/                      # Uploaded PDF documents (git-ignored)
├── src/
│   ├── config.py              # Config, key validation, live check, secret redaction
│   ├── rag.py                 # PDF validation, SHA-256 dedup, ChromaDB RAG & citations
│   └── agent.py               # LangGraph router, memory, query rewriter & generation
├── tests/
│   └── test_smoke.py          # Offline unit, RAG, agent, FastAPI & UI tests
├── .dockerignore              # Container build exclusions
├── .env.example               # Safe environment variable template
├── .gitignore                 # Protects .env, secrets, venv/, chroma_db/, uploads
├── Dockerfile                 # Production container image (UI or API)
├── PROJECT_PROGRESS.md        # Audit & milestone verification log
├── requirements.txt           # Pinned Python dependencies
├── run_api.ps1                # One-click FastAPI launcher (Windows)
├── run_ui.ps1                 # One-click Streamlit launcher (Windows)
└── README.md
```

---

## Quick Start (Windows PowerShell)

### 1. Prerequisites
- **Python 3.12+** (verified on **Python 3.13.13**)
- **Git**
- A **Google Gemini API Key** from [Google AI Studio](https://aistudio.google.com/)

### 2. Install Dependencies
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure Environment Variables
```powershell
Copy-Item .env.example .env
```
Open `.env` and set your real API key (never commit `.env`!):
```env
GOOGLE_API_KEY=your_actual_gemini_api_key
```

Optional overrides in `.env`:
```env
GEMINI_CHAT_MODEL=gemini-3.5-flash-lite
GEMINI_EMBEDDING_MODEL=gemini-embedding-001
CHROMA_COLLECTION_NAME=devmind_docs
CHAT_HISTORY_MAX_MESSAGES=12
RAG_TOP_K=4
MAX_UPLOAD_SIZE_MB=50
```

---

## Usage

### Run the Streamlit Chat UI
```powershell
.\run_ui.ps1
# or directly:
.\venv\Scripts\streamlit.exe run app/ui.py
```
Open **http://localhost:8501**:
1. Click **Verify API Key & Models** in the sidebar to confirm live Gemini access.
2. Upload one or more PDF files in the sidebar.
3. Click **Index New** (incremental, duplicate-safe) or **Full Rebuild**.
4. Ask questions or follow-ups — inspect mode badges, inline citation chips, and expandable retrieved chunks.
5. Manage individual PDFs (delete file + chunks), clear the index, export chat as Markdown, or reset history.

### Run the FastAPI Backend
```powershell
.\run_api.ps1
# or directly:
.\venv\Scripts\uvicorn.exe app.api:app --reload --host 127.0.0.1 --port 8000
```
Interactive Swagger UI: **http://127.0.0.1:8000/docs**

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health?live=false` | Status, model config, KB stats (`live=true` checks Gemini API) |
| `GET` | `/documents` | Per-document index status, chunk counts & pending files |
| `POST` | `/upload?overwrite=false` | Validate & upload a PDF (rejects invalid/non-PDF & duplicates) |
| `DELETE` | `/documents/{filename}` | Delete a PDF and remove its indexed chunks from ChromaDB |
| `POST` | `/index?reset=false` | Incremental duplicate-safe indexing (`reset=true` rebuilds all) |
| `DELETE` | `/index?delete_files=false` | Clear ChromaDB collection (optionally delete PDFs) |
| `POST` | `/ask` | Run LangGraph agent with `chat_history` and return citations |

### Run Automated Tests
```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
All tests run offline with isolated temporary directories and deterministic fake embeddings — your real `data/` and `chroma_db/` are never touched.

---

## Deployment

### Docker (Streamlit UI)
```bash
docker build -t devmind-ai .
docker run -p 8501:8501 -e GOOGLE_API_KEY=your_key -v $(pwd)/data:/app/data -v $(pwd)/chroma_db:/app/chroma_db devmind-ai
```

### Docker (FastAPI Backend)
```bash
docker run -p 8000:8000 -e GOOGLE_API_KEY=your_key -v $(pwd)/data:/app/data -v $(pwd)/chroma_db:/app/chroma_db devmind-ai uvicorn app.api:app --host 0.0.0.0 --port 8000
```

### Streamlit Community Cloud
1. Push the repository to GitHub (confirm `.env`, `chroma_db/`, `data/*.pdf`, and `venv/` are excluded).
2. In Streamlit Community Cloud, set **Main file path** to `app/ui.py`.
3. Add `GOOGLE_API_KEY = "your_key"` under **App Settings → Secrets**.

---

## Push to GitHub Checklist
```powershell
git status          # Confirm .env, venv/, chroma_db/, data/*.pdf are NOT listed
git add .
git commit -m "Audit & harden DevMind AI: RAG dedup, memory, citations, UI, tests & CI"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo-name>.git
git push -u origin main
```

---

## Troubleshooting
- **`GOOGLE_API_KEY` missing or rejected:** Check `.env` in the project root, ensure there are no spaces or quotes around the key, save, and click **Verify API Key & Models** in the sidebar.
- **No extractable text from PDF:** Image-only scanned PDFs require OCR before indexing.
- **Windows file lock when clearing ChromaDB:** Stop any other running API/UI process using `chroma_db/` and retry **Clear Knowledge Base** (the app now reports accurately if clearing is incomplete).
