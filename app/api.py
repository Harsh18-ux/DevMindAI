"""FastAPI backend for DevMind AI."""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import ask_devmind
from src.config import (
    GEMINI_CHAT_MODEL,
    GEMINI_EMBEDDING_MODEL,
    MAX_UPLOAD_SIZE_BYTES,
    is_api_key_configured,
    validate_api_key_live,
)
from src.rag import (
    build_vector_db,
    clear_vector_db,
    delete_document,
    get_kb_stats,
    save_uploaded_pdf,
)

app = FastAPI(
    title="DevMind AI API",
    description="Generative AI + LangGraph Agentic Routing + ChromaDB RAG backend",
    version="2.0.0",
)


class ChatMessage(BaseModel):
    role: str
    content: str
    mode: Optional[str] = None


class AskRequest(BaseModel):
    query: str = Field(..., min_length=1, description="User question for DevMind AI")
    chat_history: Optional[List[ChatMessage]] = None


class Citation(BaseModel):
    source: str
    page: Any
    label: str
    relevance: Optional[float] = None


class AskResponse(BaseModel):
    query: str
    standalone_query: str = ""
    mode: str
    needs_rag: bool
    answer: str
    sources: List[Dict[str, Any]]
    citations: List[Citation] = Field(default_factory=list)
    retrieval_error: Optional[str] = None
    error: Optional[str] = None


@app.get("/health")
def health(live: bool = False) -> Dict[str, Any]:
    stats = get_kb_stats()
    payload: Dict[str, Any] = {
        "status": "ok" if not stats.get("error") else "degraded",
        "api_key_configured": is_api_key_configured(),
        "chat_model": GEMINI_CHAT_MODEL,
        "embedding_model": GEMINI_EMBEDDING_MODEL,
        "knowledge_base": stats,
    }
    if live:
        payload["live_validation"] = validate_api_key_live()
    return payload


@app.get("/documents")
def list_documents() -> Dict[str, Any]:
    return get_kb_stats()


@app.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    overwrite: bool = False,
) -> Dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files (.pdf) are supported.")

    content = await file.read()
    if len(content) > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded PDF exceeds maximum size limit.")

    result = save_uploaded_pdf(file.filename, content, allow_overwrite=overwrite)
    if not result["ok"]:
        status_code = 409 if result.get("status") == "exists" else 400
        raise HTTPException(status_code=status_code, detail=result["message"])
    return result


@app.delete("/documents/{filename}")
def remove_document(filename: str) -> Dict[str, Any]:
    result = delete_document(filename)
    if not result["ok"]:
        msg = result["message"].lower()
        status_code = 400 if "invalid filename" in msg or "only pdf" in msg else 404
        raise HTTPException(status_code=status_code, detail=result["message"])
    return result


@app.post("/index")
def index_documents(reset: bool = False) -> Dict[str, Any]:
    result = build_vector_db(reset=reset)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@app.delete("/index")
def reset_index(delete_files: bool = False) -> Dict[str, Any]:
    result = clear_vector_db(delete_files=delete_files)
    if not result["ok"]:
        raise HTTPException(status_code=500, detail=result["message"])
    return result


@app.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest) -> AskResponse:
    history = (
        [m.model_dump() for m in payload.chat_history]
        if payload.chat_history
        else None
    )
    result = ask_devmind(payload.query, chat_history=history)
    if result["error"] and result["mode"] == "Configuration Required":
        raise HTTPException(status_code=503, detail=result["error"])
    return AskResponse(**result)
