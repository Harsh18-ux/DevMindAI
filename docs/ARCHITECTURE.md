# DevMind AI — System Architecture

## High-Level Overview

```mermaid
flowchart TB
    subgraph Cloud["Web & API Layer"]
        UI["Streamlit UI (app/ui.py)\nVoice Mic + Read Aloud + Citations"]
        API["FastAPI v3.1 (app/api.py)\n/ask /upload /index /transcribe /plan /playbooks"]
    end

    subgraph Core["Agent & RAG Core (src/)"]
        AG["LangGraph Agent (src/agent.py)\nRouter → Query Rewriter → Grounded Generator"]
        RAG["ChromaDB RAG (src/rag.py)\nSHA-256 Dedup + Deterministic IDs"]
        CFG["Config & Guardrails (src/config.py)\nKey Validation + Secret Redaction"]
        TEL["Telemetry (src/telemetry.py)\nLatency & Mode Aggregates"]
    end

    subgraph Local["Local Windows Desktop Agent"]
        DA["Desktop Agent (src/desktop_agent.py)\nRead/Search/Vision/Write+Undo/Run"]
        PL["LangGraph Planner (src/planner.py)\nRead-Only Auto + Approval Queue"]
        PB["Playbooks (src/playbooks.py)\nReusable Task Templates"]
        GUI["Optional GUI Wrapper (src/gui_actions.py)\nPyAutoGUI Failsafe"]
    end

    subgraph Evals["Quality & Reliability (evals/)"]
        ES["eval_suite.py (Tests + Security + Live)"]
        BM["benchmark.py (36 Cases)"]
        RE["rag_eval.py (Hit@K + Precision)"]
        DASH["Eval Dashboard (app/eval_dashboard.py)"]
    end

    UI --> AG
    API --> AG
    API --> PL
    API --> PB
    AG --> RAG
    AG --> CFG
    AG --> TEL
    PL --> DA
    PL --> PB
    DA --> GUI
    ES --> BM
    BM --> RE
    DASH --> ES
    DASH --> TEL
    DASH --> PB
```

## Security & Trust Boundaries
- **Cloud vs. Local:** The Streamlit Cloud web app cannot access a visitor's screen or files. Local screen/file/command tooling runs strictly on the user's PC via `run_desktop_agent.ps1`.
- **No Secret Leakage:** `.env`, `secrets.toml`, `*.key`, `*.pem`, `*.pfx`, `*.p12`, `chroma_db/`, `data/*.pdf`, and `logs/` are excluded from Git and Docker images. `scripts/check_release.py` enforces ignore rules and scans tracked files before release.
- **Human-in-the-Loop Safety:** File writes require unified diff preview + `approved=True` (with backup snapshots for undo); shell commands pass a destructive blocklist + `approved=True`; GUI actions require `approved=True` with `FAILSAFE=True`.
