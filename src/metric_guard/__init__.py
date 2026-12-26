"""MetricGuard: Deterministic statistical guardrails for metric anomaly analysis."""

__version__ = "0.2.0"

from .data_adapter import CSVDataAdapter, SQLiteRetailAdapter
from .engine import (
    RULE_VERSION,
    analyze_series,
    audit_non_additive_period,
    compute_evidence_sha256,
    factor_decomposition,
    lmdi_three_factor_decomposition,
    robust_baseline_signal,
    scan_series,
)
from .report import build_human_review_stub, render_markdown_report

__all__ = [
    "__version__",
    "RULE_VERSION",
    "CSVDataAdapter",
    "SQLiteRetailAdapter",
    "analyze_series",
    "audit_non_additive_period",
    "build_human_review_stub",
    "compute_evidence_sha256",
    "factor_decomposition",
    "lmdi_three_factor_decomposition",
    "render_markdown_report",
    "robust_baseline_signal",
    "scan_series",
]
