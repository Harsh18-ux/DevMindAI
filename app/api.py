"""FastAPI backend for DevMind AI."""

from __future__ import annotations

import os
import sys
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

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
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32000)
    mode: str | None = None


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(..., min_length=1, max_length=8000, description="User question for DevMind AI")
    chat_history: list[ChatMessage] | None = Field(default=None, max_length=100)


class Citation(BaseModel):
    source: str
    page: int = Field(ge=1)
    label: str
    relevance: float | None = None


class AskResponse(BaseModel):
    query: str
    standalone_query: str = ""
    mode: str
    needs_rag: bool
    answer: str
    sources: list[dict[str, Any]]
    citations: list[Citation] = Field(default_factory=list)
    retrieval_error: str | None = None
    error: str | None = None


@app.get("/health")
def health(live: bool = False) -> dict[str, Any]:
    stats = get_kb_stats()
    payload: dict[str, Any] = {
        "status": "ok" if not stats.get("error") else "degraded",
        "api_key_configured": is_api_key_configured(),
        "chat_model": GEMINI_CHAT_MODEL,
        "embedding_model": GEMINI_EMBEDDING_MODEL,
        "knowledge_base": stats,
    }
    if not payload["api_key_configured"]:
        payload["status"] = "degraded"
    if live:
        payload["live_validation"] = validate_api_key_live()
        if not payload["live_validation"]["ok"]:
            payload["status"] = "degraded"
    return payload


@app.get("/documents")
def list_documents() -> dict[str, Any]:
    return get_kb_stats()


@app.post("/upload")
def upload_document(
    file: Annotated[UploadFile, File()],
    overwrite: bool = False,
) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files (.pdf) are supported.")

    if file.size is not None and file.size > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded PDF exceeds maximum size limit.")
    content = file.file.read(MAX_UPLOAD_SIZE_BYTES + 1)
    if len(content) > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded PDF exceeds maximum size limit.")

    result = save_uploaded_pdf(file.filename, content, allow_overwrite=overwrite)
    if not result["ok"]:
        status_code = {"exists": 409, "storage_error": 500}.get(result.get("status"), 400)
        raise HTTPException(status_code=status_code, detail=result["message"])
    return result


@app.delete("/documents/{filename:path}")
def remove_document(filename: str) -> dict[str, Any]:
    result = delete_document(filename)
    if not result["ok"]:
        status_code = {"invalid": 400, "missing": 404}.get(result.get("status"), 500)
        raise HTTPException(status_code=status_code, detail=result["message"])
    return result


def _error_status(kind: str | None) -> int:
    return {
        "input": 400,
        "conflict": 409,
        "quota": 429,
        "configuration": 503,
        "permission_denied": 503,
        "invalid_key": 503,
        "model_not_found": 503,
        "timeout": 504,
        "network": 503,
    }.get(kind, 502)


@app.post("/index")
def index_documents(reset: bool = False) -> dict[str, Any]:
    result = build_vector_db(reset=reset)
    if not result["ok"]:
        raise HTTPException(status_code=_error_status(result.get("kind")), detail=result["message"])
    return result


@app.delete("/index")
def reset_index(delete_files: bool = False) -> dict[str, Any]:
    result = clear_vector_db(delete_files=delete_files)
    if not result["ok"]:
        raise HTTPException(status_code=500, detail=result["message"])
    return result


@app.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest) -> AskResponse:
    history = [m.model_dump() for m in payload.chat_history] if payload.chat_history else None
    result = ask_devmind(payload.query, chat_history=history)
    if result["error"]:
        raise HTTPException(status_code=_error_status(result.get("error_kind")), detail=result["error"])
    return AskResponse(**result)
