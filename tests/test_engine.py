"""Unit tests for the deterministic statistical engine (Parametric, Robust MAD, LMDI-I, Period Audit)."""

from __future__ import annotations

from datetime import date, timedelta
import math
from pathlib import Path
import sys
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from metric_guard.engine import (  # noqa: E402
    analyze_series,
    audit_non_additive_period,
    compute_evidence_sha256,
    factor_decomposition,
    lmdi_three_factor_decomposition,
    scan_series,
)


def _weekly_dates(count: int, start: str = "2026-01-03") -> list[str]:
    base = date.fromisoformat(start)
    return [(base + timedelta(weeks=i)).isoformat() for i in range(count)]


class TestEngine(unittest.TestCase):
    def test_same_weekday_2sigma_and_past_only(self) -> None:
        dates = _weekly_dates(10)
        vals = [100.0, 102.0, 98.0, 101.0, 99.0, 100.0, 103.0, 97.0, 130.0, 9999.0]
        payload = {
            "target_date": dates[8],
            "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
            "series": [{"date": d, "value": v} for d, v in zip(dates, vals)],
        }
        res = analyze_series(payload)
        sig = res["signal"]
        self.assertEqual(sig["status"], "candidate")
        self.assertTrue(sig["is_anomaly"])
        self.assertTrue(sig["baseline_is_past_only"])
        self.assertEqual(sig["baseline_dates"], dates[:8])
        self.assertAlmostEqual(sig["mean"], 100.0, places=9)
        self.assertEqual(res["robust_signal"]["agreement"], "both_candidate")
        self.assertFalse(res["robust_signal"]["baseline_contamination"]["detected"])
        self.assertEqual(res["review_status"], "pending_human_review")
        self.assertEqual(res["evidence_sha256"], compute_evidence_sha256(res))

    def test_robust_mad_catches_baseline_contamination_masking(self) -> None:
        dates = _weekly_dates(9)
        # 1 historical +85% promo outlier on dates[4] inflates std and masks a real -24% drop on dates[8]
        vals = [1000.0, 1015.0, 985.0, 1010.0, 1850.0, 995.0, 1005.0, 990.0, 760.0]
        res = analyze_series(
            {
                "target_date": dates[8],
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": [{"date": d, "value": v} for d, v in zip(dates, vals)],
            }
        )
        self.assertFalse(res["signal"]["is_anomaly"])  # masked in parametric 2-sigma
        rob = res["robust_signal"]
        self.assertTrue(rob["is_anomaly"])
        self.assertEqual(rob["direction"], "down")
        self.assertEqual(rob["agreement"], "masked_by_baseline_outlier")
        self.assertTrue(rob["baseline_contamination"]["detected"])
        self.assertEqual(rob["baseline_contamination"]["outlier_dates"], [dates[4]])
        self.assertGreater(rob["baseline_contamination"]["std_inflation_ratio"], 5.0)

    def test_symmetric_factor_decomposition_reconciles_to_zero(self) -> None:
        dec = factor_decomposition(
            current_volume=150.0,
            current_total=48000.0,
            baseline_volumes=[100.0, 102.0, 98.0, 100.0],
            baseline_totals=[30000.0, 31000.0, 29000.0, 30000.0],
        )
        self.assertEqual(dec["status"], "observed")
        self.assertAlmostEqual(dec["reconciliation_error"], 0.0, places=9)
        self.assertGreater(dec["volume_contribution_rate"], 0.85)

    def test_lmdi_three_factor_exact_zero_residual_and_domain_guard(self) -> None:
        dec = lmdi_three_factor_decomposition(
            current_users=140.0,
            current_orders=210.0,
            current_total=53550.0,
            baseline_users=[100.0, 100.0, 100.0, 100.0],
            baseline_orders=[120.0, 120.0, 120.0, 120.0],
            baseline_totals=[36000.0, 36000.0, 36000.0, 36000.0],
        )
        self.assertEqual(dec["status"], "observed")
        self.assertAlmostEqual(dec["reconciliation_error"], 0.0, places=9)
        total_eff = sum(dec["factors"][k]["effect"] for k in ("users", "frequency", "aov"))
        self.assertAlmostEqual(total_eff, 53550.0 - 36000.0, places=9)
        self.assertGreater(dec["factors"]["users"]["effect"], 0.0)
        self.assertGreater(dec["factors"]["frequency"]["effect"], 0.0)
        self.assertLess(dec["factors"]["aov"]["effect"], 0.0)

        # Identical total limit S1 == S0 must not divide by zero
        dec_same = lmdi_three_factor_decomposition(100.0, 120.0, 36000.0, [100.0], [120.0], [36000.0])
        self.assertEqual(dec_same["status"], "observed")
        self.assertAlmostEqual(dec_same["reconciliation_error"], 0.0, places=9)

        # Zero users domain guard
        dec_zero = lmdi_three_factor_decomposition(0.0, 0.0, 0.0, [100.0], [120.0], [36000.0])
        self.assertEqual(dec_zero["status"], "undefined_positive_domain")

    def test_audit_non_additive_period_bias_and_missing(self) -> None:
        cur = ["2026-06-05", "2026-06-06"]
        prev = ["2026-06-03", "2026-06-04"]
        res = audit_non_additive_period("distinct_count", cur, prev, set(cur + prev), 100.0, 90.0, 140.0, 120.0)
        self.assertEqual(res["status"], "observed")
        self.assertAlmostEqual(res["current_bias_rate"], 0.40, places=9)

        res_miss = audit_non_additive_period("distinct_count", cur, prev, {"2026-06-03", "2026-06-04", "2026-06-05"}, 100.0, 90.0, 140.0, 120.0)
        self.assertEqual(res_miss["status"], "unobserved_days")
        self.assertEqual(res_miss["missing_dates"], ["2026-06-06"])

    def test_factor_decomposition_zero_denominator_guard(self) -> None:
        dec = factor_decomposition(0.0, 0.0, [10.0, 10.0], [100.0, 100.0])
        self.assertEqual(dec["status"], "undefined_denominator")

    def test_dimension_reconciliation_rejects_missing_unknown(self) -> None:
        dates = _weekly_dates(9)
        series = [{"date": d, "value": 1000.0 + (i % 2) * 10.0} for i, d in enumerate(dates[:-1])]
        series.append({"date": dates[-1], "value": 1500.0})
        slices = [
            {"date": r["date"], "dimension": "channel", "segment": "App", "value": r["value"] * 0.8}
            for r in series
        ]
        with self.assertRaises(ValueError):
            analyze_series(
                {
                    "target_date": dates[-1],
                    "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                    "series": series,
                    "slices": slices,
                }
            )

    def test_non_additive_protections(self) -> None:
        start = date(2026, 1, 1)
        series = [{"date": (start + timedelta(days=i)).isoformat(), "value": 500.0 + i} for i in range(75)]
        res = analyze_series(
            {
                "target_date": "2026-03-14",
                "metric": {"name": "DAU", "unit": "users", "kind": "distinct_count"},
                "series": series,
                "slices": [{"date": "2026-03-14", "dimension": "channel", "segment": "App", "value": 300.0}],
            }
        )
        self.assertEqual(res["trends"]["last_7_vs_previous_7"]["status"], "requires_period_distinct_or_components")
        self.assertEqual(res["contributions"]["status"], "not_additive_requires_source_analysis")

    def test_scan_series_counts(self) -> None:
        start = date(2026, 1, 1)
        series = []
        for i in range(65):
            d = (start + timedelta(days=i)).isoformat()
            if d == "2026-03-01":
                continue
            series.append({"date": d, "value": 100.0 + (i % 5)})
        scanned = scan_series({"name": "GMV", "unit": "CNY", "kind": "additive"}, series)
        self.assertEqual(scanned["summary"]["unobserved_days"], 1)
        self.assertEqual(scanned["summary"]["total_calendar_days"], 65)
        self.assertTrue(math.isfinite(scanned["points"][-1]["mean"]))


if __name__ == "__main__":
    unittest.main()
