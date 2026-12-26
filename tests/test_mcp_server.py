"""End-to-end JSON-RPC 2.0 protocol tests for the MetricGuard MCP Server."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from metric_guard.mcp_server import MetricGuardMCPServer  # noqa: E402
from metric_guard.sample_data import build_demo_dataset  # noqa: E402


class TestMCPServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.demo = build_demo_dataset(cls._tmp.name, seed=202604)
        cls.db_path = Path(cls.demo["db_path"])
        cls.server = MetricGuardMCPServer(default_db=cls.db_path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_initialize_tools_and_resources(self) -> None:
        init_res = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}
        )
        assert init_res is not None
        self.assertEqual(init_res["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(init_res["result"]["serverInfo"]["name"], "metric-guard-mcp")

        # Notification returns None
        self.assertIsNone(
            self.server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )

        tools_res = self.server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert tools_res is not None
        tool_names = {t["name"] for t in tools_res["result"]["tools"]}
        self.assertEqual(
            tool_names,
            {
                "inspect_dataset",
                "scan_anomalies",
                "analyze_anomaly",
                "analyze_csv_anomaly",
                "get_operational_clues",
                "render_review_report",
            },
        )

        res_list = self.server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
        assert res_list is not None
        uris = {r["uri"] for r in res_list["result"]["resources"]}
        self.assertIn("metric-guard://skill/SKILL.md", uris)

        read_skill = self.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "resources/read",
                "params": {"uri": "metric-guard://skill/SKILL.md"},
            }
        )
        assert read_skill is not None
        self.assertIn("MetricGuard", read_skill["result"]["contents"][0]["text"])

    def test_stdio_subprocess_roundtrip(self) -> None:
        """Spawn the actual MCP Server subprocess over stdin/stdout and run real tool calls."""
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "inspect_dataset", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "render_review_report", "arguments": {"target_date": "2026-06-11", "metric": "gmv"}},
            },
        ]
        stdin_text = "\n".join(json.dumps(r) for r in requests) + "\n"
        env = {"PYTHONPATH": str(SRC_DIR)}
        proc = subprocess.run(
            [sys.executable, "-m", "metric_guard.mcp_server", "--db", str(self.db_path)],
            input=stdin_text,
            text=True,
            capture_output=True,
            env=env,
            check=True,
        )
        responses = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
        self.assertEqual(len(responses), 3)
        self.assertEqual(responses[0]["id"], 1)
        self.assertFalse(responses[1]["result"]["isError"])
        self.assertEqual(responses[1]["result"]["structuredContent"]["audit"]["missing_calendar_dates"], ["2026-06-18"])
        report_md = responses[2]["result"]["content"][0]["text"]
        self.assertIn("MiniProgram", report_md)
        self.assertIn("pending_human_review", report_md)


if __name__ == "__main__":
    unittest.main()
