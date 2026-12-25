"""Offline tests for Phase 6: Read Aloud helper, RAG quality harness & UI."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from evals import rag_eval


def _load_strip_fn():
    """Extract _strip_markdown_for_speech from app/ui.py without executing Streamlit top-level."""
    source = (PROJECT_ROOT / "app" / "ui.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_strip_markdown_for_speech":
            mod = ast.Module(body=[node], type_ignores=[])
            ns = {"re": __import__("re")}
            exec(compile(mod, "<ui>", "exec"), ns)
            return ns["_strip_markdown_for_speech"]
    raise AssertionError("_strip_markdown_for_speech not found in app/ui.py")


class Phase6Tests(unittest.TestCase):
    def test_strip_markdown_for_speech_cleans_code_and_links(self) -> None:
        strip_fn = _load_strip_fn()
        raw = "# Title\nSee [DevMind](https://example.com) and `x = 1`.\n```python\nprint(1)\n```"
        cleaned = strip_fn(raw)
        self.assertIn("Title", cleaned)
        self.assertIn("DevMind", cleaned)
        self.assertIn("Code block omitted.", cleaned)
        self.assertNotIn("https://example.com", cleaned)
        self.assertNotIn("```", cleaned)

    def test_rag_eval_harness_passes_perfect_scores(self) -> None:
        res = rag_eval.run_rag_eval(k=2)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["hit_at_k"], 1.0)
        self.assertEqual(res["citation_precision"], 1.0)
        self.assertTrue(res["zero_hallucination"])

    def test_ui_renders_cleanly_with_read_aloud(self) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(PROJECT_ROOT / "app" / "ui.py"), default_timeout=20)
        at.run()
        self.assertEqual(len(at.exception), 0, f"UI raised: {at.exception}")


if __name__ == "__main__":
    unittest.main()
