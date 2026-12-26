"""Command-line interface for MetricGuard."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .data_adapter import RETAIL_DIMENSIONS, RETAIL_METRICS, SQLiteRetailAdapter
from .engine import analyze_series
from .mcp_server import DEFAULT_DB_PATH, MetricGuardMCPServer
from .report import render_markdown_report
from .sample_data import build_demo_dataset


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="metric-guard",
        description="Deterministic statistical guardrails for metric anomaly diagnosis.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("build-demo", help="Generate the synthetic retail benchmark SQLite DB & CSV.")
    p_demo.add_argument("--out-dir", default=str(DEFAULT_DB_PATH.parent))
    p_demo.add_argument("--seed", type=int, default=202604)

    p_inspect = sub.add_parser("inspect", help="Read-only schema & data quality audit.")
    p_inspect.add_argument("--db", default=str(DEFAULT_DB_PATH))

    p_scan = sub.add_parser("scan", help="Scan a metric for statistical anomaly candidates.")
    p_scan.add_argument("--db", default=str(DEFAULT_DB_PATH))
    p_scan.add_argument("--metric", choices=sorted(RETAIL_METRICS), default="gmv")
    p_scan.add_argument("--start-date", default=None)
    p_scan.add_argument("--end-date", default=None)

    p_analyze = sub.add_parser("analyze", help="Analyze a target date and render Markdown report.")
    p_analyze.add_argument("--db", default=str(DEFAULT_DB_PATH))
    p_analyze.add_argument("--date", required=True, help="Target date (YYYY-MM-DD).")
    p_analyze.add_argument("--metric", choices=sorted(RETAIL_METRICS), default="gmv")
    p_analyze.add_argument("--dimensions", nargs="*", default=list(RETAIL_DIMENSIONS))
    p_analyze.add_argument("--out-md", default=None, help="Optional output path for Markdown report.")
    p_analyze.add_argument("--out-json", default=None, help="Optional output path for evidence JSON.")

    p_json = sub.add_parser("analyze-json", help="Run schema-independent analysis on standardized JSON.")
    p_json.add_argument("--input", required=True)
    p_json.add_argument("--output", required=True)

    p_mcp = sub.add_parser("mcp", help="Start the stdio MCP Server.")
    p_mcp.add_argument("--db", default=str(DEFAULT_DB_PATH))

    args = parser.parse_args(argv)

    if args.command == "build-demo":
        info = build_demo_dataset(args.out_dir, seed=args.seed)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    if args.command == "inspect":
        info = SQLiteRetailAdapter(args.db).inspect_dataset()
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    if args.command == "scan":
        res = SQLiteRetailAdapter(args.db).scan(
            metric=args.metric,
            start_date=args.start_date,
            end_date=args.end_date,
        )
        print(
            json.dumps(
                {
                    "metric": res["metric"],
                    "summary": res["summary"],
                    "candidates": res["candidates"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "analyze":
        evidence = SQLiteRetailAdapter(args.db).analyze(
            target_date=args.date,
            metric=args.metric,
            dimensions=args.dimensions,
        )
        md = render_markdown_report(evidence)
        if args.out_json:
            Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out_json).write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        if args.out_md:
            Path(args.out_md).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out_md).write_text(md, encoding="utf-8")
        else:
            print(md)
        return

    if args.command == "analyze-json":
        payload = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
        evidence = analyze_series(payload)
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        print(str(out_path))
        return

    if args.command == "mcp":
        MetricGuardMCPServer(default_db=args.db).serve_stdio()


if __name__ == "__main__":
    main()
