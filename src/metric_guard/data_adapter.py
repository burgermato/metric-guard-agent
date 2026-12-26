"""Read-only data adapters for SQLite databases and CSV files with query audit tracing."""

from __future__ import annotations

from contextlib import closing
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics
from typing import Any

from .engine import (
    analyze_series,
    audit_non_additive_period,
    calendar_days,
    factor_decomposition,
    lmdi_three_factor_decomposition,
    scan_series,
)

RETAIL_METRICS: dict[str, dict[str, str]] = {
    "gmv": {"name": "GMV (Net Sales)", "unit": "CNY", "kind": "additive"},
    "orders": {"name": "Paid Orders", "unit": "orders", "kind": "additive"},
    "active_customers": {"name": "Active Customers", "unit": "users", "kind": "distinct_count"},
    "aov": {"name": "Average Order Value (AOV)", "unit": "CNY/order", "kind": "ratio"},
}

RETAIL_DIMENSIONS = ("customer_tier", "category", "channel")


def _sha256_rows(rows: Any) -> str:
    encoded = json.dumps(rows, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_iso(value: str) -> str:
    return date.fromisoformat(value.strip()[:10]).isoformat()


class SQLiteRetailAdapter:
    """Strictly read-only SQLite adapter for the MetricGuard retail schema."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        if not self.db_path.exists():
            raise FileNotFoundError(f"SQLite database not found: {self.db_path}")
        self.trace: list[dict[str, Any]] = []

    def _connect_readonly(self) -> sqlite3.Connection:
        uri = f"{self.db_path.as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn

    def _query(
        self,
        template: str,
        sql: str,
        params: tuple[Any, ...] = (),
        max_rows: int = 100000,
    ) -> list[dict[str, Any]]:
        with closing(self._connect_readonly()) as conn:
            cursor = conn.execute(sql, params)
            fetched = cursor.fetchmany(max_rows + 1)
            if len(fetched) > max_rows:
                raise ValueError(f"Query '{template}' exceeded safety limit of {max_rows} rows.")
            rows = [dict(row) for row in fetched]

        self.trace.append(
            {
                "id": f"Q{len(self.trace) + 1}",
                "template": template,
                "sql": " ".join(sql.split()),
                "parameters": list(params),
                "rows": len(rows),
                "result_sha256": _sha256_rows(rows),
            }
        )
        return rows

    def inspect_dataset(self) -> dict[str, Any]:
        """Audit tables, schema, date coverage, missing days, and UNKNOWN ratios."""
        tables = self._query(
            "schema_tables",
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name",
        )
        overview = self._query(
            "orders_audit",
            """
            SELECT
                COUNT(*) AS total_rows,
                COUNT(DISTINCT order_id) AS distinct_orders,
                COUNT(DISTINCT customer_id) AS distinct_customers,
                MIN(order_date) AS min_date,
                MAX(order_date) AS max_date,
                ROUND(SUM(amount), 2) AS total_gmv,
                SUM(CASE WHEN amount <= 0 THEN 1 ELSE 0 END) AS non_positive_rows,
                SUM(CASE WHEN customer_tier = 'UNKNOWN' OR customer_tier IS NULL OR TRIM(customer_tier) = '' THEN 1 ELSE 0 END) AS unknown_customer_tier_rows
            FROM orders
            """,
        )[0]

        observed_days = [
            r["order_date"]
            for r in self._query(
                "observed_dates",
                "SELECT DISTINCT order_date FROM orders ORDER BY order_date",
            )
        ]
        missing_dates: list[str] = []
        if overview["min_date"] and overview["max_date"]:
            cur = date.fromisoformat(overview["min_date"])
            end = date.fromisoformat(overview["max_date"])
            observed_set = set(observed_days)
            while cur <= end:
                iso_d = cur.isoformat()
                if iso_d not in observed_set:
                    missing_dates.append(iso_d)
                cur += timedelta(days=1)

        total_rows = overview["total_rows"] or 0
        unknown_ratio = (
            overview["unknown_customer_tier_rows"] / total_rows if total_rows else 0.0
        )

        return {
            "source_type": "sqlite_readonly",
            "source_name": self.db_path.name,
            "tables": [t["name"] for t in tables],
            "supported_metrics": RETAIL_METRICS,
            "supported_dimensions": list(RETAIL_DIMENSIONS),
            "audit": {
                **overview,
                "observed_days": len(observed_days),
                "missing_calendar_dates": missing_dates,
                "unknown_customer_tier_ratio": round(unknown_ratio, 4),
                "duplicate_order_id_count": total_rows - (overview["distinct_orders"] or 0),
            },
            "query_trace": list(self.trace),
        }

    def fetch_daily_series(
        self,
        metric: str,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query daily aggregates with optional upper date cutoff to prevent future leakage."""
        if metric not in RETAIL_METRICS:
            raise ValueError(f"Unsupported metric '{metric}'. Choose from {sorted(RETAIL_METRICS)}.")

        if end_date:
            cutoff = _parse_iso(end_date)
            rows = self._query(
                "daily_aggregates",
                """
                SELECT
                    order_date AS date,
                    ROUND(SUM(amount), 2) AS gmv,
                    COUNT(DISTINCT order_id) AS orders,
                    COUNT(DISTINCT customer_id) AS active_customers
                FROM orders
                WHERE order_date <= ?
                GROUP BY order_date
                ORDER BY order_date
                """,
                (cutoff,),
            )
        else:
            rows = self._query(
                "daily_aggregates",
                """
                SELECT
                    order_date AS date,
                    ROUND(SUM(amount), 2) AS gmv,
                    COUNT(DISTINCT order_id) AS orders,
                    COUNT(DISTINCT customer_id) AS active_customers
                FROM orders
                GROUP BY order_date
                ORDER BY order_date
                """,
            )

        records: list[dict[str, Any]] = []
        for row in rows:
            if metric == "gmv":
                val = float(row["gmv"])
            elif metric == "orders":
                val = float(row["orders"])
            elif metric == "active_customers":
                val = float(row["active_customers"])
            else:  # aov
                val = float(row["gmv"]) / float(row["orders"]) if row["orders"] else None
            records.append(
                {
                    "date": row["date"],
                    "value": val,
                    "gmv": float(row["gmv"]),
                    "orders": int(row["orders"]),
                    "active_customers": int(row["active_customers"]),
                }
            )
        return records

    def fetch_period_exact_metric(self, metric: str, start: str, end: str) -> float | None:
        """Execute exact SQL period aggregation (COUNT DISTINCT or SUM/COUNT) over [start, end]."""
        row = self._query(
            f"exact_period_{metric}",
            """
            SELECT
                ROUND(SUM(amount), 2) AS gmv,
                COUNT(DISTINCT order_id) AS orders,
                COUNT(DISTINCT customer_id) AS active_customers
            FROM orders
            WHERE order_date >= ? AND order_date <= ?
            """,
            (start, end),
        )[0]
        if metric == "active_customers":
            return float(row["active_customers"] or 0)
        if metric == "aov":
            orders = row["orders"] or 0
            return float(row["gmv"]) / float(orders) if orders > 0 and row["gmv"] is not None else None
        return None

    def build_exact_period_audit(
        self,
        target_date: str,
        metric: str,
        daily_by_date: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Compute exact SQL period truth vs naive daily aggregation bias for non-additive metrics."""
        kind = RETAIL_METRICS[metric]["kind"]
        target = date.fromisoformat(target_date)
        observed = set(daily_by_date.keys())

        last_month_end = target.replace(day=1) - timedelta(days=1)
        last_month_start = last_month_end.replace(day=1)
        prev_month_end = last_month_start - timedelta(days=1)
        prev_month_start = prev_month_end.replace(day=1)

        windows = {
            "last_7_vs_previous_7": (
                calendar_days(target - timedelta(days=6), target),
                calendar_days(target - timedelta(days=13), target - timedelta(days=7)),
            ),
            "last_complete_month_vs_previous": (
                calendar_days(last_month_start, last_month_end),
                calendar_days(prev_month_start, prev_month_end),
            ),
        }

        audit_out: dict[str, Any] = {}
        for label, (cur_days, prev_days) in windows.items():
            missing = [d for d in cur_days + prev_days if d not in observed]
            if missing:
                audit_out[label] = audit_non_additive_period(
                    metric_kind=kind,
                    current_dates=cur_days,
                    previous_dates=prev_days,
                    observed_dates=observed,
                    exact_current=None,
                    exact_previous=None,
                    naive_current=None,
                    naive_previous=None,
                )
                continue

            exact_cur = self.fetch_period_exact_metric(metric, cur_days[0], cur_days[-1])
            exact_prev = self.fetch_period_exact_metric(metric, prev_days[0], prev_days[-1])
            if kind == "distinct_count":
                naive_cur = float(sum(daily_by_date[d]["active_customers"] for d in cur_days))
                naive_prev = float(sum(daily_by_date[d]["active_customers"] for d in prev_days))
            else:  # ratio (aov)
                naive_cur = statistics.mean(daily_by_date[d]["value"] for d in cur_days)
                naive_prev = statistics.mean(daily_by_date[d]["value"] for d in prev_days)

            audit_out[label] = audit_non_additive_period(
                metric_kind=kind,
                current_dates=cur_days,
                previous_dates=prev_days,
                observed_dates=observed,
                exact_current=exact_cur,
                exact_previous=exact_prev,
                naive_current=naive_cur,
                naive_previous=naive_prev,
            )

        return audit_out

    def fetch_slices(
        self,
        metric: str,
        dimensions: list[str],
        dates: list[str],
    ) -> list[dict[str, Any]]:
        """Fetch dimension breakdown for additive metrics, normalizing null/blank to UNKNOWN."""
        if RETAIL_METRICS[metric]["kind"] != "additive":
            return []
        unique_dates = sorted({_parse_iso(d) for d in dates})
        if not unique_dates:
            return []

        expr = "ROUND(SUM(amount), 2)" if metric == "gmv" else "COUNT(DISTINCT order_id)"
        placeholders = ",".join("?" for _ in unique_dates)
        slices: list[dict[str, Any]] = []

        for dim in dimensions:
            if dim not in RETAIL_DIMENSIONS:
                raise ValueError(f"Unsupported dimension '{dim}'. Allowed: {RETAIL_DIMENSIONS}")
            sql = f"""
                SELECT
                    order_date AS date,
                    COALESCE(NULLIF(TRIM({dim}), ''), 'UNKNOWN') AS segment,
                    {expr} AS value
                FROM orders
                WHERE order_date IN ({placeholders})
                GROUP BY order_date, COALESCE(NULLIF(TRIM({dim}), ''), 'UNKNOWN')
                ORDER BY order_date, segment
            """
            rows = self._query(f"slices_{dim}", sql, tuple(unique_dates))
            for r in rows:
                slices.append(
                    {
                        "date": r["date"],
                        "dimension": dim,
                        "segment": r["segment"],
                        "value": float(r["value"]),
                    }
                )
        return slices

    def get_operational_clues(self, target_date: str) -> dict[str, Any]:
        """Fetch contemporaneous campaign / operational event logs as correlational clues."""
        target = _parse_iso(target_date)
        campaigns = self._query(
            "active_campaigns",
            """
            SELECT campaign_id, campaign_name, event_type, start_date, end_date,
                   target_channel, voucher_redemptions, notes
            FROM campaigns
            WHERE start_date <= ? AND end_date >= ?
            ORDER BY start_date, campaign_id
            """,
            (target, target),
        )
        return {
            "target_date": target,
            "active_events": campaigns,
            "interpretation_boundary": (
                "同期活动或运营事件仅作为待验证相关线索（correlational clues），"
                "不能在未经人工复核或因果识别前直接认定为根因。"
            ),
        }

    def scan(
        self,
        metric: str = "gmv",
        start_date: str | None = None,
        end_date: str | None = None,
        baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.trace = []
        daily = self.fetch_daily_series(metric, end_date=end_date)
        result = scan_series(
            metric=RETAIL_METRICS[metric],
            records=[{"date": r["date"], "value": r["value"]} for r in daily],
            baseline=baseline,
            start_date=start_date,
            end_date=end_date,
        )
        result["query_trace"] = list(self.trace)
        return result

    def analyze(
        self,
        target_date: str,
        metric: str = "gmv",
        dimensions: list[str] | None = None,
        baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.trace = []
        target = _parse_iso(target_date)
        dims = list(dimensions) if dimensions is not None else list(RETAIL_DIMENSIONS)
        for d in dims:
            if d not in RETAIL_DIMENSIONS:
                raise ValueError(f"Unsupported dimension '{d}'. Allowed: {RETAIL_DIMENSIONS}")

        daily = self.fetch_daily_series(metric, end_date=target)
        daily_by_date = {r["date"]: r for r in daily}

        base_payload = {
            "target_date": target,
            "metric": RETAIL_METRICS[metric],
            "baseline": baseline or {},
            "series": [{"date": r["date"], "value": r["value"]} for r in daily],
            "slices": [],
        }
        preliminary = analyze_series(base_payload)

        slices: list[dict[str, Any]] = []
        baseline_dates = preliminary.get("signal", {}).get("baseline_dates") or []
        if preliminary["signal"]["status"] in {"candidate", "within_limits"} and dims:
            if RETAIL_METRICS[metric]["kind"] == "additive":
                slices = self.fetch_slices(metric, dims, baseline_dates + [target])
            else:
                slices = [{"date": target, "dimension": dims[0], "segment": "ALL", "value": 0.0}]

        evidence = analyze_series({**base_payload, "slices": slices})

        if evidence["signal"]["status"] in {"candidate", "within_limits"}:
            b_dates = evidence["signal"]["baseline_dates"]
            if metric == "gmv":
                evidence["factor_decomposition"] = factor_decomposition(
                    current_volume=daily_by_date[target]["orders"],
                    current_total=daily_by_date[target]["gmv"],
                    baseline_volumes=[daily_by_date[d]["orders"] for d in b_dates],
                    baseline_totals=[daily_by_date[d]["gmv"] for d in b_dates],
                    volume_name="orders",
                    rate_name="aov",
                )
                evidence["lmdi_decomposition"] = lmdi_three_factor_decomposition(
                    current_users=daily_by_date[target]["active_customers"],
                    current_orders=daily_by_date[target]["orders"],
                    current_total=daily_by_date[target]["gmv"],
                    baseline_users=[daily_by_date[d]["active_customers"] for d in b_dates],
                    baseline_orders=[daily_by_date[d]["orders"] for d in b_dates],
                    baseline_totals=[daily_by_date[d]["gmv"] for d in b_dates],
                )
            elif RETAIL_METRICS[metric]["kind"] in {"distinct_count", "ratio"}:
                evidence["exact_period_audit"] = self.build_exact_period_audit(
                    target_date=target,
                    metric=metric,
                    daily_by_date=daily_by_date,
                )

        evidence["operational_clues"] = self.get_operational_clues(target)
        evidence["source"] = {"type": "sqlite_readonly", "name": self.db_path.name}
        evidence["query_trace"] = list(self.trace)
        return evidence


class CSVDataAdapter:
    """Generic read-only adapter for user-supplied CSV files (daily or transactional)."""

    def __init__(
        self,
        csv_path: str | Path,
        date_col: str,
        metric_col: str,
        metric_name: str | None = None,
        metric_unit: str = "unit",
        metric_kind: str = "additive",
        dimension_cols: list[str] | None = None,
        volume_col: str | None = None,
        users_col: str | None = None,
    ) -> None:
        self.csv_path = Path(csv_path).resolve()
        if not self.csv_path.exists():
            raise FileNotFoundError(f"CSV file not found: {self.csv_path}")
        self.date_col = date_col
        self.metric_col = metric_col
        self.metric_name = metric_name or metric_col
        self.metric_unit = metric_unit
        self.metric_kind = metric_kind
        self.dimension_cols = list(dimension_cols or [])
        self.volume_col = volume_col
        self.users_col = users_col

    def _read_rows(self) -> tuple[list[str], list[dict[str, str]]]:
        with self.csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            headers = list(reader.fieldnames or [])
            rows = list(reader)
        return headers, rows

    def inspect_and_aggregate(self, end_date: str | None = None) -> dict[str, Any]:
        headers, rows = self._read_rows()
        required = {self.date_col, self.metric_col, *self.dimension_cols}
        if self.volume_col:
            required.add(self.volume_col)
        if self.users_col:
            required.add(self.users_col)
        missing_cols = sorted(c for c in required if c not in headers)
        if missing_cols:
            raise ValueError(f"Missing columns in CSV: {missing_cols}. Available: {headers}")

        cutoff = _parse_iso(end_date) if end_date else None
        daily_sum: dict[str, float] = {}
        daily_count: dict[str, int] = {}
        daily_volume: dict[str, float] = {}
        daily_users: dict[str, float] = {}
        slice_sum: dict[tuple[str, str, str], float] = {}
        null_metric_rows = 0
        non_positive_rows = 0
        unknown_dim_cells = 0

        for row in rows:
            raw_date = (row.get(self.date_col) or "").strip()
            if not raw_date:
                continue
            day = _parse_iso(raw_date)
            if cutoff and day > cutoff:
                continue

            raw_val = (row.get(self.metric_col) or "").strip()
            if raw_val == "":
                null_metric_rows += 1
                continue
            val = float(raw_val)
            if val <= 0:
                non_positive_rows += 1

            daily_sum[day] = daily_sum.get(day, 0.0) + val
            daily_count[day] = daily_count.get(day, 0) + 1

            if self.volume_col:
                raw_vol = (row.get(self.volume_col) or "").strip()
                if raw_vol != "":
                    daily_volume[day] = daily_volume.get(day, 0.0) + float(raw_vol)

            if self.users_col:
                raw_u = (row.get(self.users_col) or "").strip()
                if raw_u != "":
                    daily_users[day] = daily_users.get(day, 0.0) + float(raw_u)

            if self.metric_kind == "additive":
                for dim in self.dimension_cols:
                    seg = (row.get(dim) or "").strip()
                    if not seg:
                        seg = "UNKNOWN"
                        unknown_dim_cells += 1
                    key = (dim, day, seg)
                    slice_sum[key] = slice_sum.get(key, 0.0) + val

        if self.metric_kind != "additive":
            multi_row_days = [d for d, cnt in daily_count.items() if cnt > 1]
            if multi_row_days:
                raise ValueError(
                    f"Non-additive metric '{self.metric_col}' ({self.metric_kind}) has multiple rows "
                    f"per date (e.g. {multi_row_days[:3]}). Pre-aggregate numerator/denominator upstream."
                )

        series = [{"date": d, "value": daily_sum[d]} for d in sorted(daily_sum)]
        slices = [
            {"date": d, "dimension": dim, "segment": seg, "value": val}
            for (dim, d, seg), val in sorted(slice_sum.items())
        ]

        observed = sorted(daily_sum.keys())
        missing_dates: list[str] = []
        if observed:
            cur = date.fromisoformat(observed[0])
            end = date.fromisoformat(observed[-1])
            obs_set = set(observed)
            while cur <= end:
                iso_d = cur.isoformat()
                if iso_d not in obs_set:
                    missing_dates.append(iso_d)
                cur += timedelta(days=1)

        return {
            "headers": headers,
            "total_rows": len(rows),
            "observed_days": len(observed),
            "missing_calendar_dates": missing_dates,
            "null_metric_rows": null_metric_rows,
            "non_positive_rows": non_positive_rows,
            "unknown_dimension_cells": unknown_dim_cells,
            "series": series,
            "slices": slices,
            "daily_volume": daily_volume,
            "daily_users": daily_users,
            "daily_total": daily_sum,
            "daily_count": daily_count,
        }

    def scan(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        agg = self.inspect_and_aggregate(end_date=end_date)
        metric = {"name": self.metric_name, "unit": self.metric_unit, "kind": self.metric_kind}
        result = scan_series(
            metric=metric,
            records=agg["series"],
            baseline=baseline,
            start_date=start_date,
            end_date=end_date,
        )
        result["audit"] = {
            "source_name": self.csv_path.name,
            "total_rows": agg["total_rows"],
            "observed_days": agg["observed_days"],
            "missing_calendar_dates": agg["missing_calendar_dates"],
            "null_metric_rows": agg["null_metric_rows"],
            "non_positive_rows": agg["non_positive_rows"],
            "unknown_dimension_cells": agg["unknown_dimension_cells"],
        }
        return result

    def analyze(
        self,
        target_date: str,
        baseline: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        target = _parse_iso(target_date)
        agg = self.inspect_and_aggregate(end_date=target)
        metric = {"name": self.metric_name, "unit": self.metric_unit, "kind": self.metric_kind}

        prelim = analyze_series(
            {
                "target_date": target,
                "metric": metric,
                "baseline": baseline or {},
                "series": agg["series"],
                "slices": [],
            }
        )
        b_dates = set(prelim.get("signal", {}).get("baseline_dates") or [])
        needed = b_dates | {target}
        filtered_slices = [s for s in agg["slices"] if s["date"] in needed]

        evidence = analyze_series(
            {
                "target_date": target,
                "metric": metric,
                "baseline": baseline or {},
                "series": agg["series"],
                "slices": filtered_slices,
            }
        )

        if (
            self.volume_col
            and self.metric_kind == "additive"
            and evidence["signal"]["status"] in {"candidate", "within_limits"}
        ):
            b_list = evidence["signal"]["baseline_dates"]
            if target in agg["daily_volume"] and all(d in agg["daily_volume"] for d in b_list):
                evidence["factor_decomposition"] = factor_decomposition(
                    current_volume=agg["daily_volume"][target],
                    current_total=agg["daily_total"][target],
                    baseline_volumes=[agg["daily_volume"][d] for d in b_list],
                    baseline_totals=[agg["daily_total"][d] for d in b_list],
                    volume_name=self.volume_col,
                    rate_name=f"{self.metric_col}_per_{self.volume_col}",
                )
                if (
                    self.users_col
                    and target in agg["daily_users"]
                    and all(d in agg["daily_users"] for d in b_list)
                    and all(agg["daily_count"].get(d, 0) == 1 for d in b_list + [target])
                ):
                    evidence["lmdi_decomposition"] = lmdi_three_factor_decomposition(
                        current_users=agg["daily_users"][target],
                        current_orders=agg["daily_volume"][target],
                        current_total=agg["daily_total"][target],
                        baseline_users=[agg["daily_users"][d] for d in b_list],
                        baseline_orders=[agg["daily_volume"][d] for d in b_list],
                        baseline_totals=[agg["daily_total"][d] for d in b_list],
                    )

        evidence["source"] = {"type": "csv_readonly", "name": self.csv_path.name}
        evidence["audit"] = {
            "total_rows": agg["total_rows"],
            "observed_days": agg["observed_days"],
            "missing_calendar_dates": agg["missing_calendar_dates"],
            "null_metric_rows": agg["null_metric_rows"],
            "unknown_dimension_cells": agg["unknown_dimension_cells"],
        }
        return evidence
