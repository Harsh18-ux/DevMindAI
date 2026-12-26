"""SQLite-backed user accounts and bearer session authentication for DevMind AI (v5.0.0).

Uses only Python standard library modules (`sqlite3`, `hashlib`, `hmac`, `secrets`):
- Passwords hashed with salted PBKDF2-HMAC-SHA256 (200,000 iterations)
- Opaque 32-byte URL-safe bearer tokens; only SHA-256 token hashes are stored
- Constant-time comparisons for password verification
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.config import PROJECT_ROOT

AUTH_DB_PATH = Path(os.getenv("DEVMIND_DB_PATH", str(PROJECT_ROOT / "data_store" / "devmind_users.sqlite3")))

_PBKDF2_ITERATIONS = 200_000
_SESSION_TTL_HOURS = 24 * 7  # 7 days
_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # SQLite's transaction context commits or rolls back but leaves the handle open.
    with closing(sqlite3.connect(str(db_path), timeout=15)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        yield conn


def init_db(db_path: Path | None = None) -> None:
    """Create account, session, and workspace tables if they do not exist."""
    db_path = db_path or AUTH_DB_PATH
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS workspaces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS workspace_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                mode TEXT,
                content TEXT NOT NULL,
                citations_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS workspace_bookmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id INTEGER NOT NULL,
                bookmark_id TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'Assistant',
                content TEXT NOT NULL,
                citations_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                UNIQUE (workspace_id, bookmark_id),
                FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
            );
            """
        )


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt_bytes = salt if salt is not None else os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt_bytes.hex()}${digest.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt_hex, expected_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt_bytes = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, iterations)
    return hmac.compare_digest(actual, expected)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _issue_session(conn: sqlite3.Connection, user_id: int) -> str:
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now = datetime.now(UTC)
    expires = now + timedelta(hours=_SESSION_TTL_HOURS)
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash, user_id, now.strftime("%Y-%m-%dT%H:%M:%SZ"), expires.strftime("%Y-%m-%dT%H:%M:%SZ")),
    )
    return raw_token


def register_user(
    username: str,
    password: str,
    display_name: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create a new user account, default workspace, and session token."""
    db_path = db_path or AUTH_DB_PATH
    init_db(db_path)
    clean_user = (username or "").strip().lower()
    if not _USERNAME_RE.match(clean_user):
        return {
            "ok": False,
            "kind": "input",
            "error": "Username must be 3–32 characters (lowercase letters, digits, '.', '_', '-').",
        }
    if not isinstance(password, str) or len(password) < 8:
        return {"ok": False, "kind": "input", "error": "Password must be at least 8 characters long."}
    if len(password) > 128:
        return {"ok": False, "kind": "input", "error": "Password must be 128 characters or fewer."}

    label = (display_name or "").strip()[:60] or clean_user
    pw_hash = _hash_password(password)
    now = _now_iso()

    try:
        with _connect(db_path) as conn:
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (clean_user, label, pw_hash, now),
            )
            user_id = int(cur.lastrowid)
            ws_cur = conn.execute(
                "INSERT INTO workspaces (owner_id, name, description, created_at) VALUES (?, ?, ?, ?)",
                (user_id, "Default Workspace", "Your private DevMind AI workspace.", now),
            )
            default_ws_id = int(ws_cur.lastrowid)
            token = _issue_session(conn, user_id)
    except sqlite3.IntegrityError:
        return {"ok": False, "kind": "conflict", "error": f"Username '{clean_user}' is already registered."}

    return {
        "ok": True,
        "token": token,
        "user": {
            "id": user_id,
            "username": clean_user,
            "display_name": label,
            "created_at": now,
        },
        "default_workspace": {
            "id": default_ws_id,
            "name": "Default Workspace",
            "description": "Your private DevMind AI workspace.",
            "created_at": now,
        },
        "error": None,
    }


def authenticate_user(
    username: str,
    password: str,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Authenticate an existing user and issue a fresh bearer token."""
    db_path = db_path or AUTH_DB_PATH
    init_db(db_path)
    clean_user = (username or "").strip().lower()
    if not clean_user or not password:
        return {"ok": False, "kind": "auth", "error": "Username and password are required."}

    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, display_name, password_hash, created_at FROM users WHERE username = ?",
            (clean_user,),
        ).fetchone()
        if not row or not _verify_password(password, row["password_hash"]):
            return {"ok": False, "kind": "auth", "error": "Invalid username or password."}
        token = _issue_session(conn, int(row["id"]))

    return {
        "ok": True,
        "token": token,
        "user": {
            "id": int(row["id"]),
            "username": row["username"],
            "display_name": row["display_name"],
            "created_at": row["created_at"],
        },
        "error": None,
    }


def get_user_by_token(token: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Resolve a bearer token to an active user dict, or None if invalid/expired."""
    clean = (token or "").strip()
    if not clean:
        return None
    db_path = db_path or AUTH_DB_PATH
    init_db(db_path)
    token_hash = _hash_token(clean)
    now = _now_iso()

    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.display_name, u.created_at, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] <= now:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None

    return {
        "id": int(row["id"]),
        "username": row["username"],
        "display_name": row["display_name"],
        "created_at": row["created_at"],
    }


def logout_token(token: str, db_path: Path | None = None) -> bool:
    """Revoke a session token. Returns True if an active session was removed."""
    clean = (token or "").strip()
    if not clean:
        return False
    db_path = db_path or AUTH_DB_PATH
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(clean),))
        return cur.rowcount > 0
