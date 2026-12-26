"""Tests for the MCP-backed natural-language Agent orchestrator."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from metric_guard.agent_runner import parse_question, run_agent_session  # noqa: E402
from metric_guard.sample_data import build_demo_dataset  # noqa: E402


class TestAgentRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.demo = build_demo_dataset(cls._tmp.name, seed=202604)
        cls.db_path = Path(cls.demo["db_path"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_parse_chinese_and_iso_questions(self) -> None:
        p1 = parse_question("帮我查一下 6月11日 GMV 为什么暴跌了？")
        self.assertEqual(p1["intent"], "diagnose")
        self.assertEqual(p1["target_date"], "2026-06-11")
        self.assertEqual(p1["metric"], "gmv")

        p2 = parse_question("2026-06-03 GMV 暴涨是订单量拉的还是客单价拉的？")
        self.assertEqual(p2["intent"], "diagnose")
        self.assertEqual(p2["target_date"], "2026-06-03")
        self.assertEqual(p2["metric"], "gmv")

        p3 = parse_question("扫描整个上半年的客单价异动")
        self.assertEqual(p3["intent"], "scan")
        self.assertEqual(p3["metric"], "aov")

    def test_agent_executes_real_mcp_pipeline_for_outage_and_missing(self) -> None:
        res_drop = run_agent_session("查一下 2026-06-11 GMV 暴跌原因", self.db_path)
        self.assertEqual([s["tool"] for s in res_drop["steps"]], [
            "inspect_dataset",
            "analyze_anomaly",
            "get_operational_clues",
            "render_review_report",
        ])
        self.assertTrue(all(not s["is_error"] for s in res_drop["steps"]))
        self.assertIn("MiniProgram", res_drop["summary_markdown"])

        res_miss = run_agent_session("2026-06-18 是不是业务崩盘了？", self.db_path)
        self.assertIn("unobserved", res_miss["summary_markdown"])
        self.assertNotIn("-100%", res_miss["artifacts"]["analysis"]["signal"].get("status", ""))

        res_scan = run_agent_session("扫描整个上半年 GMV 异动", self.db_path)
        self.assertEqual([s["tool"] for s in res_scan["steps"]], ["inspect_dataset", "scan_anomalies"])
        self.assertIn("2026-05-16", res_scan["summary_markdown"])


if __name__ == "__main__":
    unittest.main()
