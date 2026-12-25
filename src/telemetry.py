"""Lightweight, secret-redacting request telemetry for DevMind AI (Phase 7).

Records chat routing mode, latency (ms), and error category to `logs/telemetry.jsonl`
(git-ignored) without ever storing API keys or full user prompts. Fails safely on
read-only filesystems so cloud deployments are never affected.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import PROJECT_ROOT, redact_secrets

TELEMETRY_PATH = PROJECT_ROOT / "logs" / "telemetry.jsonl"


def record_event(
    mode: str,
    latency_ms: float,
    ok: bool = True,
    error_kind: str | None = None,
    citation_count: int = 0,
    path: Path = TELEMETRY_PATH,
) -> bool:
    """Append a single redacted telemetry record. Returns True if persisted."""
    entry = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": redact_secrets(str(mode or "unknown"))[:64],
        "latency_ms": round(max(0.0, float(latency_ms)), 2),
        "ok": bool(ok),
        "error_kind": redact_secrets(str(error_kind))[:48] if error_kind else None,
        "citation_count": max(0, int(citation_count)),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
        return True
    except OSError:
        return False


def load_telemetry_summary(
    path: Path = TELEMETRY_PATH,
    limit: int = 200,
) -> dict[str, Any]:
    """Aggregate recent telemetry records for the local Eval & Telemetry Dashboard."""
    if not path.exists():
        return {
            "total": 0,
            "ok_count": 0,
            "error_count": 0,
            "avg_latency_ms": 0.0,
            "modes": {},
            "error_kinds": {},
            "recent": [],
        }

    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    rows.append(item)
            except json.JSONDecodeError:
                continue
    except OSError:
        return {
            "total": 0,
            "ok_count": 0,
            "error_count": 0,
            "avg_latency_ms": 0.0,
            "modes": {},
            "error_kinds": {},
            "recent": [],
        }

    window = rows[-limit:]
    total = len(window)
    ok_count = sum(1 for r in window if r.get("ok"))
    latencies = [float(r.get("latency_ms", 0.0)) for r in window]
    avg_latency = round(sum(latencies) / total, 2) if total else 0.0
    modes = dict(Counter(str(r.get("mode", "unknown")) for r in window))
    error_kinds = dict(Counter(str(r["error_kind"]) for r in window if r.get("error_kind")))
    return {
        "total": total,
        "ok_count": ok_count,
        "error_count": total - ok_count,
        "avg_latency_ms": avg_latency,
        "modes": modes,
        "error_kinds": error_kinds,
        "recent": list(reversed(window[-25:])),
    }


def record_feedback(
    rating: str,
    mode: str = "Assistant",
    path: Path = TELEMETRY_PATH,
) -> bool:
    """Record anonymized thumbs up/down feedback without storing prompt or reply text."""
    clean_rating = (rating or "").strip().lower()
    if clean_rating not in {"up", "down"}:
        return False
    return record_event(
        mode=f"feedback:{clean_rating}:{mode}",
        latency_ms=0.0,
        ok=(clean_rating == "up"),
        error_kind=None if clean_rating == "up" else "user_downvote",
        path=path,
    )
