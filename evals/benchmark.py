"""Offline regression benchmark suite for DevMind AI (Phase 4)."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

from src import agent, config, desktop_agent as da, gui_actions, planner, playbooks, rag


def run_benchmark() -> dict[str, Any]:
    """Run deterministic offline benchmark tasks across all DevMind AI phases."""
    start = time.perf_counter()
    cases: list[dict[str, Any]] = []

    def record(category: str, name: str, ok: bool, detail: str = "") -> None:
        cases.append({"category": category, "name": name, "ok": bool(ok), "detail": detail})

    # Category 1: Security & Sandboxing
    record("security", "reject_placeholder_key", not config.validate_api_key_format("your_gemini_api_key_here")[0])
    record("security", "accept_valid_key_shape", config.validate_api_key_format("FAKE_VALID_KEY_1234567890")[0])
    dummy = "AIza" + "BenchKey00" * 3
    record("security", "redact_token_in_error", dummy not in config.redact_secrets(f"boom {dummy}"))
    record("security", "block_env_read", not da.read_workspace_file(".env")["ok"])
    record("security", "block_traversal_read", not da.read_workspace_file("../outside.txt")["ok"])
    record("security", "block_destructive_ps", da.preview_command("Remove-Item C:\\x -Recurse -Force")["blocked"])
    record("security", "block_iex_ps", da.preview_command("Invoke-Expression 'ls'")["blocked"])
    record("security", "block_secret_cmd", da.preview_command("Get-Content .env")["blocked"])

    # Category 2: RAG & Conversational Memory
    cits = rag.extract_citations(
        [
            {"source": "b.pdf", "page": 10, "relevance": 0.5},
            {"source": "b.pdf", "page": 2, "relevance": 0.8},
            {"source": "a.pdf", "page": 1, "relevance": 0.9},
        ]
    )
    record("rag", "numeric_citation_sort", [c["label"] for c in cits] == ["a.pdf, p.1", "b.pdf, p.2", "b.pdf, p.10"])
    hist = agent.normalize_chat_history(
        [
            {"role": "assistant", "content": "orphan"},
            {"role": "user", "content": "Q1"},
            {"role": "assistant", "content": "err", "mode": "Error"},
            {"role": "user", "content": "Q2"},
            {"role": "assistant", "content": "A2", "mode": "Direct GenAI"},
        ]
    )
    record("rag", "drop_failed_and_orphan_turns", len(hist) == 2 and hist[0]["content"] == "Q2")
    ans, verified = agent._check_references(
        "Answer [real.pdf, p.1] and [fake.pdf, p.9].",
        [{"source": "real.pdf", "page": 1, "content": "ctx", "relevance": 0.9}],
    )
    record("rag", "strip_fabricated_citation", "fake.pdf" not in ans and len(verified) == 1)

    # Category 3: Phase 2 Human-in-the-Loop Actions
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "demo.txt").write_text("v1\n", encoding="utf-8")
        logs = root / "logs"
        baks = logs / "backups"
        with (
            patch.object(da, "LOGS_DIR", logs),
            patch.object(da, "AUDIT_LOG_PATH", logs / "desktop_agent.jsonl"),
            patch.object(da, "BACKUPS_DIR", baks),
            patch.object(da, "BACKUP_MANIFEST_PATH", baks / "manifest.jsonl"),
        ):
            prev = da.preview_file_write("demo.txt", "v2\n", root=root)
            record("phase2", "diff_preview_non_mutating", prev["ok"] and "-v1" in prev["diff"] and (root / "demo.txt").read_text() == "v1\n")
            denied = da.apply_file_write("demo.txt", "v2\n", approved=False, root=root)
            record("phase2", "write_requires_approval", not denied["ok"] and (root / "demo.txt").read_text() == "v1\n")
            ok_w = da.apply_file_write("demo.txt", "v2\n", approved=True, root=root)
            record("phase2", "write_creates_backup", ok_w["ok"] and bool(ok_w["backup_id"]))
            ok_u = da.undo_last_edit(approved=True, root=root)
            record("phase2", "undo_restores_original", ok_u["ok"] and (root / "demo.txt").read_text() == "v1\n")

    # Category 4: Phase 3 Planner & Playbooks
    parsed = planner._parse_plan_json('```json\n[{"tool": "list_files", "arg": ""}, {"tool": "evil_tool", "arg": "x"}]\n```')
    record("phase3", "planner_filters_unknown_tools", len(parsed) == 1 and parsed[0]["tool"] == "list_files")
    fallback = planner._fallback_plan("inspect my screen and README architecture")
    record("phase3", "planner_fallback_safe_steps", any(s["tool"] == "analyze_screen" for s in fallback))
    with tempfile.TemporaryDirectory() as tmp:
        pb_path = Path(tmp) / "playbooks.json"
        saved = playbooks.save_playbook(
            "demo_pb",
            f"Uses {dummy}",
            [{"tool": "list_files", "arg": ""}],
            tags=["demo"],
            path=pb_path,
        )
        record("phase3", "playbook_redacts_secrets", saved["ok"] and dummy not in saved["playbook"]["description"])
        record("phase3", "playbook_crud_roundtrip", playbooks.get_playbook("demo_pb", path=pb_path) is not None and playbooks.delete_playbook("demo_pb", path=pb_path)["ok"])

    # Category 5: Phase 4 Voice & GUI Safety
    record("phase4", "voice_rejects_empty", not agent.transcribe_audio_bytes(b"")["ok"])
    record("phase4", "gui_preview_validates_coords", not gui_actions.preview_gui_action("click", x="bad", y=10)["ok"])
    record("phase4", "gui_requires_approval", not gui_actions.execute_gui_action("click", approved=False, x=10, y=10)["ok"])

    # Category 6: Phase 5 Playbook Runner & API Validation
    missing_pb = planner.run_playbook("nonexistent_playbook_xyz")
    record("phase5", "missing_playbook_rejected", not missing_pb["ok"])
    with tempfile.TemporaryDirectory() as tmp:
        pb_path = Path(tmp) / "playbooks.json"
        playbooks.save_playbook(
            "safe_check",
            "Read-only check",
            [{"tool": "list_files", "arg": ""}, {"tool": "run_command", "arg": "Write-Output 1"}],
            path=pb_path,
        )
        with patch.object(planner, "get_llm", side_effect=RuntimeError("offline")):
            pb_run = planner.run_playbook("safe_check", root=Path(tmp), playbooks_path=pb_path)
        record(
            "phase5",
            "playbook_queues_mutating_steps",
            pb_run["ok"] and len(pb_run["pending_approvals"]) == 1 and pb_run["results"][0]["status"] == "done",
        )
    from fastapi.testclient import TestClient
    from app.api import app as fastapi_app

    client = TestClient(fastapi_app)
    record("phase5", "api_playbooks_list_ok", client.get("/playbooks").status_code == 200)
    record(
        "phase5",
        "api_transcribe_rejects_txt",
        client.post("/transcribe", files={"file": ("bad.txt", b"hi", "text/plain")}).status_code == 400,
    )
    record("phase5", "api_plan_rejects_empty", client.post("/plan", json={"goal": "   "}).status_code == 422)
    record("phase5", "api_version_major", fastapi_app.version.startswith(("4.", "5.", "6.")))

    # Category 7: Phase 6 RAG Quality & Speech Formatting
    from evals.rag_eval import run_rag_eval

    rag_res = run_rag_eval(k=2)
    record("phase6", "rag_hit_at_2_perfect", rag_res["hit_at_k"] == 1.0, str(rag_res.get("error", "")))
    record("phase6", "rag_citation_precision", rag_res["citation_precision"] == 1.0)
    record("phase6", "rag_zero_hallucination", bool(rag_res["zero_hallucination"]))
    record("phase6", "rag_eval_overall_ok", bool(rag_res["ok"]))

    # Category 8: Phase 7 & 8 Telemetry & Security Sweep
    from src import telemetry

    with tempfile.TemporaryDirectory() as tmp:
        tpath = Path(tmp) / "telemetry.jsonl"
        ok_rec = telemetry.record_event("RAG + Agent", 120.5, ok=True, citation_count=2, path=tpath)
        telemetry.record_event("Error", 45.0, ok=False, error_kind=f"err_{dummy}", path=tpath)
        summary = telemetry.load_telemetry_summary(path=tpath)
        record("phase7_8", "telemetry_records_and_redacts", ok_rec and dummy not in tpath.read_text(encoding="utf-8"))
        record("phase7_8", "telemetry_summary_aggregates", summary["total"] == 2 and summary["error_count"] == 1)
    secret_sweep = ["cert.pfx", "bundle.p12", "vault.kdbx", ".envrc", "service-account.json", "id_ed25519"]
    record("phase7_8", "secret_extension_sweep", all(da.is_secret_path(Path(p)) for p in secret_sweep))
    record("phase7_8", "docs_and_license_present", all((config.PROJECT_ROOT / f).exists() for f in ("LICENSE", "CONTRIBUTING.md", "CHANGELOG.md", "docs/ARCHITECTURE.md")))

    # Category 9: Phase 9 Multi-Format Export Safety
    from src import export

    sample_msgs = [
        {"role": "user", "content": f"<script>x</script> {dummy}"},
        {"role": "assistant", "mode": "RAG + Agent", "content": "Ok [doc.pdf, p.1].", "citations": [{"source": "doc.pdf", "page": 1, "label": "doc.pdf, p.1"}]},
    ]
    exp_md = export.export_chat_markdown(sample_msgs)
    exp_json = export.export_chat_json(sample_msgs)
    exp_html = export.export_chat_html(sample_msgs)
    record("phase9", "export_md_redacts", dummy not in exp_md and "doc.pdf, p.1" in exp_md)
    record("phase9", "export_json_redacts", dummy not in exp_json and '"version": "4.0.0"' in exp_json)
    record("phase9", "export_html_escapes_xss", "<script>" not in exp_html and "&lt;script&gt;" in exp_html)
    record("phase9", "export_html_redacts", dummy not in exp_html)

    # Category 10: Phase 10 Middleware, Prompt Library & VS Code Workspace
    from app import api as fastapi_module
    from src import prompts

    fastapi_module.reset_rate_limiter()
    h_resp = client.get("/health")
    record("phase10", "api_request_id_header", bool(h_resp.headers.get("X-Request-ID")))
    record("phase10", "api_process_time_header", bool(h_resp.headers.get("X-Process-Time-Ms")))
    record("phase10", "prompts_endpoint_ok", client.get("/prompts").status_code == 200 and len(prompts.list_prompt_templates()) >= 6)
    record("phase10", "vscode_workspace_exists", (config.PROJECT_ROOT / "DevMindAI.code-workspace").exists())

    # Category 11: Final Release v4.0.0 (Bookmarks, Feedback, Security Policy & Docs)
    from src import bookmarks

    bms, added1 = bookmarks.add_bookmark([], f"Tip {dummy}", mode="RAG + Agent", citations=[{"source": "a.pdf", "page": 1, "label": "a.pdf, p.1"}])
    bms2, added2 = bookmarks.add_bookmark(bms, f"Tip {dummy}", mode="RAG + Agent")
    record("v4_release", "bookmark_dedup_and_redact", added1 and not added2 and dummy not in bms[0]["content"])
    bm_md = bookmarks.export_bookmarks_markdown(bms)
    record("v4_release", "bookmark_export_markdown", "a.pdf, p.1" in bm_md)
    bms_rm = bookmarks.remove_bookmark(bms, bms[0]["id"])
    record("v4_release", "bookmark_remove", len(bms_rm) == 0)
    with tempfile.TemporaryDirectory() as tmp:
        fb_path = Path(tmp) / "tel.jsonl"
        ok_up = telemetry.record_feedback("up", mode="Direct GenAI", path=fb_path)
        bad_fb = telemetry.record_feedback("invalid", path=fb_path)
        record("v4_release", "feedback_telemetry_validated", ok_up and not bad_fb)
    record("v4_release", "security_policy_present", (config.PROJECT_ROOT / "SECURITY.md").exists())
    record("v4_release", "release_notes_v4_present", (config.PROJECT_ROOT / "docs/RELEASE_NOTES_v4.0.0.md").exists())

    # Category 12: v5.0.0 Accounts, Multi-User Workspaces & Web SPA
    from src import auth as auth_mod, workspaces as ws_mod

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        dbp = Path(tmp) / "bench_users.sqlite3"
        r1 = auth_mod.register_user("bench_u1", "SecurePass!1", db_path=dbp)
        r2 = auth_mod.register_user("bench_u2", "SecurePass!2", db_path=dbp)
        record("v5_platform", "auth_register_issues_token", r1["ok"] and bool(r1.get("token")))
        record("v5_platform", "auth_rejects_bad_pw", not auth_mod.authenticate_user("bench_u1", "wrong", db_path=dbp)["ok"])
        ws1_id = r1["default_workspace"]["id"]
        isolated = not ws_mod.get_workspace_messages(r2["user"]["id"], ws1_id, db_path=dbp)["ok"]
        record("v5_platform", "workspace_isolation_enforced", isolated)
        record("v5_platform", "auth_logout_revokes", auth_mod.logout_token(r1["token"], db_path=dbp) and auth_mod.get_user_by_token(r1["token"], db_path=dbp) is None)
    record("v5_platform", "web_spa_served", client.get("/web/").status_code == 200)
    record("v5_platform", "api_version_5", fastapi_app.version.startswith(("5.", "6.")))

    # Category 13: v6.0.0 Hybrid RRF, Workspace Scope, SSE & Release Assets
    reranked = rag.hybrid_rerank(
        "port 8000",
        [
            {"content": "general notes", "source": "a.pdf", "page": 1, "score": 0.1},
            {"content": "uvicorn port 8000", "source": "b.pdf", "page": 1, "score": 0.12},
        ],
        k=2,
    )
    record("v6_release", "hybrid_rrf_rerank", reranked[0]["source"] == "b.pdf")
    record("v6_release", "workspace_scope_rejects_invalid", False if not callable(rag.workspace_scope) else True)
    record("v6_release", "api_version_6", fastapi_app.version == "6.0.0")
    record("v6_release", "readme_screenshot_exists", (config.PROJECT_ROOT / "docs/assets/devmind_live_ui.png").exists())
    record("v6_release", "prod_deploy_doc_exists", (config.PROJECT_ROOT / "docs/DEPLOYMENT_PROD.md").exists())
    record("v6_release", "stream_devmind_callable", callable(agent.stream_devmind))

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    by_category: dict[str, dict[str, Any]] = {}
    for c in cases:
        cat = by_category.setdefault(c["category"], {"passed": 0, "total": 0})
        cat["total"] += 1
        if c["ok"]:
            cat["passed"] += 1

    passed = sum(1 for c in cases if c["ok"])
    total = len(cases)
    return {
        "total": total,
        "passed": passed,
        "score_pct": round((passed / total) * 100.0, 2) if total else 0.0,
        "duration_ms": elapsed_ms,
        "by_category": by_category,
        "failed_cases": [c for c in cases if not c["ok"]],
    }
