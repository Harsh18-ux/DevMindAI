"""FastAPI backend for DevMind AI."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.agent import MAX_AUDIO_BYTES, ask_devmind, stream_devmind, transcribe_audio_bytes
from src.config import (
    GEMINI_CHAT_MODEL,
    GEMINI_EMBEDDING_MODEL,
    MAX_UPLOAD_SIZE_BYTES,
    _read_int_env,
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
    description="Generative AI + LangGraph Agentic Routing + Hybrid RRF RAG + SSE Streaming + Multi-User Workspaces",
    version="6.0.0",
)

_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if _FRONTEND_DIR.exists():
    app.mount("/web", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="web")

RATE_LIMIT_PER_MIN = _read_int_env("API_RATE_LIMIT_PER_MIN", 60)
_RATE_WINDOW_SEC = 60.0
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_rate_lock = threading.Lock()


def reset_rate_limiter() -> None:
    """Clear in-memory rate-limit counters (used in tests)."""
    with _rate_lock:
        _rate_buckets.clear()


@app.middleware("http")
async def request_context_and_rate_limit(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid4().hex
    started = time.perf_counter()

    if request.url.path != "/health":
        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with _rate_lock:
            bucket = _rate_buckets[client_ip]
            while bucket and now - bucket[0] > _RATE_WINDOW_SEC:
                bucket.popleft()
            if len(bucket) >= RATE_LIMIT_PER_MIN:
                retry_after = max(1, int(_RATE_WINDOW_SEC - (now - bucket[0])))
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Please wait before retrying."},
                    headers={
                        "X-Request-ID": request_id,
                        "Retry-After": str(retry_after),
                    },
                )
            bucket.append(now)

    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
    return response


class PlaybookStep(BaseModel):
    tool: str = Field(..., min_length=1, max_length=64)
    arg: str = Field(default="", max_length=1000)


class PlaybookRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(..., min_length=2, max_length=60)
    description: str = Field(default="", max_length=500)
    steps: list[PlaybookStep] = Field(..., min_length=1, max_length=10)
    tags: list[str] = Field(default_factory=list, max_length=10)


class PlanRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    goal: str = Field(..., min_length=1, max_length=1000)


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


@app.post("/ask/stream")
def ask_stream(payload: AskRequest):
    """Server-Sent Events endpoint yielding status, token, and done events."""
    history = [m.model_dump() for m in payload.chat_history] if payload.chat_history else None

    def _event_gen():
        for evt in stream_devmind(payload.query, chat_history=history):
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"

    return StreamingResponse(_event_gen(), media_type="text/event-stream")


_ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".flac"}


@app.post("/transcribe")
def transcribe(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Audio filename is required.")
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in _ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported audio type '{ext}'. Allowed: {', '.join(sorted(_ALLOWED_AUDIO_EXTENSIONS))}.",
        )
    content = file.file.read(MAX_AUDIO_BYTES + 1)
    if len(content) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded audio exceeds maximum size limit.")
    mime_type = file.content_type or f"audio/{ext.lstrip('.')}"
    result = transcribe_audio_bytes(content, mime_type=mime_type)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/playbooks")
def api_list_playbooks() -> dict[str, Any]:
    from src.playbooks import list_playbooks

    items = list_playbooks()
    return {"count": len(items), "playbooks": items}


@app.post("/playbooks")
def api_save_playbook(payload: PlaybookRequest) -> dict[str, Any]:
    from src.playbooks import save_playbook

    res = save_playbook(
        name=payload.name,
        description=payload.description,
        steps=[s.model_dump() for s in payload.steps],
        tags=payload.tags,
    )
    if not res["ok"]:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


@app.delete("/playbooks/{name}")
def api_delete_playbook(name: str) -> dict[str, Any]:
    from src.playbooks import delete_playbook

    res = delete_playbook(name)
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.get("/prompts")
def api_list_prompts(category: str | None = None) -> dict[str, Any]:
    from src.prompts import list_prompt_templates

    items = list_prompt_templates(category=category)
    return {"count": len(items), "prompts": items}


@app.post("/plan")
def api_run_plan(payload: PlanRequest) -> dict[str, Any]:
    """Run read-only planning steps; mutating actions are always queued for approval."""
    from src.planner import run_plan

    res = run_plan(payload.goal, allow_desktop=False)
    if not res["ok"]:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


# ---------------------------------------------------------------------------
# Accounts & Multi-User Isolated Workspaces (v5.0.0)
# ---------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=60)


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    username: str = Field(..., min_length=1, max_length=32)
    password: str = Field(..., min_length=1, max_length=128)


class WorkspaceRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)


class WorkspaceAskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(..., min_length=1, max_length=8000)


class WorkspaceBookmarkRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=32000)
    mode: str = Field(default="Assistant", max_length=64)
    citations: list[dict[str, Any]] = Field(default_factory=list)


def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def _require_user(authorization: Annotated[str | None, Header()] = None) -> dict[str, Any]:
    from src.auth import get_user_by_token

    token = _extract_bearer(authorization)
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


@app.post("/auth/register")
def api_register(payload: RegisterRequest) -> dict[str, Any]:
    from src.auth import register_user

    res = register_user(payload.username, payload.password, payload.display_name)
    if not res["ok"]:
        code = 409 if res.get("kind") == "conflict" else 400
        raise HTTPException(status_code=code, detail=res["error"])
    return res


@app.post("/auth/login")
def api_login(payload: LoginRequest) -> dict[str, Any]:
    from src.auth import authenticate_user

    res = authenticate_user(payload.username, payload.password)
    if not res["ok"]:
        raise HTTPException(status_code=401, detail=res["error"])
    return res


@app.get("/auth/me")
def api_me(user: Annotated[dict[str, Any], Depends(_require_user)]) -> dict[str, Any]:
    return {"user": user}


@app.post("/auth/logout")
def api_logout(authorization: Annotated[str | None, Header()] = None) -> dict[str, Any]:
    from src.auth import logout_token

    token = _extract_bearer(authorization)
    revoked = logout_token(token)
    return {"ok": True, "revoked": revoked}


@app.get("/workspaces")
def api_list_workspaces(user: Annotated[dict[str, Any], Depends(_require_user)]) -> dict[str, Any]:
    from src.workspaces import list_workspaces

    items = list_workspaces(user["id"])
    return {"count": len(items), "workspaces": items}


@app.post("/workspaces")
def api_create_workspace(
    payload: WorkspaceRequest,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.workspaces import create_workspace

    res = create_workspace(user["id"], payload.name, payload.description)
    if not res["ok"]:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


@app.delete("/workspaces/{workspace_id}")
def api_delete_workspace(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.rag import workspace_scope
    from src.workspaces import delete_workspace

    _verify_workspace_owner(user["id"], workspace_id)
    with workspace_scope(workspace_id):
        cleared = clear_vector_db(delete_files=True)
        if not cleared["ok"]:
            raise HTTPException(status_code=500, detail=cleared["message"])
        res = delete_workspace(user["id"], workspace_id)
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.get("/workspaces/{workspace_id}/messages")
def api_get_workspace_messages(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.workspaces import get_workspace_messages

    res = get_workspace_messages(user["id"], workspace_id)
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.delete("/workspaces/{workspace_id}/messages")
def api_clear_workspace_messages(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.workspaces import clear_workspace_messages

    res = clear_workspace_messages(user["id"], workspace_id)
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.post("/workspaces/{workspace_id}/ask", response_model=AskResponse)
def api_workspace_ask(
    workspace_id: int,
    payload: WorkspaceAskRequest,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> AskResponse:
    from src.rag import workspace_scope
    from src.workspaces import append_workspace_message, get_workspace_messages

    hist_res = get_workspace_messages(user["id"], workspace_id, limit=30)
    if not hist_res["ok"]:
        raise HTTPException(status_code=404, detail=hist_res["error"])

    history = [
        {"role": m["role"], "content": m["content"], "mode": m.get("mode")}
        for m in hist_res["messages"]
    ]
    with workspace_scope(workspace_id):
        result = ask_devmind(payload.query, chat_history=history)
    if result["error"]:
        raise HTTPException(status_code=_error_status(result.get("error_kind")), detail=result["error"])

    append_workspace_message(user["id"], workspace_id, "user", payload.query)
    append_workspace_message(
        user["id"],
        workspace_id,
        "assistant",
        result["answer"],
        mode=result.get("mode"),
        citations=result.get("citations") or [],
    )
    return AskResponse(**result)


@app.get("/workspaces/{workspace_id}/bookmarks")
def api_list_workspace_bookmarks(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.workspaces import list_workspace_bookmarks

    res = list_workspace_bookmarks(user["id"], workspace_id)
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.post("/workspaces/{workspace_id}/bookmarks")
def api_add_workspace_bookmark(
    workspace_id: int,
    payload: WorkspaceBookmarkRequest,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.workspaces import add_workspace_bookmark

    res = add_workspace_bookmark(
        user["id"],
        workspace_id,
        payload.content,
        mode=payload.mode,
        citations=payload.citations,
    )
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.delete("/workspaces/{workspace_id}/bookmarks/{bookmark_id}")
def api_delete_workspace_bookmark(
    workspace_id: int,
    bookmark_id: str,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.workspaces import delete_workspace_bookmark

    res = delete_workspace_bookmark(user["id"], workspace_id, bookmark_id)
    if not res["ok"]:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


def _verify_workspace_owner(user_id: int, workspace_id: int) -> None:
    from src.workspaces import get_workspace

    if get_workspace(user_id, workspace_id) is None:
        raise HTTPException(status_code=404, detail="Workspace not found or access denied.")


@app.get("/workspaces/{workspace_id}/documents")
def api_workspace_documents(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.rag import workspace_scope

    _verify_workspace_owner(user["id"], workspace_id)
    with workspace_scope(workspace_id):
        return get_kb_stats()


@app.post("/workspaces/{workspace_id}/upload")
def api_workspace_upload(
    workspace_id: int,
    file: Annotated[UploadFile, File()],
    user: Annotated[dict[str, Any], Depends(_require_user)],
    overwrite: bool = False,
) -> dict[str, Any]:
    from src.rag import workspace_scope

    _verify_workspace_owner(user["id"], workspace_id)
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files (.pdf) are supported.")
    content = file.file.read(MAX_UPLOAD_SIZE_BYTES + 1)
    if len(content) > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded PDF exceeds maximum size limit.")
    with workspace_scope(workspace_id):
        res = save_uploaded_pdf(file.filename, content, allow_overwrite=overwrite)
    if not res["ok"]:
        code = {"exists": 409, "storage_error": 500}.get(res.get("status"), 400)
        raise HTTPException(status_code=code, detail=res["message"])
    return res


@app.delete("/workspaces/{workspace_id}/documents/{filename:path}")
def api_workspace_delete_doc(
    workspace_id: int,
    filename: str,
    user: Annotated[dict[str, Any], Depends(_require_user)],
) -> dict[str, Any]:
    from src.rag import workspace_scope

    _verify_workspace_owner(user["id"], workspace_id)
    with workspace_scope(workspace_id):
        res = delete_document(filename)
    if not res["ok"]:
        code = {"invalid": 400, "missing": 404}.get(res.get("status"), 500)
        raise HTTPException(status_code=code, detail=res["message"])
    return res


@app.post("/workspaces/{workspace_id}/index")
def api_workspace_index(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
    reset: bool = False,
) -> dict[str, Any]:
    from src.rag import workspace_scope

    _verify_workspace_owner(user["id"], workspace_id)
    with workspace_scope(workspace_id):
        res = build_vector_db(reset=reset)
    if not res["ok"]:
        raise HTTPException(status_code=_error_status(res.get("kind")), detail=res["message"])
    return res


@app.delete("/workspaces/{workspace_id}/index")
def api_workspace_clear_index(
    workspace_id: int,
    user: Annotated[dict[str, Any], Depends(_require_user)],
    delete_files: bool = False,
) -> dict[str, Any]:
    from src.rag import workspace_scope

    _verify_workspace_owner(user["id"], workspace_id)
    with workspace_scope(workspace_id):
        res = clear_vector_db(delete_files=delete_files)
    if not res["ok"]:
        raise HTTPException(status_code=500, detail=res["message"])
    return res
