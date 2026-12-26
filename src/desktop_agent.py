"""Phase 1 DevMind AI Local Desktop Agent (Safe Read & See).

Capabilities (strictly read-only in Phase 1):
- Sandboxed file listing, reading, and text search inside an approved root directory
- Hard secret-file guardrails (blocks .env, secrets.toml, *.key, *.pem, credentials)
- Local Windows screen capture (PIL.ImageGrab) + Gemini Vision analysis
- Redacted JSONL audit logging to logs/desktop_agent.jsonl

Note: This module runs LOCALLY on the user's PC — it is separate from the
Streamlit Community Cloud web app, which cannot access a visitor's screen or files.
"""

from __future__ import annotations

import base64
import difflib
import io
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from src.agent import _extract_text, get_llm
from src.config import PROJECT_ROOT, classify_api_error, redact_secrets

LOGS_DIR = PROJECT_ROOT / "logs"
AUDIT_LOG_PATH = LOGS_DIR / "desktop_agent.jsonl"
BACKUPS_DIR = LOGS_DIR / "backups"
BACKUP_MANIFEST_PATH = BACKUPS_DIR / "manifest.jsonl"

_MAX_COMMAND_OUTPUT_CHARS = 8000

_BLOCKED_COMMAND_PATTERNS = [
    (re.compile(r"\bremove-item\b.*(-recurse|-r\b)", re.IGNORECASE), "Recursive file deletion is blocked."),
    (re.compile(r"\b(rm|del|erase|rmdir|rd)\s+.*(-rf|/s|/q)", re.IGNORECASE), "Destructive delete command is blocked."),
    (re.compile(r"\b(format-volume|clear-disk|initialize-disk|format\s+[a-z]:)", re.IGNORECASE), "Disk formatting command is blocked."),
    (re.compile(r"\b(stop-computer|restart-computer|shutdown)\b", re.IGNORECASE), "System shutdown/restart is blocked."),
    (re.compile(r"\b(reg\s+delete|remove-itemproperty\s+hklm:)", re.IGNORECASE), "Registry deletion is blocked."),
    (re.compile(r"\b(iex|invoke-expression)\b", re.IGNORECASE), "Dynamic code execution (Invoke-Expression) is blocked."),
    (re.compile(r"\bset-executionpolicy\b", re.IGNORECASE), "Changing execution policy is blocked."),
    (re.compile(r"\bgit\s+push\b.*(--force|-f\b)", re.IGNORECASE), "Force-pushing git history is blocked."),
    (re.compile(r"\b(net\s+user|new-localuser|add-localgroupmember)\b", re.IGNORECASE), "Account modification is blocked."),
    (re.compile(r"(\.env|secrets\.toml|\.pem|\.key|\.pfx|\.p12)\b", re.IGNORECASE), "Commands referencing secret files are blocked."),
]

_IGNORED_DIRS = {
    ".git",
    "venv",
    ".venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "chroma_db",
    "data_store",
    "logs",
    ".idea",
}

_SECRET_EXACT_NAMES = {
    ".env",
    "secrets.toml",
    "credentials.json",
    "service_account.json",
    "id_rsa",
    "id_ed25519",
}

_SECRET_SUFFIXES = {
    ".env",
    ".key",
    ".pem",
    ".pfx",
    ".p12",
    ".kdbx",
}

_TEXT_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".toml",
    ".yaml",
    ".yml",
    ".json",
    ".ini",
    ".cfg",
    ".ps1",
    ".sh",
    ".bat",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".css",
    ".html",
    ".sql",
    ".csv",
    ".gitignore",
    ".dockerignore",
    ".example",
}

_MAX_READ_BYTES = 512 * 1024  # 512 KB cap for safe reading/searching


def is_secret_path(path: Path) -> bool:
    """Return True if a file path appears to hold secrets, keys, or credentials."""
    name_low = path.name.lower()
    if name_low == ".env.example":
        return False
    if name_low == ".envrc" or (
        name_low.endswith(".json")
        and name_low.startswith(("credentials", "service_account", "service-account"))
    ):
        return True
    if name_low in _SECRET_EXACT_NAMES:
        return True
    if name_low.startswith(".env."):
        return True
    if name_low.startswith("id_rsa") or name_low.startswith("id_ed25519"):
        return True
    if path.suffix.lower() in _SECRET_SUFFIXES:
        return True
    return False


def _resolve_within_root(target: str | Path, root: Path) -> Path:
    """Resolve a path strictly inside `root`; raise ValueError on traversal."""
    root_resolved = root.resolve()
    raw = Path(target)
    candidate = (root_resolved / raw).resolve() if not raw.is_absolute() else raw.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(
            f"Access denied: '{target}' is outside approved root '{root_resolved}'."
        ) from exc
    return candidate


def _is_likely_text_file(path: Path) -> bool:
    if path.suffix.lower() in _TEXT_EXTENSIONS:
        return True
    if path.name.lower() in {"dockerfile", "makefile", "readme", "license"}:
        return True
    return False


def log_desktop_action(action: str, details: dict[str, Any]) -> None:
    """Append a redacted audit entry to logs/desktop_agent.jsonl."""
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        safe_details = json.loads(redact_secrets(json.dumps(details, default=str)))
        entry = {
            "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "action": action,
            "details": safe_details,
        }
        with AUDIT_LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except OSError:
        # Logging failures must never break read-only inspection.
        pass


def list_workspace_files(
    root: Path = PROJECT_ROOT,
    max_files: int = 120,
) -> dict[str, Any]:
    """List safe, non-secret files under the approved root directory."""
    root_resolved = root.resolve()
    if not root_resolved.exists():
        return {
            "ok": False,
            "root": str(root_resolved),
            "files": [],
            "error": "Root directory does not exist.",
        }

    files: list[str] = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d.lower() not in _IGNORED_DIRS and not (Path(dirpath) / d).is_junction()
        )
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            if is_secret_path(full) or full.is_symlink():
                continue
            rel = str(full.relative_to(root_resolved)).replace("\\", "/")
            files.append(rel)
            if len(files) >= max_files:
                truncated = True
                break
        if truncated:
            break

    log_desktop_action(
        "list_files", {"root": str(root_resolved), "count": len(files), "truncated": truncated}
    )
    return {
        "ok": True,
        "root": str(root_resolved),
        "files": files,
        "count": len(files),
        "truncated": truncated,
        "error": None,
    }


def read_workspace_file(
    rel_path: str,
    root: Path = PROJECT_ROOT,
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Safely read a UTF-8 text file inside the approved root directory."""
    try:
        resolved = _resolve_within_root(rel_path, root)
    except ValueError as exc:
        log_desktop_action("read_file_blocked", {"path": rel_path, "reason": "outside_root"})
        return {"ok": False, "path": rel_path, "content": "", "truncated": False, "error": str(exc)}

    if is_secret_path(resolved) or any(
        part.lower() in _IGNORED_DIRS for part in resolved.relative_to(root.resolve()).parts
    ):
        log_desktop_action("read_file_blocked", {"path": rel_path, "reason": "secret_file"})
        return {
            "ok": False,
            "path": rel_path,
            "content": "",
            "truncated": False,
            "error": f"Access denied: '{resolved.name}' is protected as a secret/credential file.",
        }

    if not resolved.exists() or not resolved.is_file():
        return {
            "ok": False,
            "path": rel_path,
            "content": "",
            "truncated": False,
            "error": "File not found.",
        }

    size = resolved.stat().st_size
    if size > _MAX_READ_BYTES:
        return {
            "ok": False,
            "path": rel_path,
            "content": "",
            "truncated": False,
            "error": f"File is too large ({size} bytes; Phase 1 limit is {_MAX_READ_BYTES} bytes).",
        }

    try:
        raw = resolved.read_bytes()
        if b"\x00" in raw[:1024]:
            return {
                "ok": False,
                "path": rel_path,
                "content": "",
                "truncated": False,
                "error": "Binary file reading is disabled in Phase 1.",
            }
        text = raw.decode("utf-8", errors="replace")
    except OSError as exc:
        return {"ok": False, "path": rel_path, "content": "", "truncated": False, "error": str(exc)}

    truncated = len(text) > max_chars
    snippet = redact_secrets(text)[:max_chars]
    display_path = str(resolved.relative_to(root.resolve())).replace("\\", "/")
    log_desktop_action(
        "read_file", {"path": display_path, "chars": len(snippet), "truncated": truncated}
    )
    return {
        "ok": True,
        "path": display_path,
        "content": snippet,
        "size_bytes": size,
        "truncated": truncated,
        "error": None,
    }


def search_workspace_text(
    query: str,
    root: Path = PROJECT_ROOT,
    max_matches: int = 30,
) -> dict[str, Any]:
    """Case-insensitive text search across safe text/code files inside `root`."""
    needle = (query or "").strip()
    if not needle:
        return {"ok": False, "query": "", "matches": [], "error": "Search query cannot be empty."}

    needle_low = needle.lower()
    root_resolved = root.resolve()
    matches: list[dict[str, Any]] = []
    truncated = False

    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d.lower() not in _IGNORED_DIRS and not (Path(dirpath) / d).is_junction()
        )
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            if full.is_symlink() or is_secret_path(full) or not _is_likely_text_file(full):
                continue
            try:
                if full.stat().st_size > _MAX_READ_BYTES:
                    continue
                lines = full.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            rel = str(full.relative_to(root_resolved)).replace("\\", "/")
            for line_no, line in enumerate(lines, start=1):
                if needle_low in line.lower():
                    matches.append(
                        {
                            "path": rel,
                            "line": line_no,
                            "text": redact_secrets(line.strip())[:220],
                        }
                    )
                    if len(matches) >= max_matches:
                        truncated = True
                        break
            if truncated:
                break
        if truncated:
            break

    log_desktop_action("search_text", {"query": needle, "matches": len(matches), "truncated": truncated})
    return {
        "ok": True,
        "query": needle,
        "matches": matches,
        "count": len(matches),
        "truncated": truncated,
        "error": None,
    }


def capture_screen(
    save_path: Path | None = None,
    max_width: int = 1280,
) -> dict[str, Any]:
    """Capture the current desktop screen as resized PNG bytes using Pillow."""
    try:
        from PIL import Image, ImageGrab

        img = ImageGrab.grab()
        orig_w, orig_h = img.size
        if orig_w > max_width:
            scale = max_width / float(orig_w)
            new_size = (max_width, max(1, int(orig_h * scale)))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        png_bytes = buf.getvalue()

        saved_to: str | None = None
        if save_path is not None:
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_bytes(png_bytes)
            saved_to = str(save_path)

        log_desktop_action(
            "capture_screen",
            {
                "width": img.size[0],
                "height": img.size[1],
                "bytes": len(png_bytes),
                "saved": bool(saved_to),
            },
        )
        return {
            "ok": True,
            "png_bytes": png_bytes,
            "width": img.size[0],
            "height": img.size[1],
            "original_size": (orig_w, orig_h),
            "saved_path": saved_to,
            "error": None,
        }
    except Exception as exc:
        err = redact_secrets(str(exc)) or type(exc).__name__
        log_desktop_action("capture_screen_error", {"error": err})
        return {
            "ok": False,
            "png_bytes": b"",
            "width": 0,
            "height": 0,
            "original_size": (0, 0),
            "saved_path": None,
            "error": f"Screen capture failed: {err}",
        }


def build_vision_message(question: str, png_bytes: bytes) -> HumanMessage:
    """Build a multimodal LangChain HumanMessage containing text + base64 PNG."""
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return HumanMessage(
        content=[
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ]
    )


def analyze_screen(
    question: str = "Describe what is currently on my screen and highlight any visible errors or helpful next steps.",
    save_screenshot: bool = False,
    png_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Capture (or accept) a screenshot and analyze it with Gemini Vision."""
    width = 0
    height = 0
    saved_path: str | None = None

    if png_bytes is None:
        save_target = (
            LOGS_DIR / f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            if save_screenshot
            else None
        )
        cap = capture_screen(save_path=save_target)
        if not cap["ok"]:
            return {
                "ok": False,
                "answer": "",
                "width": 0,
                "height": 0,
                "saved_path": None,
                "error": cap["error"],
            }
        png_bytes = cap["png_bytes"]
        width = cap["width"]
        height = cap["height"]
        saved_path = cap["saved_path"]

    try:
        llm = get_llm()
        sys_msg = SystemMessage(
            content=(
                "You are DevMind AI Phase 1 Desktop Assistant (read-only mode). "
                "Analyze the user's screenshot accurately, identify any visible errors, "
                "UI states, or code, and suggest concrete next steps. Never claim to have "
                "clicked, typed, or edited files — you are currently in safe read/see mode."
            )
        )
        response = llm.invoke([sys_msg, build_vision_message(question, png_bytes)])
        answer = _extract_text(response.content)
        log_desktop_action("analyze_screen", {"question": question[:120], "answer_chars": len(answer)})
        return {
            "ok": True,
            "answer": answer,
            "width": width,
            "height": height,
            "saved_path": saved_path,
            "error": None,
        }
    except Exception as exc:
        classified = classify_api_error(exc)
        log_desktop_action(
            "analyze_screen_error", {"kind": classified["kind"], "error": classified["message"]}
        )
        return {
            "ok": False,
            "answer": "",
            "width": width,
            "height": height,
            "saved_path": saved_path,
            "error": classified["message"],
        }


def preview_file_write(
    rel_path: str,
    new_content: str,
    root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Validate target path and generate a unified diff preview without modifying disk."""
    try:
        resolved = _resolve_within_root(rel_path, root)
    except ValueError as exc:
        log_desktop_action("write_preview_blocked", {"path": rel_path, "reason": "outside_root"})
        return {"ok": False, "path": rel_path, "diff": "", "existed": False, "error": str(exc)}

    rel_parts = resolved.relative_to(root.resolve()).parts
    if is_secret_path(resolved) or any(part.lower() in _IGNORED_DIRS for part in rel_parts):
        log_desktop_action("write_preview_blocked", {"path": rel_path, "reason": "protected_path"})
        return {
            "ok": False,
            "path": rel_path,
            "diff": "",
            "existed": False,
            "error": f"Access denied: '{resolved.name}' is protected (secret or ignored directory).",
        }
    if resolved.exists() and resolved.is_symlink():
        return {
            "ok": False,
            "path": rel_path,
            "diff": "",
            "existed": True,
            "error": "Editing symlinks is disabled.",
        }

    encoded = new_content.encode("utf-8")
    if len(encoded) > _MAX_READ_BYTES:
        return {
            "ok": False,
            "path": rel_path,
            "diff": "",
            "existed": False,
            "error": f"New content is too large ({len(encoded)} bytes; limit is {_MAX_READ_BYTES} bytes).",
        }

    existed = resolved.exists()
    old_text = ""
    if existed:
        if not resolved.is_file():
            return {"ok": False, "path": rel_path, "diff": "", "existed": False, "error": "Target is not a file."}
        raw = resolved.read_bytes()
        if b"\x00" in raw[:1024]:
            return {
                "ok": False,
                "path": rel_path,
                "diff": "",
                "existed": True,
                "error": "Editing binary files is disabled.",
            }
        old_text = raw.decode("utf-8", errors="replace")

    display_path = str(resolved.relative_to(root.resolve())).replace("\\", "/")
    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_content.splitlines(keepends=True),
            fromfile=f"a/{display_path}",
            tofile=f"b/{display_path}",
        )
    )
    diff_text = "".join(diff_lines)
    return {
        "ok": True,
        "path": display_path,
        "existed": existed,
        "changed": bool(diff_text),
        "diff": diff_text or "(no changes)",
        "error": None,
    }


def apply_file_write(
    rel_path: str,
    new_content: str,
    approved: bool = False,
    root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Write a safe text file ONLY after explicit user approval, creating an undo backup."""
    preview = preview_file_write(rel_path, new_content, root=root)
    if not preview["ok"]:
        return {"ok": False, "path": rel_path, "backup_id": None, "diff": "", "error": preview["error"]}

    if not approved:
        log_desktop_action("write_denied", {"path": preview["path"], "reason": "not_approved"})
        return {
            "ok": False,
            "path": preview["path"],
            "backup_id": None,
            "diff": preview["diff"],
            "error": "Write cancelled: explicit user approval (approved=True) is required.",
        }

    resolved = _resolve_within_root(preview["path"], root)
    existed = preview["existed"]
    backup_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")
    backup_file: Path | None = None

    try:
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        if existed:
            backup_file = BACKUPS_DIR / f"{backup_id}.bak"
            backup_file.write_bytes(resolved.read_bytes())

        resolved.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = resolved.with_suffix(resolved.suffix + ".devmind.tmp")
        tmp_path.write_text(new_content, encoding="utf-8")
        os.replace(tmp_path, resolved)

        record = {
            "backup_id": backup_id,
            "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "path": preview["path"],
            "root": str(root.resolve()),
            "existed": existed,
            "backup_file": str(backup_file) if backup_file else None,
        }
        with BACKUP_MANIFEST_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

        log_desktop_action("write_file", {"path": preview["path"], "backup_id": backup_id, "existed": existed})
        return {"ok": True, "path": preview["path"], "backup_id": backup_id, "diff": preview["diff"], "error": None}
    except OSError as exc:
        err = redact_secrets(str(exc))
        log_desktop_action("write_file_error", {"path": preview["path"], "error": err})
        return {"ok": False, "path": preview["path"], "backup_id": None, "diff": preview["diff"], "error": err}


def list_backups(limit: int = 10) -> list[dict[str, Any]]:
    """Return the most recent file-edit backups (newest first)."""
    if not BACKUP_MANIFEST_PATH.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in BACKUP_MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(records[-limit:]))


def undo_last_edit(
    approved: bool = False,
    root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Restore the most recent file edit from backup after explicit user approval."""
    backups = list_backups(limit=1)
    if not backups:
        return {"ok": False, "path": "", "backup_id": None, "error": "No backups available to undo."}

    latest = backups[0]
    rel_path = latest["path"]
    backup_id = latest["backup_id"]
    if not approved:
        return {
            "ok": False,
            "path": rel_path,
            "backup_id": backup_id,
            "error": "Undo cancelled: explicit user approval (approved=True) is required.",
        }

    try:
        resolved = _resolve_within_root(rel_path, root)
        rel_parts = resolved.relative_to(root.resolve()).parts
        if is_secret_path(resolved) or any(part.lower() in _IGNORED_DIRS for part in rel_parts):
            return {"ok": False, "path": rel_path, "backup_id": backup_id, "error": "Target path is protected."}

        if latest.get("existed"):
            bak_path = Path(latest["backup_file"])
            if not bak_path.exists():
                return {"ok": False, "path": rel_path, "backup_id": backup_id, "error": "Backup snapshot missing."}
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_bytes(bak_path.read_bytes())
            action = "restored"
        else:
            if resolved.exists():
                resolved.unlink()
            action = "removed_new_file"

        remaining = [
            line
            for line in BACKUP_MANIFEST_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip() and f'"{backup_id}"' not in line
        ]
        BACKUP_MANIFEST_PATH.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")

        log_desktop_action("undo_edit", {"path": rel_path, "backup_id": backup_id, "action": action})
        return {"ok": True, "path": rel_path, "backup_id": backup_id, "action": action, "error": None}
    except Exception as exc:
        return {"ok": False, "path": rel_path, "backup_id": backup_id, "error": redact_secrets(str(exc))}


def preview_command(command: str) -> dict[str, Any]:
    """Check whether a shell command is safe to propose for user confirmation."""
    clean = (command or "").strip()
    if not clean:
        return {"ok": False, "command": "", "blocked": True, "reason": "Command cannot be empty."}

    for pattern, reason in _BLOCKED_COMMAND_PATTERNS:
        if pattern.search(clean):
            return {"ok": False, "command": clean, "blocked": True, "reason": reason}

    return {"ok": True, "command": clean, "blocked": False, "reason": None}


def run_confirmed_command(
    command: str,
    approved: bool = False,
    root: Path = PROJECT_ROOT,
    timeout: int = 30,
) -> dict[str, Any]:
    """Execute a PowerShell command ONLY after blocklist check and user approval."""
    check = preview_command(command)
    if check["blocked"]:
        log_desktop_action("command_blocked", {"command": redact_secrets(command), "reason": check["reason"]})
        return {
            "ok": False,
            "command": check["command"],
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "error": f"Blocked for safety: {check['reason']}",
        }

    if not approved:
        log_desktop_action("command_denied", {"command": redact_secrets(check["command"]), "reason": "not_approved"})
        return {
            "ok": False,
            "command": check["command"],
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "error": "Command cancelled: explicit user approval (approved=True) is required.",
        }

    shell_exe = "powershell" if os.name == "nt" else "pwsh"
    try:
        proc = subprocess.run(
            [shell_exe, "-NoProfile", "-Command", check["command"]],
            cwd=str(root.resolve()),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        stdout = redact_secrets(proc.stdout)[:_MAX_COMMAND_OUTPUT_CHARS]
        stderr = redact_secrets(proc.stderr)[:_MAX_COMMAND_OUTPUT_CHARS]
        log_desktop_action("run_command", {"command": redact_secrets(check["command"]), "returncode": proc.returncode})
        return {
            "ok": proc.returncode == 0,
            "command": check["command"],
            "returncode": proc.returncode,
            "stdout": stdout,
            "stderr": stderr,
            "error": None if proc.returncode == 0 else f"Command exited with code {proc.returncode}.",
        }
    except subprocess.TimeoutExpired:
        log_desktop_action("command_timeout", {"command": redact_secrets(check["command"]), "timeout": timeout})
        return {
            "ok": False,
            "command": check["command"],
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "error": f"Command timed out after {timeout} seconds.",
        }
    except OSError as exc:
        return {
            "ok": False,
            "command": check["command"],
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "error": redact_secrets(str(exc)),
        }


def run_cli(root: Path = PROJECT_ROOT) -> int:
    """Interactive Phase 2 human-in-the-loop desktop assistant CLI."""
    print("==================================================================")
    print("  DevMind AI — Local Desktop Agent (Phase 3: Planner & Actions)")
    print("==================================================================")
    print(f"Approved root: {root.resolve()}")
    print("Commands:")
    print("  /files              List safe project files")
    print("  /read <path>        Read a safe text file inside root")
    print("  /search <text>      Search text inside safe project files")
    print("  /screen <question>  Capture screen & analyze via Gemini Vision")
    print("  /plan <goal>        Run multi-step LangGraph planner (safe read + approvals)")
    print("  /playbooks          List reusable task playbooks")
    print("  /run-playbook <nm>  Execute a saved playbook (safe read + approval queue)")
    print("  /gui                Check optional PyAutoGUI automation status")
    print("  /write <path>       Propose a file edit with diff preview + Y/n approval")
    print("  /backups            List recent file-edit undo backups")
    print("  /undo               Undo the latest file edit (with Y/n approval)")
    print("  /run <command>      Run a PowerShell command (blocklist + Y/n approval)")
    print("  /help               Show commands")
    print("  /exit               Quit")
    print("Safety: Secrets are blocked, diffs are previewed, actions need Y/n approval.")
    print()

    while True:
        try:
            raw = input("devmind> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting DevMind Desktop Agent.")
            return 0

        if not raw:
            continue
        if raw.lower() in {"/exit", "/quit", "exit", "quit"}:
            print("Goodbye!")
            return 0
        if raw.lower() == "/help":
            print("Use /files, /read, /search, /screen, /write, /backups, /undo, /run, or ask any question.")
            continue
        if raw.lower() == "/files":
            res = list_workspace_files(root=root)
            if not res["ok"]:
                print(f"[Error] {res['error']}")
            else:
                for f in res["files"]:
                    print(f"  {f}")
                print(f"({res['count']} files shown{', truncated' if res['truncated'] else ''})")
            continue
        if raw.lower().startswith("/read "):
            target = raw[6:].strip()
            res = read_workspace_file(target, root=root)
            if not res["ok"]:
                print(f"[Blocked/Error] {res['error']}")
            else:
                print(f"--- {res['path']} ({res['size_bytes']} bytes) ---")
                print(res["content"])
                if res["truncated"]:
                    print("... [truncated]")
            continue
        if raw.lower().startswith("/search "):
            needle = raw[8:].strip()
            res = search_workspace_text(needle, root=root)
            if not res["ok"]:
                print(f"[Error] {res['error']}")
            elif not res["matches"]:
                print("No matches found.")
            else:
                for m in res["matches"]:
                    print(f"  {m['path']}:{m['line']}: {m['text']}")
            continue
        if raw.lower().startswith("/screen"):
            question = raw[7:].strip() or "Describe what is currently on my screen and note any errors."
            print("Capturing screen & analyzing with Gemini Vision...")
            res = analyze_screen(question=question)
            if not res["ok"]:
                print(f"[Error] {res['error']}")
            else:
                print(f"\n[{res['width']}x{res['height']}]\n{res['answer']}\n")
            continue
        if raw.lower().startswith("/write "):
            target = raw[7:].strip()
            print(f"Enter new content for '{target}'. Type a single line 'EOF' to finish:")
            lines: list[str] = []
            while True:
                try:
                    line = input()
                except (EOFError, KeyboardInterrupt):
                    print("\nWrite cancelled.")
                    lines = []
                    break
                if line == "EOF":
                    break
                lines.append(line + "\n")
            new_content = "".join(lines)
            prev = preview_file_write(target, new_content, root=root)
            if not prev["ok"]:
                print(f"[Blocked/Error] {prev['error']}")
                continue
            print(f"\n--- Diff Preview ({prev['path']}) ---\n{prev['diff']}")
            confirm = input("Apply this change? [y/N]: ").strip().lower()
            out = apply_file_write(target, new_content, approved=(confirm == "y"), root=root)
            if out["ok"]:
                print(f"Saved '{out['path']}' (backup ID: {out['backup_id']}).")
            else:
                print(f"[Not applied] {out['error']}")
            continue
        if raw.lower() == "/backups":
            backups = list_backups(limit=10)
            if not backups:
                print("No backups recorded yet.")
            else:
                for b in backups:
                    kind = "modified" if b.get("existed") else "created"
                    print(f"  {b['backup_id']} · {b['path']} ({kind})")
            continue
        if raw.lower() == "/undo":
            backups = list_backups(limit=1)
            if not backups:
                print("No backups available to undo.")
                continue
            latest = backups[0]
            confirm = input(f"Undo edit to '{latest['path']}' (backup {latest['backup_id']})? [y/N]: ").strip().lower()
            out = undo_last_edit(approved=(confirm == "y"), root=root)
            if out["ok"]:
                print(f"Undid edit to '{out['path']}' ({out['action']}).")
            else:
                print(f"[Cancelled/Error] {out['error']}")
            continue
        if raw.lower().startswith("/run "):
            cmd = raw[5:].strip()
            check = preview_command(cmd)
            if check["blocked"]:
                print(f"[Blocked] {check['reason']}")
                continue
            print(f"\nProposed command in '{root.resolve()}':\n  {check['command']}")
            confirm = input("Execute this command? [y/N]: ").strip().lower()
            out = run_confirmed_command(cmd, approved=(confirm == "y"), root=root)
            if out["error"]:
                print(f"[Error] {out['error']}")
            if out["stdout"]:
                print(out["stdout"])
            if out["stderr"]:
                print(f"[stderr]\n{out['stderr']}")
            continue
        if raw.lower().startswith("/plan "):
            from src.planner import run_plan

            goal = raw[6:].strip()
            print(f"Planning & running safe steps for: {goal}")
            plan_res = run_plan(goal, root=root)
            if not plan_res["ok"]:
                print(f"[Error] {plan_res['error']}")
                continue
            for r in plan_res["results"]:
                print(f"  Step {r['step']} [{r['tool']}] -> {r['status']}")
            print(f"\nSummary:\n{plan_res['summary']}\n")
            if plan_res["pending_approvals"]:
                print("Pending actions awaiting your manual approval:")
                for item in plan_res["pending_approvals"]:
                    print(f"  - Step {item['step']}: {item['tool']} ({item['arg']})")
            continue
        if raw.lower() == "/playbooks":
            from src.playbooks import list_playbooks

            for pb in list_playbooks():
                print(f"  {pb['name']} — {pb.get('description', '')} ({len(pb.get('steps', []))} steps)")
            continue
        if raw.lower().startswith("/run-playbook "):
            from src.planner import run_playbook

            pb_name = raw[14:].strip()
            print(f"Running playbook '{pb_name}' (mutating steps queued for approval)...")
            res = run_playbook(pb_name, root=root)
            if not res["ok"]:
                print(f"[Error] {res['error']}")
                continue
            for r in res["results"]:
                print(f"  Step {r['step']} [{r['tool']}] -> {r['status']}")
            print(f"\nSummary:\n{res['summary']}\n")
            if res["pending_approvals"]:
                print("Pending actions awaiting manual approval:")
                for item in res["pending_approvals"]:
                    print(f"  - Step {item['step']}: {item['tool']} ({item['arg']})")
            continue
        if raw.lower() == "/gui":
            from src.gui_actions import get_gui_status

            gst = get_gui_status()
            if gst["available"]:
                print(f"GUI ready: screen={gst['screen_size']}, failsafe={gst['failsafe']}")
            else:
                print(f"GUI unavailable: {gst['error']}")
            continue

        # Plain engineering question
        try:
            llm = get_llm()
            reply = llm.invoke([HumanMessage(content=raw)])
            print(f"\n{_extract_text(reply.content)}\n")
        except Exception as exc:
            print(f"[Error] {classify_api_error(exc)['message']}")


if __name__ == "__main__":
    target_root = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT
    raise SystemExit(run_cli(root=target_root))
