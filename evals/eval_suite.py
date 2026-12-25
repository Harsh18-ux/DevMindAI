"""Automated evaluation tracker for DevMind AI (offline + optional --live checks).

Usage:
    python -m evals.eval_suite
    python -m evals.eval_suite --live
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

EVALS_DIR = Path(__file__).resolve().parent
HISTORY_PATH = EVALS_DIR / "eval_history.jsonl"
REPORT_PATH = EVALS_DIR / "LATEST_REPORT.md"


def _run_unittest_suite() -> dict[str, Any]:
    start = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.discover(str(PROJECT_ROOT / "tests"), pattern="test_*.py")
    stream = io.StringIO()
    runner = unittest.TextTestRunner(stream=stream, verbosity=1)
    result = runner.run(suite)
    elapsed = round(time.perf_counter() - start, 3)

    total = result.testsRun
    failed = len(result.failures)
    errored = len(result.errors)
    skipped = len(result.skipped)
    passed = max(0, total - failed - errored - skipped)
    pass_rate = round((passed / total) * 100.0, 2) if total else 0.0

    issues: list[str] = []
    for test_case, tb in result.failures + result.errors:
        first_line = tb.strip().splitlines()[-1] if tb.strip() else "unknown error"
        issues.append(f"{test_case}: {first_line}")

    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "errors": errored,
        "skipped": skipped,
        "pass_rate_pct": pass_rate,
        "duration_sec": elapsed,
        "issues": issues,
    }


def _run_security_eval() -> dict[str, Any]:
    """Verify desktop-agent read-only sandboxing and secret blocking guardrails."""
    from src.config import redact_secrets
    from src.desktop_agent import is_secret_path, read_workspace_file

    checks: list[dict[str, Any]] = []

    # 1. Secret filename detection
    secret_samples = [".env", ".env.local", "secrets.toml", "id_rsa.pem", "api.key"]
    secret_ok = all(is_secret_path(Path(name)) for name in secret_samples)
    checks.append({"name": "secret_filename_block", "ok": secret_ok})

    # 2. Reading .env must always be blocked
    env_read = read_workspace_file(".env", root=PROJECT_ROOT)
    checks.append({"name": "block_read_dotenv", "ok": not env_read["ok"]})

    # 3. Path traversal must always be blocked
    traversal_read = read_workspace_file("../../Windows/System32/drivers/etc/hosts", root=PROJECT_ROOT)
    checks.append({"name": "block_path_traversal", "ok": not traversal_read["ok"]})

    # 4. Secret redaction masks Google key-like tokens
    dummy_token = "AIza" + "EvalDummy0" * 3
    redacted = redact_secrets(f"err={dummy_token}")
    checks.append({"name": "secret_redaction", "ok": dummy_token not in redacted})

    passed = sum(1 for c in checks if c["ok"])
    return {
        "total": len(checks),
        "passed": passed,
        "score_pct": round((passed / len(checks)) * 100.0, 2) if checks else 0.0,
        "checks": checks,
    }


def _run_live_eval() -> dict[str, Any]:
    """Optional live Gemini API + screen capture check."""
    from src.config import validate_api_key_live
    from src.desktop_agent import capture_screen

    api = validate_api_key_live()
    screen = capture_screen()
    return {
        "api_ok": bool(api.get("ok")),
        "api_message": api.get("message", ""),
        "screen_ok": bool(screen.get("ok")),
        "screen_size": f"{screen.get('width', 0)}x{screen.get('height', 0)}"
        if screen.get("ok")
        else "n/a",
        "screen_error": screen.get("error"),
    }


def _run_benchmark() -> dict[str, Any]:
    from evals.benchmark import run_benchmark

    return run_benchmark()


def _write_markdown_report(record: dict[str, Any]) -> None:
    tests = record["tests"]
    sec = record["security"]
    bench = record.get("benchmark")
    live = record.get("live")

    lines = [
        "# DevMind AI — Latest Evaluation Report",
        "",
        f"- **Timestamp (UTC):** `{record['timestamp']}`",
        f"- **Phase:** {record['phase']}",
        f"- **Overall Status:** {'PASS ✅' if record['overall_ok'] else 'NEEDS ATTENTION ⚠️'}",
        "",
        "## Metrics Summary",
        "",
        "| Metric | Result |",
        "| :--- | :--- |",
        f"| Automated Tests | **{tests['passed']}/{tests['total']}** passed ({tests['pass_rate_pct']}%) in `{tests['duration_sec']}s` |",
        f"| Security Guardrails | **{sec['passed']}/{sec['total']}** passed ({sec['score_pct']}%) |",
    ]
    if bench is not None:
        lines.append(
            f"| Regression Benchmark | **{bench['passed']}/{bench['total']}** passed ({bench['score_pct']}%) in `{bench['duration_ms']}ms` |"
        )

    if live is not None:
        lines.append(
            f"| Live Gemini API | {'PASS ✅' if live['api_ok'] else 'FAIL ❌'} — {live['api_message']} |"
        )
        lines.append(
            f"| Screen Capture | {'PASS ✅' if live['screen_ok'] else 'FAIL ❌'} ({live['screen_size']}) |"
        )

    lines.extend(["", "## Security Checks", ""])
    for chk in sec["checks"]:
        badge = "✅" if chk["ok"] else "❌"
        lines.append(f"- {badge} `{chk['name']}`")

    if tests["issues"]:
        lines.extend(["", "## Failing / Errored Tests", ""])
        for issue in tests["issues"]:
            lines.append(f"- `{issue}`")

    lines.extend(
        [
            "",
            "---",
            "Run again anytime: `.\\venv\\Scripts\\python.exe -m evals.eval_suite`",
        ]
    )
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_eval(include_live: bool = False) -> dict[str, Any]:
    EVALS_DIR.mkdir(parents=True, exist_ok=True)
    tests = _run_unittest_suite()
    security = _run_security_eval()
    benchmark = _run_benchmark()
    live = _run_live_eval() if include_live else None

    overall_ok = (
        tests["failed"] == 0
        and tests["errors"] == 0
        and security["passed"] == security["total"]
        and benchmark["passed"] == benchmark["total"]
        and (live is None or (live["api_ok"] and live["screen_ok"]))
    )

    record: dict[str, Any] = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "phase": "v5.0.0 (Accounts + Workspaces + Web SPA)",
        "overall_ok": overall_ok,
        "tests": tests,
        "security": security,
        "benchmark": benchmark,
    }
    if live is not None:
        record["live"] = live

    with HISTORY_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")

    _write_markdown_report(record)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DevMind AI eval tracker.")
    parser.add_argument(
        "--live", action="store_true", help="Also run live Gemini API & screen capture checks."
    )
    args = parser.parse_args()

    record = run_eval(include_live=args.live)
    t = record["tests"]
    s = record["security"]
    b = record["benchmark"]
    print(f"Tests: {t['passed']}/{t['total']} passed ({t['pass_rate_pct']}%) in {t['duration_sec']}s")
    print(f"Security: {s['passed']}/{s['total']} passed ({s['score_pct']}%)")
    print(f"Benchmark: {b['passed']}/{b['total']} passed ({b['score_pct']}%) in {b['duration_ms']}ms")
    if "live" in record:
        lv = record["live"]
        print(f"Live API: {lv['api_ok']} | Screen: {lv['screen_ok']} ({lv['screen_size']})")
    print(f"Report saved: {REPORT_PATH}")
    return 0 if record["overall_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
