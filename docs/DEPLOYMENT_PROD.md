# Production Scale-Out Blueprint (`v6.0.0`)

DevMind AI ships ready to run on a single host with **zero external infrastructure** (SQLite + local ChromaDB + in-memory rate limiting). When scaling past a single server or supporting many concurrent users in production, swap those three adapters as outlined below:

| Component | Current (Single-Node, Zero-Ops) | Production Multi-Node Target |
| :--- | :--- | :--- |
| **Accounts & Workspaces** | SQLite WAL (`src/auth.py`, `src/workspaces.py`) | **PostgreSQL 16** (SQLAlchemy / psycopg3) |
| **Vector Store** | Per-workspace ChromaDB (`workspace_scope(id)`) | **PostgreSQL + `pgvector`** or **Qdrant Cloud** |
| **PDF File Storage** | `data/ws_{id}/` local directory | **S3 / Cloudflare R2** bucket with signed URLs |
| **Rate Limiting** | In-memory sliding window (`app/api.py`) | **Redis** (`INCR` + `EXPIRE` per client IP/user) |
| **Auth Tokens** | Opaque 32-byte bearer tokens (SHA-256 hashed in DB) | Keep opaque tokens in Redis/Postgres + HTTPS/TLS termination |
| **Streaming** | Native SSE (`POST /ask/stream`) | Behind Nginx/Caddy with `proxy_buffering off;` |

## Recommended Hosting
1. **Quick Free Demo (already live):** Streamlit Community Cloud → `https://devmindai-harsh.streamlit.app/` (ephemeral disk).
2. **Durable Multi-User API + `/web` SPA:** Deploy `Dockerfile` (`uvicorn app.api:app --host 0.0.0.0 --port 8000`) on **Render**, **Railway**, or **Fly.io** with persistent volumes mounted to `/app/data`, `/app/chroma_db`, and `/app/data_store`.
3. **Environment Variables Required:**
   - `GOOGLE_API_KEY` (required — server-side secret only)
   - `API_RATE_LIMIT_PER_MIN` (optional, default `60`)
   - `DEVMIND_DB_PATH` (optional, default `data_store/devmind_users.sqlite3`)
