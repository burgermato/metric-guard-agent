"""Verify that the 11-category (33-case) statistical guardrail Eval suite passes 100% for MetricGuard."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from run_eval import run_benchmark  # noqa: E402


class TestEvalSuite(unittest.TestCase):
    def test_metric_guard_passes_all_33_guardrail_cases(self) -> None:
        summary = run_benchmark(write_outputs=False)
        self.assertEqual(summary["total_cases"], 33)
        self.assertEqual(summary["metric_guard_passed"], 33)
        self.assertEqual(summary["metric_guard_pass_rate"], 1.0)
        self.assertEqual(len(summary["by_category"]), 11)
        self.assertLess(summary["global_zscore_pass_rate"], 0.25)
        self.assertLess(summary["rolling7_pass_rate"], 0.35)


if __name__ == "__main__":
    unittest.main()
