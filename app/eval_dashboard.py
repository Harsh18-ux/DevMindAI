"""Local Streamlit evaluation, benchmark & audit dashboard for DevMind AI (Phase 4).

Launch with:
    .\\run_eval_dashboard.ps1
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from evals.benchmark import run_benchmark
from evals.eval_suite import HISTORY_PATH, REPORT_PATH
from src.desktop_agent import AUDIT_LOG_PATH
from src.playbooks import list_playbooks
from src.telemetry import load_telemetry_summary

st.set_page_config(
    page_title="DevMind AI · Eval & Telemetry Dashboard",
    page_icon=":material/monitoring:",
    layout="wide",
)

st.title("DevMind AI — Eval & Desktop Agent Dashboard")
st.caption("Local reliability metrics, regression benchmarks, reusable playbooks, and redacted audit logs.")


def _load_jsonl(path: Path, limit: int = 100) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows[-limit:]


history = _load_jsonl(HISTORY_PATH, limit=50)
latest = history[-1] if history else None

col1, col2, col3, col4 = st.columns(4)
if latest:
    t = latest.get("tests", {})
    s = latest.get("security", {})
    b = latest.get("benchmark", {})
    col1.metric("Automated Tests", f"{t.get('passed', 0)}/{t.get('total', 0)}", f"{t.get('pass_rate_pct', 0)}%")
    col2.metric("Security Guardrails", f"{s.get('passed', 0)}/{s.get('total', 0)}", f"{s.get('score_pct', 0)}%")
    if b:
        col3.metric("Benchmark Score", f"{b.get('passed', 0)}/{b.get('total', 0)}", f"{b.get('score_pct', 0)}%")
    else:
        col3.metric("Benchmark Score", "—")
    col4.metric("Eval Runs Recorded", str(len(history)))
else:
    col1.metric("Automated Tests", "—")
    col2.metric("Security Guardrails", "—")
    col3.metric("Benchmark Score", "—")
    col4.metric("Eval Runs Recorded", "0")

tab_trend, tab_bench, tab_playbooks, tab_telemetry, tab_audit = st.tabs(
    ["History Trend", "Live Benchmark", "Playbooks", "Telemetry", "Audit Log"]
)

with tab_trend:
    if history:
        trend_rows = [
            {
                "timestamp": row.get("timestamp", ""),
                "test_pass_pct": row.get("tests", {}).get("pass_rate_pct", 0.0),
                "security_pct": row.get("security", {}).get("score_pct", 0.0),
                "benchmark_pct": row.get("benchmark", {}).get("score_pct", None),
            }
            for row in history
        ]
        df = pd.DataFrame(trend_rows).set_index("timestamp")
        st.line_chart(df)
        if REPORT_PATH.exists():
            with st.expander("Latest Markdown report", expanded=False):
                st.markdown(REPORT_PATH.read_text(encoding="utf-8"))
    else:
        st.info("No evaluation runs recorded yet. Run `python -m evals.eval_suite`.")

with tab_bench:
    if st.button("Run offline benchmark now", type="primary"):
        result = run_benchmark()
        st.success(f"Benchmark: {result['passed']}/{result['total']} ({result['score_pct']}%) in {result['duration_ms']}ms")
        cat_df = pd.DataFrame(
            [
                {"Category": cat, "Passed": vals["passed"], "Total": vals["total"]}
                for cat, vals in result["by_category"].items()
            ]
        )
        st.dataframe(cat_df, width="stretch", hide_index=True)
        if result["failed_cases"]:
            st.error("Failed cases detected:")
            st.json(result["failed_cases"])
    else:
        st.caption("Click the button to run all offline security, RAG, Phase 2, Phase 3, and Phase 4 checks.")

with tab_playbooks:
    pbs = list_playbooks()
    for pb in pbs:
        with st.container(border=True):
            st.markdown(f"**`{pb['name']}`** — {pb.get('description', '')}")
            for idx, step in enumerate(pb.get("steps", []), start=1):
                st.caption(f"{idx}. **{step['tool']}**" + (f" · `{step['arg']}`" if step.get("arg") else ""))

with tab_telemetry:
    tel = load_telemetry_summary()
    tc1, tc2, tc3 = st.columns(3)
    tc1.metric("Requests Tracked", str(tel["total"]))
    tc2.metric("Avg Latency (ms)", f"{tel['avg_latency_ms']:.1f}")
    tc3.metric("Error Count", str(tel["error_count"]))
    if tel["modes"]:
        st.markdown("**Routing Mode Distribution**")
        st.bar_chart(pd.DataFrame({"count": tel["modes"]}))
    if tel["recent"]:
        st.dataframe(pd.DataFrame(tel["recent"]), width="stretch", hide_index=True)
    else:
        st.info("No chat telemetry recorded yet. Ask a question in DevMind AI to populate metrics.")

with tab_audit:
    audit_rows = list(reversed(_load_jsonl(AUDIT_LOG_PATH, limit=50)))
    if audit_rows:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Timestamp": r.get("timestamp", ""),
                        "Action": r.get("action", ""),
                        "Details": json.dumps(r.get("details", {})),
                    }
                    for r in audit_rows
                ]
            ),
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No desktop agent actions logged yet.")
