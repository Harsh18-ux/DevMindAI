"""Owner-scoped multi-user workspaces, chat history & bookmarks backed by SQLite (v5.0.0)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src import auth as _auth
from src.auth import _connect, init_db
from src.bookmarks import make_bookmark_id
from src.config import redact_secrets


def _db(db_path: Path | None) -> Path:
    return db_path if db_path is not None else _auth.AUTH_DB_PATH


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _owns_workspace(conn, user_id: int, workspace_id: int) -> bool:
    row = conn.execute(
        "SELECT id FROM workspaces WHERE id = ? AND owner_id = ?",
        (workspace_id, user_id),
    ).fetchone()
    return row is not None


def create_workspace(
    user_id: int,
    name: str,
    description: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create a new workspace owned strictly by `user_id`."""
    db_path = _db(db_path)
    init_db(db_path)
    clean_name = (name or "").strip()[:80]
    if not clean_name:
        return {"ok": False, "error": "Workspace name cannot be empty."}
    clean_desc = redact_secrets((description or "").strip()[:300])
    now = _now_iso()
    with _connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO workspaces (owner_id, name, description, created_at) VALUES (?, ?, ?, ?)",
            (user_id, clean_name, clean_desc, now),
        )
        ws_id = int(cur.lastrowid)
    return {
        "ok": True,
        "workspace": {
            "id": ws_id,
            "owner_id": user_id,
            "name": clean_name,
            "description": clean_desc,
            "created_at": now,
        },
        "error": None,
    }


def list_workspaces(user_id: int, db_path: Path | None = None) -> list[dict[str, Any]]:
    """List workspaces belonging ONLY to `user_id`."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT w.id, w.owner_id, w.name, w.description, w.created_at,
                   (SELECT COUNT(*) FROM workspace_messages m WHERE m.workspace_id = w.id) AS message_count,
                   (SELECT COUNT(*) FROM workspace_bookmarks b WHERE b.workspace_id = w.id) AS bookmark_count
            FROM workspaces w
            WHERE w.owner_id = ?
            ORDER BY w.id ASC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_workspace(
    user_id: int,
    workspace_id: int,
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    """Return a workspace ONLY if owned by `user_id`."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT id, owner_id, name, description, created_at FROM workspaces WHERE id = ? AND owner_id = ?",
            (workspace_id, user_id),
        ).fetchone()
    return dict(row) if row else None


def delete_workspace(
    user_id: int,
    workspace_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Delete a workspace ONLY if owned by `user_id`."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM workspaces WHERE id = ? AND owner_id = ?",
            (workspace_id, user_id),
        )
        if cur.rowcount == 0:
            return {"ok": False, "error": "Workspace not found or access denied."}
    return {"ok": True, "deleted_id": workspace_id, "error": None}


def append_workspace_message(
    user_id: int,
    workspace_id: int,
    role: str,
    content: str,
    mode: str | None = None,
    citations: list[dict[str, Any]] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Append a redacted chat message inside an owned workspace."""
    db_path = _db(db_path)
    init_db(db_path)
    clean_role = (role or "").strip().lower()
    if clean_role not in {"user", "assistant"}:
        return {"ok": False, "error": "Role must be 'user' or 'assistant'."}
    clean_content = redact_secrets((content or "").strip())
    if not clean_content:
        return {"ok": False, "error": "Message content cannot be empty."}

    now = _now_iso()
    cit_json = json.dumps(citations or [])
    with _connect(db_path) as conn:
        if not _owns_workspace(conn, user_id, workspace_id):
            return {"ok": False, "error": "Workspace not found or access denied."}
        cur = conn.execute(
            """
            INSERT INTO workspace_messages (workspace_id, role, mode, content, citations_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (workspace_id, clean_role, mode, clean_content, cit_json, now),
        )
        msg_id = int(cur.lastrowid)
    return {
        "ok": True,
        "message": {
            "id": msg_id,
            "workspace_id": workspace_id,
            "role": clean_role,
            "mode": mode,
            "content": clean_content,
            "citations": citations or [],
            "created_at": now,
        },
        "error": None,
    }


def get_workspace_messages(
    user_id: int,
    workspace_id: int,
    limit: int = 100,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Return ordered messages for an owned workspace."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        if not _owns_workspace(conn, user_id, workspace_id):
            return {"ok": False, "messages": [], "error": "Workspace not found or access denied."}
        rows = conn.execute(
            """
            SELECT id, role, mode, content, citations_json, created_at
            FROM workspace_messages
            WHERE workspace_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (workspace_id, max(1, min(limit, 500))),
        ).fetchall()
    messages = [
        {
            "id": int(r["id"]),
            "role": r["role"],
            "mode": r["mode"],
            "content": r["content"],
            "citations": json.loads(r["citations_json"] or "[]"),
            "created_at": r["created_at"],
        }
        for r in reversed(rows)
    ]
    return {"ok": True, "messages": messages, "error": None}


def clear_workspace_messages(
    user_id: int,
    workspace_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Clear all chat messages inside an owned workspace."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        if not _owns_workspace(conn, user_id, workspace_id):
            return {"ok": False, "error": "Workspace not found or access denied."}
        conn.execute("DELETE FROM workspace_messages WHERE workspace_id = ?", (workspace_id,))
    return {"ok": True, "error": None}


def add_workspace_bookmark(
    user_id: int,
    workspace_id: int,
    content: str,
    mode: str = "Assistant",
    citations: list[dict[str, Any]] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Save a deduplicated, redacted bookmark inside an owned workspace."""
    db_path = _db(db_path)
    init_db(db_path)
    clean_content = redact_secrets((content or "").strip())
    if not clean_content:
        return {"ok": False, "error": "Bookmark content cannot be empty."}
    bm_id = make_bookmark_id(clean_content)
    now = _now_iso()
    with _connect(db_path) as conn:
        if not _owns_workspace(conn, user_id, workspace_id):
            return {"ok": False, "error": "Workspace not found or access denied."}
        conn.execute(
            """
            INSERT OR IGNORE INTO workspace_bookmarks (workspace_id, bookmark_id, mode, content, citations_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (workspace_id, bm_id, redact_secrets(mode), clean_content, json.dumps(citations or []), now),
        )
    return {"ok": True, "bookmark_id": bm_id, "error": None}


def list_workspace_bookmarks(
    user_id: int,
    workspace_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """List saved bookmarks inside an owned workspace."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        if not _owns_workspace(conn, user_id, workspace_id):
            return {"ok": False, "bookmarks": [], "error": "Workspace not found or access denied."}
        rows = conn.execute(
            """
            SELECT bookmark_id, mode, content, citations_json, created_at
            FROM workspace_bookmarks
            WHERE workspace_id = ?
            ORDER BY id DESC
            """,
            (workspace_id,),
        ).fetchall()
    return {
        "ok": True,
        "bookmarks": [
            {
                "bookmark_id": r["bookmark_id"],
                "mode": r["mode"],
                "content": r["content"],
                "citations": json.loads(r["citations_json"] or "[]"),
                "created_at": r["created_at"],
            }
            for r in rows
        ],
        "error": None,
    }


def delete_workspace_bookmark(
    user_id: int,
    workspace_id: int,
    bookmark_id: str,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Delete a saved bookmark inside an owned workspace."""
    db_path = _db(db_path)
    init_db(db_path)
    with _connect(db_path) as conn:
        if not _owns_workspace(conn, user_id, workspace_id):
            return {"ok": False, "error": "Workspace not found or access denied."}
        cur = conn.execute(
            "DELETE FROM workspace_bookmarks WHERE workspace_id = ? AND bookmark_id = ?",
            (workspace_id, bookmark_id),
        )
        if cur.rowcount == 0:
            return {"ok": False, "error": "Bookmark not found."}
    return {"ok": True, "deleted_id": bookmark_id, "error": None}
