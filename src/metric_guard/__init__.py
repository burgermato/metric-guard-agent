"""MetricGuard: Deterministic statistical guardrails for metric anomaly analysis."""

__version__ = "0.2.0"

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

__all__ = [
    "__version__",
    "RULE_VERSION",
    "analyze_series",
    "audit_non_additive_period",
    "compute_evidence_sha256",
    "factor_decomposition",
    "lmdi_three_factor_decomposition",
    "robust_baseline_signal",
    "scan_series",
]
