"""Unit tests for read-only SQLite and CSV data adapters (including LMDI, Robust Masking, Exact Period Audit)."""

from __future__ import annotations

from contextlib import closing
import csv
from datetime import date, timedelta
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from metric_guard.data_adapter import CSVDataAdapter, SQLiteRetailAdapter  # noqa: E402
from metric_guard.sample_data import build_demo_dataset  # noqa: E402


class TestAdapters(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.demo = build_demo_dataset(cls._tmp.name, seed=202604)
        cls.db_path = Path(cls.demo["db_path"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_sqlite_readonly_audit_and_all_five_scenarios(self) -> None:
        adapter = SQLiteRetailAdapter(self.db_path)
        info = adapter.inspect_dataset()
        self.assertEqual(info["audit"]["missing_calendar_dates"], ["2026-06-18"])
        self.assertGreater(info["audit"]["unknown_customer_tier_ratio"], 0.03)
        self.assertEqual(info["audit"]["duplicate_order_id_count"], 0)

        # Scenario 1: 2026-05-16 volume/user-driven surge + LMDI 3-factor exactness
        ev_vol = adapter.analyze("2026-05-16", metric="gmv")
        self.assertEqual(ev_vol["signal"]["status"], "candidate")
        self.assertEqual(ev_vol["signal"]["direction"], "up")
        self.assertGreater(ev_vol["factor_decomposition"]["volume_contribution_rate"], 0.70)
        self.assertAlmostEqual(ev_vol["lmdi_decomposition"]["reconciliation_error"], 0.0, places=6)
        self.assertGreater(ev_vol["lmdi_decomposition"]["factors"]["users"]["contribution_rate"], 0.65)

        # Scenario 2: 2026-06-03 AOV-driven surge
        ev_aov = adapter.analyze("2026-06-03", metric="gmv")
        self.assertEqual(ev_aov["signal"]["status"], "candidate")
        self.assertGreater(ev_aov["lmdi_decomposition"]["factors"]["aov"]["contribution_rate"], 0.85)
        self.assertAlmostEqual(ev_aov["lmdi_decomposition"]["reconciliation_error"], 0.0, places=6)

        # Scenario 3: 2026-06-11 MiniProgram localized outage
        ev_drop = adapter.analyze("2026-06-11", metric="gmv")
        self.assertEqual(ev_drop["signal"]["status"], "candidate")
        self.assertEqual(ev_drop["signal"]["direction"], "down")
        top_channel = ev_drop["contributions"]["channel"]["rows"][0]
        self.assertEqual(top_channel["segment"], "MiniProgram")
        self.assertGreater(top_channel["signed_contribution_rate"], 0.80)

        # Scenario 4: 2026-06-18 unobserved missing date
        ev_miss = adapter.analyze("2026-06-18", metric="gmv")
        self.assertEqual(ev_miss["signal"]["status"], "unobserved")
        self.assertIsNone(ev_miss["signal"]["is_anomaly"])

        # Scenario 5: 2026-06-20 masked drop caught by Robust MAD contamination guard
        ev_mask = adapter.analyze("2026-06-20", metric="gmv")
        self.assertFalse(ev_mask["signal"]["is_anomaly"])
        self.assertTrue(ev_mask["robust_signal"]["is_anomaly"])
        self.assertEqual(ev_mask["robust_signal"]["agreement"], "masked_by_baseline_outlier")
        self.assertIn("2026-05-16", ev_mask["robust_signal"]["baseline_contamination"]["outlier_dates"])

    def test_exact_period_sql_audit_for_non_additive_metrics(self) -> None:
        adapter = SQLiteRetailAdapter(self.db_path)
        ev_users = adapter.analyze("2026-06-11", metric="active_customers")
        w7 = ev_users["exact_period_audit"]["last_7_vs_previous_7"]
        m1 = ev_users["exact_period_audit"]["last_complete_month_vs_previous"]
        self.assertEqual(w7["status"], "observed")
        self.assertGreater(w7["current_bias_rate"], 0.15)  # naive sum overcounts repeat users
        self.assertEqual(m1["status"], "observed")
        self.assertGreater(m1["current_bias_rate"], 1.0)  # monthly overcount > 100%

        ev_aov = adapter.analyze("2026-06-11", metric="aov")
        self.assertEqual(ev_aov["exact_period_audit"]["last_7_vs_previous_7"]["status"], "observed")
        self.assertEqual(ev_aov["exact_period_audit"]["last_complete_month_vs_previous"]["status"], "observed")

        # Window crossing missing 2026-06-18 must refuse period comparison
        ev_after_miss = adapter.analyze("2026-06-20", metric="active_customers")
        self.assertEqual(ev_after_miss["exact_period_audit"]["last_7_vs_previous_7"]["status"], "unobserved_days")

    def test_sqlite_rejects_invalid_dimension(self) -> None:
        adapter = SQLiteRetailAdapter(self.db_path)
        with self.assertRaises(ValueError):
            adapter.analyze("2026-05-16", metric="gmv", dimensions=["channel; DROP TABLE orders;"])

    def test_sqlite_connection_is_strictly_readonly(self) -> None:
        adapter = SQLiteRetailAdapter(self.db_path)
        with closing(adapter._connect_readonly()) as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM orders WHERE 1=0")

    def test_csv_adapter_unknown_preservation_and_lmdi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "custom_daily.csv"
            start = date(2026, 1, 1)
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["day", "revenue", "orders", "users"])
                for i in range(73):
                    d = (start + timedelta(days=i)).isoformat()
                    if d == "2026-03-14":
                        writer.writerow([d, 1500.0, 45, 36])
                    else:
                        writer.writerow([d, 500.0 + (i % 3) * 5, 20, 18])
            adapter = CSVDataAdapter(
                csv_path=csv_path,
                date_col="day",
                metric_col="revenue",
                metric_unit="CNY",
                metric_kind="additive",
                volume_col="orders",
                users_col="users",
            )
            ev = adapter.analyze("2026-03-14")
            self.assertEqual(ev["signal"]["status"], "candidate")
            self.assertEqual(ev["lmdi_decomposition"]["status"], "observed")
            self.assertAlmostEqual(ev["lmdi_decomposition"]["reconciliation_error"], 0.0, places=8)


if __name__ == "__main__":
    unittest.main()
