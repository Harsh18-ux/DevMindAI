"""Session bookmarking utilities for saving important DevMind AI answers (Phase 11)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from src.config import redact_secrets


def make_bookmark_id(content: str) -> str:
    """Return a deterministic short ID for deduplicating bookmarked answers."""
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()[:12]


def add_bookmark(
    bookmarks: list[dict[str, Any]],
    content: str,
    mode: str = "Assistant",
    citations: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Add a redacted answer bookmark if not already saved. Returns (updated, added)."""
    clean_content = redact_secrets((content or "").strip())
    if not clean_content:
        return list(bookmarks), False

    bid = make_bookmark_id(clean_content)
    if any(b.get("id") == bid for b in bookmarks):
        return list(bookmarks), False

    entry = {
        "id": bid,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mode": redact_secrets(str(mode or "Assistant")),
        "content": clean_content,
        "citations": [
            {"source": str(c.get("source", "")), "page": c.get("page"), "label": str(c.get("label", ""))}
            for c in (citations or [])
        ],
    }
    return [*bookmarks, entry], True


def remove_bookmark(bookmarks: list[dict[str, Any]], bookmark_id: str) -> list[dict[str, Any]]:
    """Remove a bookmark by ID."""
    return [b for b in bookmarks if b.get("id") != bookmark_id]


def export_bookmarks_markdown(bookmarks: list[dict[str, Any]]) -> str:
    """Render saved bookmarks as clean Markdown."""
    lines = ["# DevMind AI — Saved Answers", ""]
    if not bookmarks:
        lines.append("_No saved answers yet._")
        return "\n".join(lines) + "\n"
    for idx, bm in enumerate(bookmarks, start=1):
        lines.append(f"## {idx}. {bm.get('mode', 'Assistant')} ({bm.get('saved_at', '')})")
        lines.append(bm.get("content", ""))
        cits = bm.get("citations") or []
        if cits:
            labels = ", ".join(c.get("label", "") for c in cits if c.get("label"))
            if labels:
                lines.append(f"\n**Citations:** {labels}")
        lines.append("")
    return "\n".join(lines)
