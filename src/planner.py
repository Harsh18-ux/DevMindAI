"""Multi-step LangGraph planner for DevMind AI (Phase 3).

Executes read-only inspection tools automatically (`list_files`, `read_file`,
`search_text`, `analyze_screen`, `ask_rag`) and queues mutating actions
(`write_file`, `run_command`, `gui_action`) into `pending_approvals` so nothing
destructive ever runs without explicit human confirmation.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph

from src.agent import _extract_text, ask_devmind, get_llm
from src.config import PROJECT_ROOT, classify_api_error, redact_secrets
from src.desktop_agent import (
    analyze_screen,
    list_workspace_files,
    log_desktop_action,
    read_workspace_file,
    search_workspace_text,
)

MAX_PLAN_STEPS = 5

_READ_ONLY_TOOLS = {"list_files", "read_file", "search_text", "analyze_screen", "ask_rag"}
_APPROVAL_TOOLS = {"write_file", "run_command", "gui_action"}
_ALL_TOOLS = _READ_ONLY_TOOLS | _APPROVAL_TOOLS


class PlannerState(TypedDict, total=False):
    goal: str
    allow_desktop: bool
    root: str
    steps: list[dict[str, str]]
    step_index: int
    results: list[dict[str, Any]]
    pending_approvals: list[dict[str, Any]]
    summary: str
    error: str | None


def _parse_plan_json(raw_text: str) -> list[dict[str, str]]:
    """Extract a validated step list from an LLM JSON response."""
    cleaned = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return []

    if isinstance(parsed, dict):
        parsed = parsed.get("steps", [])
    if not isinstance(parsed, list):
        return []

    valid: list[dict[str, str]] = []
    for item in parsed[:MAX_PLAN_STEPS]:
        if not isinstance(item, dict):
            continue
        tool = str(item.get("tool", "")).strip()
        arg = str(item.get("arg", "")).strip()
        if tool in _ALL_TOOLS:
            valid.append({"tool": tool, "arg": arg})
    return valid


def _fallback_plan(goal: str) -> list[dict[str, str]]:
    """Deterministic safe fallback plan when LLM planning fails or returns invalid JSON."""
    low = (goal or "").lower()
    steps: list[dict[str, str]] = []
    if any(word in low for word in ("screen", "screenshot", "window", "display")):
        steps.append({"tool": "analyze_screen", "arg": goal})
    if any(word in low for word in ("file", "project", "structure", "repo", "codebase")):
        steps.append({"tool": "list_files", "arg": ""})
    if any(word in low for word in ("readme", "overview", "architecture")):
        steps.append({"tool": "read_file", "arg": "README.md"})
    if any(word in low for word in ("pdf", "document", "guide", "citation")):
        steps.append({"tool": "ask_rag", "arg": goal})
    if not steps:
        steps.append({"tool": "list_files", "arg": ""})
    return steps[:MAX_PLAN_STEPS]


def plan_node(state: PlannerState) -> dict[str, Any]:
    """Generate a bounded JSON action plan for the user's goal."""
    goal = (state.get("goal") or "").strip()
    if not goal:
        return {"steps": [], "step_index": 0, "error": "Goal cannot be empty."}

    prompt = (
        "You are the planning module for DevMind AI Desktop Agent.\n"
        f"Return a JSON array (max {MAX_PLAN_STEPS} items) of steps to achieve the user's goal.\n"
        "Allowed tools:\n"
        "- list_files (arg: empty string)\n"
        "- read_file (arg: relative file path)\n"
        "- search_text (arg: search keyword)\n"
        "- analyze_screen (arg: question about the screenshot)\n"
        "- ask_rag (arg: question for indexed PDF knowledge base)\n"
        "- write_file (arg: relative path — queued for human approval)\n"
        "- run_command (arg: PowerShell command — queued for human approval)\n"
        "- gui_action (arg: brief GUI description — queued for human approval)\n"
        'Output ONLY valid JSON, e.g. [{"tool": "list_files", "arg": ""}, {"tool": "read_file", "arg": "README.md"}].\n\n'
        f"Goal: {goal}"
    )
    try:
        llm = get_llm()
        resp = llm.invoke([HumanMessage(content=prompt)])
        steps = _parse_plan_json(_extract_text(resp.content))
        if not steps:
            steps = _fallback_plan(goal)
    except Exception:
        steps = _fallback_plan(goal)

    return {"steps": steps, "step_index": 0, "results": [], "pending_approvals": []}


def execute_step_node(state: PlannerState) -> dict[str, Any]:
    """Execute one read-only step or queue a mutating step for human approval."""
    steps = state.get("steps") or []
    idx = int(state.get("step_index", 0))
    results = list(state.get("results") or [])
    pending = list(state.get("pending_approvals") or [])
    root = Path(state.get("root") or PROJECT_ROOT)

    if idx >= len(steps) or idx >= MAX_PLAN_STEPS:
        return {"step_index": idx, "results": results, "pending_approvals": pending}

    step = steps[idx]
    tool = step["tool"]
    arg = step.get("arg", "")

    if not state.get("allow_desktop", True) and tool in {
        "list_files",
        "read_file",
        "search_text",
        "analyze_screen",
    }:
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": redact_secrets(arg),
                "ok": False,
                "status": "blocked",
                "output": "Local files and screen capture require the desktop CLI.",
            }
        )
    elif tool in _APPROVAL_TOOLS:
        approval_item = {
            "step": idx + 1,
            "tool": tool,
            "arg": redact_secrets(arg),
            "reason": "Requires explicit human confirmation before executing.",
        }
        pending.append(approval_item)
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": redact_secrets(arg),
                "ok": True,
                "status": "awaiting_approval",
                "output": "Queued for explicit user approval (not executed).",
            }
        )
    elif tool == "list_files":
        out = list_workspace_files(root=root)
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": arg,
                "ok": out["ok"],
                "status": "done" if out["ok"] else "error",
                "output": ", ".join(out["files"][:25]) if out["ok"] else out["error"],
            }
        )
    elif tool == "read_file":
        out = read_workspace_file(arg, root=root, max_chars=2000)
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": arg,
                "ok": out["ok"],
                "status": "done" if out["ok"] else "blocked_or_error",
                "output": out["content"][:1200] if out["ok"] else out["error"],
            }
        )
    elif tool == "search_text":
        out = search_workspace_text(arg, root=root, max_matches=15)
        snippet = "\n".join(f"{m['path']}:{m['line']}: {m['text']}" for m in out.get("matches", []))
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": arg,
                "ok": out["ok"],
                "status": "done" if out["ok"] else "error",
                "output": snippet or ("No matches found." if out["ok"] else out["error"]),
            }
        )
    elif tool == "analyze_screen":
        out = analyze_screen(question=arg or "Describe visible errors or next steps.")
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": arg,
                "ok": out["ok"],
                "status": "done" if out["ok"] else "error",
                "output": out["answer"][:1200] if out["ok"] else out["error"],
            }
        )
    elif tool == "ask_rag":
        out = ask_devmind(arg)
        results.append(
            {
                "step": idx + 1,
                "tool": tool,
                "arg": arg,
                "ok": out["error"] is None,
                "status": out["mode"],
                "output": out["answer"][:1200],
            }
        )

    return {"step_index": idx + 1, "results": results, "pending_approvals": pending}


def should_continue(state: PlannerState) -> str:
    idx = int(state.get("step_index", 0))
    total = len(state.get("steps") or [])
    if idx < total and idx < MAX_PLAN_STEPS:
        return "execute_step"
    return "finalize"


def finalize_node(state: PlannerState) -> dict[str, Any]:
    """Summarize completed read-only steps and highlight any actions awaiting approval."""
    results = state.get("results") or []
    pending = state.get("pending_approvals") or []
    goal = state.get("goal", "")

    if not results:
        return {"summary": state.get("error") or "No steps were executed."}

    trace = "\n".join(
        f"Step {r['step']} [{r['tool']}] ({r['status']}): {str(r['output'])[:500]}" for r in results
    )
    try:
        llm = get_llm()
        resp = llm.invoke(
            [
                SystemMessage(
                    content=(
                        "Summarize the multi-step DevMind AI desktop agent trace concisely. "
                        "Highlight facts observed and clearly list any pending actions that need user approval. "
                        "Never claim pending actions were executed."
                    )
                ),
                HumanMessage(content=f"Goal: {goal}\n\nExecution Trace:\n{trace}"),
            ]
        )
        summary = _extract_text(resp.content)
    except Exception:
        ok_count = sum(1 for r in results if r.get("ok"))
        summary = (
            f"Completed {ok_count}/{len(results)} planned step(s). Pending approvals: {len(pending)}."
        )

    log_desktop_action(
        "planner_run",
        {"goal": goal[:120], "steps": len(results), "pending_approvals": len(pending)},
    )
    return {"summary": redact_secrets(summary)}


def _build_planner_graph():
    graph = StateGraph(PlannerState)
    graph.add_node("plan", plan_node)
    graph.add_node("execute_step", execute_step_node)
    graph.add_node("finalize", finalize_node)

    graph.set_entry_point("plan")
    graph.add_conditional_edges(
        "plan",
        should_continue,
        {"execute_step": "execute_step", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "execute_step",
        should_continue,
        {"execute_step": "execute_step", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)
    return graph.compile()


devmind_planner = _build_planner_graph()


def run_plan(
    goal: str,
    root: Path = PROJECT_ROOT,
    *,
    allow_desktop: bool = True,
) -> dict[str, Any]:
    """Run the bounded multi-step LangGraph planner and return a structured result."""
    clean_goal = (goal or "").strip()
    if not clean_goal:
        return {
            "ok": False,
            "goal": "",
            "steps": [],
            "results": [],
            "pending_approvals": [],
            "summary": "",
            "error": "Goal cannot be empty.",
        }

    try:
        final = devmind_planner.invoke(
            {
                "goal": clean_goal,
                "root": str(root.resolve()),
                "allow_desktop": allow_desktop,
                "steps": [],
                "step_index": 0,
                "results": [],
                "pending_approvals": [],
                "summary": "",
                "error": None,
            }
        )
        return {
            "ok": final.get("error") is None,
            "goal": clean_goal,
            "steps": final.get("steps", []),
            "results": final.get("results", []),
            "pending_approvals": final.get("pending_approvals", []),
            "summary": final.get("summary", ""),
            "error": final.get("error"),
        }
    except Exception as exc:
        msg = classify_api_error(exc)["message"]
        return {
            "ok": False,
            "goal": clean_goal,
            "steps": [],
            "results": [],
            "pending_approvals": [],
            "summary": "",
            "error": msg,
        }


def run_playbook(
    name: str,
    root: Path = PROJECT_ROOT,
    playbooks_path: Path | None = None,
) -> dict[str, Any]:
    """Execute a saved playbook's read-only steps and queue mutating ones for approval."""
    from src.playbooks import PLAYBOOKS_PATH, get_playbook

    store_path = playbooks_path or PLAYBOOKS_PATH
    pb = get_playbook(name, path=store_path)
    if pb is None:
        return {
            "ok": False,
            "playbook": name,
            "steps": [],
            "results": [],
            "pending_approvals": [],
            "summary": "",
            "error": f"Playbook '{name}' not found.",
        }

    valid_steps = [
        {"tool": str(s.get("tool", "")).strip(), "arg": str(s.get("arg", "")).strip()}
        for s in (pb.get("steps") or [])[:MAX_PLAN_STEPS]
        if str(s.get("tool", "")).strip() in _ALL_TOOLS
    ]
    if not valid_steps:
        return {
            "ok": False,
            "playbook": pb["name"],
            "steps": [],
            "results": [],
            "pending_approvals": [],
            "summary": "",
            "error": f"Playbook '{pb['name']}' contains no valid supported steps.",
        }

    state: PlannerState = {
        "goal": pb.get("description") or f"Run playbook {pb['name']}",
        "root": str(root.resolve()),
        "steps": valid_steps,
        "step_index": 0,
        "results": [],
        "pending_approvals": [],
        "summary": "",
        "error": None,
    }
    while should_continue(state) == "execute_step":
        state.update(execute_step_node(state))
    state.update(finalize_node(state))

    return {
        "ok": True,
        "playbook": pb["name"],
        "steps": valid_steps,
        "results": state.get("results", []),
        "pending_approvals": state.get("pending_approvals", []),
        "summary": state.get("summary", ""),
        "error": None,
    }
