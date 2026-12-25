"""Persistent reusable task playbooks for DevMind AI (Phase 3)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import PROJECT_ROOT, redact_secrets

PLAYBOOKS_PATH = PROJECT_ROOT / "logs" / "playbooks.json"

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,60}$")

DEFAULT_PLAYBOOKS: list[dict[str, Any]] = [
    {
        "name": "debug_python_error",
        "description": "Inspect the current screen error, locate matching source lines, and suggest a fix.",
        "tags": ["debugging", "python", "vision"],
        "steps": [
            {"tool": "analyze_screen", "arg": "Identify the visible Python traceback, file name, and line number."},
            {"tool": "search_text", "arg": "Traceback"},
            {"tool": "list_files", "arg": ""},
        ],
    },
    {
        "name": "summarize_project",
        "description": "Map the repository layout and summarize the README architecture.",
        "tags": ["onboarding", "docs"],
        "steps": [
            {"tool": "list_files", "arg": ""},
            {"tool": "read_file", "arg": "README.md"},
        ],
    },
    {
        "name": "pre_release_check",
        "description": "Run the automated release guard and offline evaluation suite before pushing.",
        "tags": ["release", "ci", "qa"],
        "steps": [
            {"tool": "run_command", "arg": ".\\venv\\Scripts\\python.exe scripts\\check_release.py"},
            {"tool": "run_command", "arg": ".\\venv\\Scripts\\python.exe -m evals.eval_suite"},
        ],
    },
]


def _normalize_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", (name or "").strip().lower()).strip("_")
    return slug


def _read_store(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return [dict(pb) for pb in DEFAULT_PLAYBOOKS]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return [dict(pb) for pb in DEFAULT_PLAYBOOKS]


def _write_store(path: Path, playbooks: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(playbooks, indent=2) + "\n", encoding="utf-8")


def list_playbooks(path: Path = PLAYBOOKS_PATH) -> list[dict[str, Any]]:
    """Return all saved playbooks (seeding safe defaults if no store exists yet)."""
    return _read_store(path)


def get_playbook(name: str, path: Path = PLAYBOOKS_PATH) -> dict[str, Any] | None:
    """Fetch a single playbook by normalized name."""
    slug = _normalize_name(name)
    for pb in _read_store(path):
        if _normalize_name(pb.get("name", "")) == slug:
            return pb
    return None


def save_playbook(
    name: str,
    description: str,
    steps: list[dict[str, str]],
    tags: list[str] | None = None,
    path: Path = PLAYBOOKS_PATH,
) -> dict[str, Any]:
    """Create or update a reusable playbook with secret redaction."""
    slug = _normalize_name(name)
    if not _SLUG_RE.match(slug):
        return {"ok": False, "playbook": None, "error": "Playbook name must be 2–60 alphanumeric/underscore/hyphen chars."}
    if not steps:
        return {"ok": False, "playbook": None, "error": "A playbook requires at least one step."}

    clean_steps: list[dict[str, str]] = []
    for step in steps:
        tool = str(step.get("tool", "")).strip()
        arg = redact_secrets(str(step.get("arg", "")).strip())
        if not tool:
            return {"ok": False, "playbook": None, "error": "Every playbook step must specify a tool name."}
        clean_steps.append({"tool": tool, "arg": arg})

    record: dict[str, Any] = {
        "name": slug,
        "description": redact_secrets((description or "").strip()),
        "tags": [str(t).strip().lower() for t in (tags or []) if str(t).strip()],
        "steps": clean_steps,
        "updated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    items = _read_store(path)
    updated = False
    for idx, existing in enumerate(items):
        if _normalize_name(existing.get("name", "")) == slug:
            items[idx] = record
            updated = True
            break
    if not updated:
        items.append(record)

    _write_store(path, items)
    return {"ok": True, "updated": updated, "playbook": record, "error": None}


def delete_playbook(name: str, path: Path = PLAYBOOKS_PATH) -> dict[str, Any]:
    """Remove a playbook by name."""
    slug = _normalize_name(name)
    items = _read_store(path)
    filtered = [pb for pb in items if _normalize_name(pb.get("name", "")) != slug]
    if len(filtered) == len(items):
        return {"ok": False, "error": f"Playbook '{slug}' not found."}
    _write_store(path, filtered)
    return {"ok": True, "deleted": slug, "error": None}


def export_playbooks_markdown(path: Path = PLAYBOOKS_PATH) -> str:
    """Render all playbooks as clean Markdown documentation."""
    lines = ["# DevMind AI — Task Playbooks", ""]
    for pb in _read_store(path):
        tags = ", ".join(pb.get("tags", []))
        lines.append(f"## `{pb['name']}`")
        if pb.get("description"):
            lines.append(pb["description"])
        if tags:
            lines.append(f"_Tags: {tags}_")
        lines.append("")
        for idx, step in enumerate(pb.get("steps", []), start=1):
            arg = f" — `{step['arg']}`" if step.get("arg") else ""
            lines.append(f"{idx}. **{step['tool']}**{arg}")
        lines.append("")
    return "\n".join(lines)
