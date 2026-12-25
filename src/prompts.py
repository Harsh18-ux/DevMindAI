"""Curated engineering prompt templates library for DevMind AI (Phase 10)."""

from __future__ import annotations

from typing import Any

PROMPT_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "explain_code",
        "title": "Explain Code",
        "category": "Engineering",
        "prompt": "Explain the architecture and key functions of the code below step by step, including edge cases:\n\n",
    },
    {
        "id": "debug_traceback",
        "title": "Debug Traceback",
        "category": "Debugging",
        "prompt": "Diagnose this error/traceback, explain the root cause, and give the minimal safe fix:\n\n",
    },
    {
        "id": "design_api",
        "title": "Design REST API",
        "category": "Architecture",
        "prompt": "Design a clean REST API with endpoints, Pydantic schemas, HTTP status codes, and error handling for:\n\n",
    },
    {
        "id": "summarize_pdf",
        "title": "Summarize Indexed PDFs",
        "category": "RAG",
        "prompt": "Summarize my uploaded documents in 5 bullet points with exact page citations for every claim.",
    },
    {
        "id": "security_review",
        "title": "Security Review",
        "category": "Security",
        "prompt": "Review this code/design for secret leaks, injection, path traversal, auth issues, and missing validation:\n\n",
    },
    {
        "id": "write_tests",
        "title": "Write Unit Tests",
        "category": "Testing",
        "prompt": "Write clean Python unittest cases covering happy paths, edge cases, and failure handling for:\n\n",
    },
]


def list_prompt_templates(category: str | None = None) -> list[dict[str, str]]:
    """Return curated prompt templates, optionally filtered by category."""
    if not category:
        return [dict(item) for item in PROMPT_TEMPLATES]
    low = category.strip().lower()
    return [dict(item) for item in PROMPT_TEMPLATES if item["category"].lower() == low]


def get_prompt_template(template_id: str) -> dict[str, Any] | None:
    """Lookup a single prompt template by its ID."""
    target = (template_id or "").strip().lower()
    for item in PROMPT_TEMPLATES:
        if item["id"] == target:
            return dict(item)
    return None
