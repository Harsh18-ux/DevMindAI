"""Conversation export utilities for DevMind AI (Phase 9).

Provides safe, secret-redacted exports in Markdown, structured JSON, and
printable self-contained HTML (use Chrome Print → Save as PDF) with zero
extra dependencies.
"""

from __future__ import annotations

import json
from datetime import datetime
from html import escape
from typing import Any

from src.config import redact_secrets


def export_chat_markdown(messages: list[dict[str, Any]]) -> str:
    """Export conversation history as readable Markdown with citations."""
    lines = [
        "# DevMind AI Conversation Export",
        f"_Exported: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_",
        "",
    ]
    for msg in messages or []:
        role_label = (
            "User"
            if msg.get("role") == "user"
            else f"DevMind AI ({msg.get('mode', 'Assistant')})"
        )
        lines.append(f"## {role_label}")
        if msg.get("retrieval_error"):
            lines.append(f"> Search unavailable — {redact_secrets(str(msg['retrieval_error']))}")
        lines.append(redact_secrets(str(msg.get("content", ""))))
        cits = msg.get("citations") or []
        if cits:
            labels = ", ".join(str(c.get("label", "")) for c in cits if c.get("label"))
            if labels:
                lines.append(f"\n**Citations:** {labels}")
        lines.append("")
    return "\n".join(lines)


def export_chat_json(messages: list[dict[str, Any]]) -> str:
    """Export conversation history as structured, redacted JSON."""
    safe_messages: list[dict[str, Any]] = []
    for msg in messages or []:
        safe_messages.append(
            {
                "role": str(msg.get("role", "user")),
                "mode": msg.get("mode"),
                "content": redact_secrets(str(msg.get("content", ""))),
                "citations": [
                    {"source": str(c.get("source", "")), "page": c.get("page"), "label": str(c.get("label", ""))}
                    for c in (msg.get("citations") or [])
                ],
                "retrieval_error": redact_secrets(str(msg["retrieval_error"]))
                if msg.get("retrieval_error")
                else None,
            }
        )
    payload = {
        "app": "DevMind AI",
        "version": "3.4.0",
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "message_count": len(safe_messages),
        "messages": safe_messages,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def export_chat_html(messages: list[dict[str, Any]]) -> str:
    """Export conversation history as XSS-safe, printable HTML (PDF-ready)."""
    blocks: list[str] = []
    for msg in messages or []:
        is_user = msg.get("role") == "user"
        cls = "user" if is_user else "assistant"
        label = "User" if is_user else f"DevMind AI · {msg.get('mode', 'Assistant')}"
        body = escape(redact_secrets(str(msg.get("content", "")))).replace("\n", "<br>")
        extra = ""
        if msg.get("retrieval_error"):
            extra += f'<div class="warn">Search unavailable — {escape(redact_secrets(str(msg["retrieval_error"])))}</div>'
        cits = msg.get("citations") or []
        if cits:
            chips = " ".join(
                f'<span class="chip">{escape(str(c.get("label", "")))}</span>'
                for c in cits
                if c.get("label")
            )
            if chips:
                extra += f'<div class="cits">{chips}</div>'
        blocks.append(f'<article class="msg {cls}"><div class="meta">{escape(label)}</div><div class="body">{body}</div>{extra}</article>')

    content = "\n".join(blocks) if blocks else '<p class="empty">No messages in this conversation.</p>'
    ts = escape(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>DevMind AI Conversation Export</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 820px; margin: 2rem auto; padding: 0 1rem; color: #0f172a; line-height: 1.55; }}
  h1 {{ margin-bottom: 0.2rem; font-size: 1.6rem; }}
  .ts {{ color: #64748b; font-size: 0.85rem; margin-bottom: 1.5rem; }}
  .msg {{ border: 1px solid #cbd5e1; border-radius: 10px; padding: 0.9rem 1.1rem; margin-bottom: 0.9rem; page-break-inside: avoid; }}
  .msg.user {{ background: #f8fafc; }}
  .msg.assistant {{ background: #ecfeff; border-color: #99f6e4; }}
  .meta {{ font-weight: 700; font-size: 0.8rem; color: #0f766e; margin-bottom: 0.35rem; }}
  .msg.user .meta {{ color: #334155; }}
  .chip {{ display: inline-block; background: #dbeafe; color: #1e40af; padding: 0.12rem 0.5rem; border-radius: 5px; font-size: 0.78rem; margin: 0.45rem 0.25rem 0 0; }}
  .warn {{ background: #fef3c7; color: #92400e; padding: 0.35rem 0.6rem; border-radius: 6px; font-size: 0.82rem; margin-top: 0.45rem; }}
  .empty {{ color: #64748b; font-style: italic; }}
</style>
</head>
<body>
<h1>DevMind AI Conversation Export</h1>
<div class="ts">Exported: {ts}</div>
{content}
</body>
</html>
"""
