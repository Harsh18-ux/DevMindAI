"""Offline unit tests for Phase 2 GUI wrapper, Phase 3 Planner/Playbooks, and Phase 4 Benchmark/Dashboard."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from evals import benchmark
from src import gui_actions, planner, playbooks


class GuiActionsTests(unittest.TestCase):
    def test_preview_validates_actions_and_params(self) -> None:
        self.assertFalse(gui_actions.preview_gui_action("delete_all")["ok"])
        self.assertFalse(gui_actions.preview_gui_action("click", x="10", y=20)["ok"])
        self.assertTrue(gui_actions.preview_gui_action("click", x=100, y=200)["ok"])
        self.assertFalse(gui_actions.preview_gui_action("type", text="")["ok"])
        self.assertTrue(gui_actions.preview_gui_action("hotkey", keys=["ctrl", "s"])["ok"])

    def test_execute_requires_approval_and_handles_missing_pyautogui(self) -> None:
        denied = gui_actions.execute_gui_action("click", approved=False, x=10, y=10)
        self.assertFalse(denied["ok"])
        self.assertIn("approval", denied["error"].lower())

        with patch.object(gui_actions, "_load_pyautogui", return_value=(None, "PyAutoGUI is not installed.")):
            missing = gui_actions.execute_gui_action("click", approved=True, x=10, y=10)
        self.assertFalse(missing["ok"])
        self.assertIn("not installed", missing["error"].lower())

    def test_execute_checks_bounds_and_runs_mocked(self) -> None:
        fake_pag = MagicMock()
        fake_pag.size.return_value = SimpleNamespace(width=1280, height=720)
        with patch.object(gui_actions, "_load_pyautogui", return_value=(fake_pag, None)):
            oob = gui_actions.execute_gui_action("click", approved=True, x=2000, y=100)
            self.assertFalse(oob["ok"])
            self.assertIn("outside screen bounds", oob["error"].lower())

            ok = gui_actions.execute_gui_action("click", approved=True, x=200, y=150)
            self.assertTrue(ok["ok"])
            fake_pag.click.assert_called_once_with(200, 150)


class PlaybookTests(unittest.TestCase):
    def test_crud_redaction_and_markdown_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "playbooks.json"
            defaults = playbooks.list_playbooks(path=store)
            self.assertGreaterEqual(len(defaults), 3)

            dummy_key = "AIza" + "PbDummy000" * 3
            saved = playbooks.save_playbook(
                "My Custom Flow!",
                f"Uses {dummy_key}",
                [{"tool": "list_files", "arg": ""}, {"tool": "read_file", "arg": "README.md"}],
                tags=["QA", "Custom"],
                path=store,
            )
            self.assertTrue(saved["ok"])
            self.assertNotIn(dummy_key, saved["playbook"]["description"])
            self.assertIn("[REDACTED_API_KEY]", saved["playbook"]["description"])

            fetched = playbooks.get_playbook("my_custom_flow", path=store)
            self.assertIsNotNone(fetched)
            self.assertEqual(len(fetched["steps"]), 2)

            md = playbooks.export_playbooks_markdown(path=store)
            self.assertIn("my_custom_flow", md)

            deleted = playbooks.delete_playbook("my_custom_flow", path=store)
            self.assertTrue(deleted["ok"])
            self.assertIsNone(playbooks.get_playbook("my_custom_flow", path=store))


class PlannerTests(unittest.TestCase):
    def test_parse_plan_json_and_fallback(self) -> None:
        parsed = planner._parse_plan_json(
            '```json\n[{"tool": "list_files", "arg": ""}, {"tool": "bogus", "arg": "x"}]\n```'
        )
        self.assertEqual(parsed, [{"tool": "list_files", "arg": ""}])
        self.assertEqual(planner._parse_plan_json("not json"), [])

        fb = planner._fallback_plan("Check my screen and project structure")
        tools = {s["tool"] for s in fb}
        self.assertIn("analyze_screen", tools)
        self.assertIn("list_files", tools)

    def test_run_plan_executes_read_only_and_queues_mutating_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "hello.py").write_text("print('hi')\n", encoding="utf-8")

            fake_llm = MagicMock()
            fake_llm.invoke.side_effect = [
                SimpleNamespace(
                    content=(
                        '[{"tool": "list_files", "arg": ""}, '
                        '{"tool": "read_file", "arg": "hello.py"}, '
                        '{"tool": "run_command", "arg": "Write-Output 1"}]'
                    )
                ),
                SimpleNamespace(content="Inspected hello.py; run_command awaits approval."),
            ]
            with patch.object(planner, "get_llm", return_value=fake_llm):
                res = planner.run_plan("Inspect hello.py and run output", root=root)

            self.assertTrue(res["ok"])
            self.assertEqual(len(res["results"]), 3)
            self.assertEqual(res["results"][0]["status"], "done")
            self.assertEqual(res["results"][1]["status"], "done")
            self.assertEqual(res["results"][2]["status"], "awaiting_approval")
            self.assertEqual(len(res["pending_approvals"]), 1)
            self.assertEqual(res["pending_approvals"][0]["tool"], "run_command")


class BenchmarkAndDashboardTests(unittest.TestCase):
    def test_offline_benchmark_passes_100_percent(self) -> None:
        result = benchmark.run_benchmark()
        self.assertEqual(result["passed"], result["total"], f"Failed: {result['failed_cases']}")
        self.assertEqual(result["score_pct"], 100.0)
        self.assertIn("phase3", result["by_category"])
        self.assertIn("phase4", result["by_category"])

    def test_eval_dashboard_renders_without_exceptions(self) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(PROJECT_ROOT / "app" / "eval_dashboard.py"), default_timeout=20)
        at.run()
        self.assertEqual(len(at.exception), 0, f"Dashboard raised: {at.exception}")


if __name__ == "__main__":
    unittest.main()
