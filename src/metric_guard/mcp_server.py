"""Zero-dependency Model Context Protocol (MCP) Server over stdio (JSON-RPC 2.0).

Exposes 6 read-only deterministic analytics tools and the bundled Agent Skill resources,
allowing Claude Desktop, Cursor, Codex, or Antigravity to run auditable anomaly diagnosis
without raw SQL concatenation or LLM mental arithmetic.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

from . import __version__
from .data_adapter import (
    RETAIL_DIMENSIONS,
    RETAIL_METRICS,
    CSVDataAdapter,
    SQLiteRetailAdapter,
)
from .report import build_human_review_stub, render_markdown_report

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = REPO_ROOT / "data" / "demo_retail.db"
SKILL_DIR = REPO_ROOT / "skill"


def _skill_resources() -> dict[str, tuple[str, str, Path]]:
    return {
        "metric-guard://skill/SKILL.md": (
            "MetricGuard Agent Skill Entry",
            "Five-step anomaly analysis SOP with deterministic guardrails and human review.",
            SKILL_DIR / "SKILL.md",
        ),
        "metric-guard://skill/analysis-rules.md": (
            "Statistical Guardrail Rules",
            "Same-weekday 2-sigma rules, non-additive metric protection, and reconciliation math.",
            SKILL_DIR / "references" / "analysis-rules.md",
        ),
        "metric-guard://skill/data-adaptation.md": (
            "Read-Only Data Adaptation Spec",
            "Schema discovery, parameterized queries, and LEFT JOIN preservation audit rules.",
            SKILL_DIR / "references" / "data-adaptation.md",
        ),
        "metric-guard://skill/report-template.md": (
            "Evidence Report Template",
            "Auditable report structure with pending_human_review sign-off contract.",
            SKILL_DIR / "references" / "report-template.md",
        ),
    }


TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "inspect_dataset",
        "description": (
            "Read-only audit of the retail SQLite dataset: tables, date coverage, "
            "missing calendar days, duplicate order check, and UNKNOWN segment ratio."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "db_path": {
                    "type": "string",
                    "description": "Optional path to a MetricGuard-compatible SQLite database. Defaults to bundled demo_retail.db.",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "scan_anomalies",
        "description": (
            "Scan a date range using past-only same-weekday 2-sigma baselines (ddof=1). "
            "Returns ranked statistical candidates, unobserved days, and summary counts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "metric": {
                    "type": "string",
                    "enum": sorted(RETAIL_METRICS.keys()),
                    "default": "gmv",
                    "description": "Metric to scan (gmv, orders, active_customers, aov).",
                },
                "start_date": {"type": "string", "description": "Optional ISO start date (YYYY-MM-DD)."},
                "end_date": {"type": "string", "description": "Optional ISO end date (YYYY-MM-DD)."},
                "sigma": {"type": "number", "default": 2.0, "description": "Sigma multiplier (> 0)."},
                "weeks": {"type": "integer", "default": 8, "description": "Same-weekday lookback weeks (2-52)."},
                "min_observations": {
                    "type": "integer",
                    "default": 6,
                    "description": "Minimum past same-weekday observations required (2-weeks).",
                },
                "db_path": {"type": "string", "description": "Optional custom SQLite DB path."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "analyze_anomaly",
        "description": (
            "Run full deterministic anomaly diagnosis for a target date: dual parametric 2-sigma & "
            "robust Median+MAD baseline contamination check, weekly & monthly trends, exact SQL period audit "
            "for non-additive metrics, strictly reconciled dimension contributions, exact LMDI 3-factor "
            "(GMV = Users * Frequency * AOV) & symmetric 2-factor decomposition, operational clues, and SQL trace."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_date": {
                    "type": "string",
                    "description": "Target analysis date in ISO format (YYYY-MM-DD).",
                },
                "metric": {
                    "type": "string",
                    "enum": sorted(RETAIL_METRICS.keys()),
                    "default": "gmv",
                },
                "dimensions": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(RETAIL_DIMENSIONS)},
                    "description": "Dimensions to decompose for additive metrics.",
                },
                "sigma": {"type": "number", "default": 2.0},
                "robust_sigma": {"type": "number", "default": 3.0},
                "weeks": {"type": "integer", "default": 8},
                "min_observations": {"type": "integer", "default": 6},
                "db_path": {"type": "string"},
            },
            "required": ["target_date"],
            "additionalProperties": False,
        },
    },
    {
        "name": "analyze_csv_anomaly",
        "description": (
            "Run schema-agnostic, read-only anomaly diagnosis on any local CSV file. "
            "Preserves blank dimension values as UNKNOWN, enforces non-additive metric rules, "
            "and optionally computes symmetric factor decomposition when volume_col is provided."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "csv_path": {"type": "string", "description": "Absolute or relative path to the CSV file."},
                "target_date": {"type": "string", "description": "Target ISO date (YYYY-MM-DD)."},
                "date_col": {"type": "string", "description": "Column name containing ISO dates."},
                "metric_col": {"type": "string", "description": "Numeric column name for the target metric."},
                "metric_kind": {
                    "type": "string",
                    "enum": ["additive", "ratio", "distinct_count"],
                    "default": "additive",
                },
                "metric_unit": {"type": "string", "default": "unit"},
                "dimension_cols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional dimension columns for additive reconciliation.",
                },
                "volume_col": {
                    "type": "string",
                    "description": "Optional volume column (e.g. orders) for symmetric S = N * A decomposition.",
                },
                "sigma": {"type": "number", "default": 2.0},
            },
            "required": ["csv_path", "target_date", "date_col", "metric_col"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_operational_clues",
        "description": (
            "Retrieve contemporaneous marketing campaigns, product launches, or incident logs for a date. "
            "Returned items are explicitly flagged as correlational clues pending human verification."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_date": {"type": "string", "description": "Target ISO date (YYYY-MM-DD)."},
                "db_path": {"type": "string"},
            },
            "required": ["target_date"],
            "additionalProperties": False,
        },
    },
    {
        "name": "render_review_report",
        "description": (
            "Run deterministic anomaly analysis and render an auditable Markdown report "
            "with an evidence-hashed pending_human_review JSON sign-off block."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_date": {"type": "string", "description": "Target ISO date (YYYY-MM-DD)."},
                "metric": {
                    "type": "string",
                    "enum": sorted(RETAIL_METRICS.keys()),
                    "default": "gmv",
                },
                "dimensions": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(RETAIL_DIMENSIONS)},
                },
                "db_path": {"type": "string"},
            },
            "required": ["target_date"],
            "additionalProperties": False,
        },
    },
]


class MetricGuardMCPServer:
    """Stateless JSON-RPC 2.0 handler implementing the MCP server protocol."""

    def __init__(self, default_db: str | Path | None = None) -> None:
        env_db = os.environ.get("METRIC_GUARD_DB")
        self.default_db = Path(default_db or env_db or DEFAULT_DB_PATH).resolve()

    def _adapter(self, args: dict[str, Any]) -> SQLiteRetailAdapter:
        db = Path(args["db_path"]).resolve() if args.get("db_path") else self.default_db
        return SQLiteRetailAdapter(db)

    def _baseline_cfg(self, args: dict[str, Any]) -> dict[str, Any]:
        cfg: dict[str, Any] = {}
        for key in ("weeks", "min_observations", "sigma", "robust_sigma"):
            if key in args and args[key] is not None:
                cfg[key] = args[key]
        return cfg

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        args = arguments or {}
        try:
            if name == "inspect_dataset":
                payload = self._adapter(args).inspect_dataset()
                return self._tool_ok(payload)

            if name == "scan_anomalies":
                payload = self._adapter(args).scan(
                    metric=args.get("metric", "gmv"),
                    start_date=args.get("start_date"),
                    end_date=args.get("end_date"),
                    baseline=self._baseline_cfg(args),
                )
                # Keep MCP response concise by omitting full per-day control chart array unless needed
                compact = {
                    "rule_version": payload["rule_version"],
                    "metric": payload["metric"],
                    "date_range": payload["date_range"],
                    "summary": payload["summary"],
                    "candidates": payload["candidates"],
                    "unobserved_dates": [p["date"] for p in payload["points"] if p["status"] == "unobserved"],
                    "query_trace": payload["query_trace"],
                }
                return self._tool_ok(compact)

            if name == "analyze_anomaly":
                payload = self._adapter(args).analyze(
                    target_date=args["target_date"],
                    metric=args.get("metric", "gmv"),
                    dimensions=args.get("dimensions"),
                    baseline=self._baseline_cfg(args),
                )
                return self._tool_ok(payload)

            if name == "analyze_csv_anomaly":
                adapter = CSVDataAdapter(
                    csv_path=args["csv_path"],
                    date_col=args["date_col"],
                    metric_col=args["metric_col"],
                    metric_unit=args.get("metric_unit", "unit"),
                    metric_kind=args.get("metric_kind", "additive"),
                    dimension_cols=args.get("dimension_cols"),
                    volume_col=args.get("volume_col"),
                )
                payload = adapter.analyze(
                    target_date=args["target_date"],
                    baseline=self._baseline_cfg(args),
                )
                return self._tool_ok(payload)

            if name == "get_operational_clues":
                payload = self._adapter(args).get_operational_clues(args["target_date"])
                return self._tool_ok(payload)

            if name == "render_review_report":
                evidence = self._adapter(args).analyze(
                    target_date=args["target_date"],
                    metric=args.get("metric", "gmv"),
                    dimensions=args.get("dimensions"),
                )
                markdown = render_markdown_report(evidence)
                return {
                    "content": [{"type": "text", "text": markdown}],
                    "structuredContent": {
                        "markdown": markdown,
                        "human_review_stub": build_human_review_stub(evidence),
                        "evidence_sha256": evidence.get("evidence_sha256"),
                    },
                    "isError": False,
                }

            return {
                "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
                "isError": True,
            }
        except Exception as exc:
            return {
                "content": [{"type": "text", "text": f"Tool execution error ({type(exc).__name__}): {exc}"}],
                "isError": True,
            }

    @staticmethod
    def _tool_ok(payload: dict[str, Any]) -> dict[str, Any]:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": payload,
            "isError": False,
        }

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        msg_id = message.get("id")
        params = message.get("params") or {}

        # Notifications do not receive responses
        if msg_id is None:
            return None

        if method == "initialize":
            requested = params.get("protocolVersion")
            negotiated = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[-1]
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "metric-guard-mcp", "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS_SPEC}}

        if method == "tools/call":
            result = self.call_tool(params.get("name", ""), params.get("arguments"))
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}

        if method == "resources/list":
            resources = [
                {
                    "uri": uri,
                    "name": title,
                    "description": desc,
                    "mimeType": "text/markdown",
                }
                for uri, (title, desc, path) in _skill_resources().items()
                if path.exists()
            ]
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": resources}}

        if method == "resources/read":
            uri = params.get("uri", "")
            catalog = _skill_resources()
            if uri not in catalog or not catalog[uri][2].exists():
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": f"Resource not found: {uri}"},
                }
            text = catalog[uri][2].read_text(encoding="utf-8")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def serve_stdio(self) -> None:
        """Read newline-delimited JSON-RPC messages from stdin and write responses to stdout."""
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue

            response = self.handle_message(msg)
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
                sys.stdout.flush()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the MetricGuard MCP Server over stdio.")
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite retail database (defaults to data/demo_retail.db).",
    )
    args = parser.parse_args(argv)
    server = MetricGuardMCPServer(default_db=args.db)
    server.serve_stdio()


if __name__ == "__main__":
    main()
