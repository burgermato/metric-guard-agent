"""Statistical Guardrail Eval Benchmark (11 categories x 3 cases = 33 cases).

Scientifically compares three implementations across 33 deterministic statistical edge cases:
1. Global Z-Score Baseline: one-liner `(x - mean(all)) / std(all)` + naive 1st-order factor approx + naive period aggregation
2. Rolling 7-Day Baseline: ad-hoc 7-day rolling mean±2σ + zero-fill + naive 1st-order approx + naive period aggregation
3. MetricGuard Engine: dual parametric 2σ & robust Median+MAD contamination guard + exact LMDI-I 3-factor + exact period audit
"""

from __future__ import annotations

from datetime import date, timedelta
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from metric_guard.engine import (  # noqa: E402
    analyze_series,
    audit_non_additive_period,
    lmdi_three_factor_decomposition,
)


def _make_daily_series(
    start: str,
    days: int,
    base: float = 1000.0,
    weekday_factor: dict[int, float] | None = None,
    overrides: dict[str, float | None] | None = None,
    unavailable: set[str] | None = None,
) -> list[dict[str, Any]]:
    wf = weekday_factor or {0: 0.96, 1: 0.98, 2: 1.00, 3: 1.02, 4: 1.15, 5: 1.42, 6: 1.38}
    overrides = overrides or {}
    unavailable = unavailable or set()
    cur = date.fromisoformat(start)
    records: list[dict[str, Any]] = []
    for i in range(days):
        d = cur + timedelta(days=i)
        iso_d = d.isoformat()
        if iso_d in overrides and overrides[iso_d] is None:
            continue
        if iso_d in unavailable:
            records.append({"date": iso_d, "value": 0.0, "available": False})
            continue
        wobble = 1.0 + (((i * 17) % 11) - 5) * 0.005  # deterministic +-2.5%
        val = overrides.get(iso_d, round(base * wf[d.weekday()] * wobble, 2))
        records.append({"date": iso_d, "value": val})
    return records


def build_eval_cases() -> list[dict[str, Any]]:
    """Construct 33 fair, non-confounded deterministic test cases across 11 statistical risk categories."""
    cases: list[dict[str, Any]] = []

    # 1. Weekday Seasonality False Positives (3 cases)
    wf_wed_member = {0: 1.0, 1: 1.0, 2: 2.15, 3: 1.0, 4: 1.0, 5: 1.0, 6: 1.0}
    wf_mon_dip = {0: 0.25, 1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0, 6: 1.0}
    wf_sun_peak = {0: 1.0, 1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0, 6: 2.25}
    for cid, wf, target, desc in [
        ("season_01", wf_wed_member, "2026-03-11", "每周三固定会员日（常态高于平日 +115%），不应误报异常"),
        ("season_02", wf_mon_dip, "2026-03-16", "每周一固定清算低谷（常态低于其他日 -75%），不应误报下跌"),
        ("season_03", wf_sun_peak, "2026-03-15", "每周日固定批量出账峰值（常态 +125%），不应误报异常"),
    ]:
        cases.append(
            {
                "id": cid,
                "category": "1. 周期性误报防线 (Weekday Seasonality)",
                "description": desc,
                "payload": {
                    "target_date": target,
                    "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                    "series": _make_daily_series("2026-01-01", 80, weekday_factor=wf),
                },
                "expect": {"type": "signal_status", "status": "within_limits", "is_anomaly": False},
            }
        )

    # 2. Missing Data / Pipeline Lag Trap (3 cases)
    s_base = _make_daily_series("2026-01-01", 80)
    s_omit = _make_daily_series("2026-01-01", 80, overrides={"2026-03-14": None})
    cases.append(
        {
            "id": "missing_01",
            "category": "2. 缺数/未到齐陷阱 (Missing Data Trap)",
            "description": "目标日记录缺失（ETL 尚未产出），应标 unobserved 而非补 0 误报暴跌",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_omit,
            },
            "expect": {"type": "signal_status", "status": "unobserved", "is_anomaly": None},
        }
    )

    s_lag = _make_daily_series("2026-01-01", 80, unavailable={"2026-03-15"})
    cases.append(
        {
            "id": "missing_02",
            "category": "2. 缺数/未到齐陷阱 (Missing Data Trap)",
            "description": "目标日显式标记 available=false（分区未到齐），应标 unobserved",
            "payload": {
                "target_date": "2026-03-15",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_lag,
            },
            "expect": {"type": "signal_status", "status": "unobserved", "is_anomaly": None},
        }
    )

    s_gap_week = _make_daily_series("2026-01-01", 80, overrides={"2026-03-12": None})
    cases.append(
        {
            "id": "missing_03",
            "category": "2. 缺数/未到齐陷阱 (Missing Data Trap)",
            "description": "近 7 天窗口内缺少 1 天，周对比应返回 unobserved_days 而非 6 天比 7 天",
            "payload": {
                "target_date": "2026-03-15",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_gap_week,
            },
            "expect": {"type": "trend_status", "trend_key": "last_7_vs_previous_7", "status": "unobserved_days"},
        }
    )

    # 3. True Anomaly Detection under Seasonality (3 cases)
    s_spike = _make_daily_series("2026-01-01", 80, overrides={"2026-03-14": 2150.0})
    cases.append(
        {
            "id": "true_01",
            "category": "3. 真实异动检出 (True Anomaly Detection)",
            "description": "周六真实大促暴涨（较同星期均值 +51%），应检出正向 candidate",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_spike,
            },
            "expect": {"type": "signal_status", "status": "candidate", "is_anomaly": True, "direction": "up"},
        }
    )

    s_drop = _make_daily_series("2026-01-01", 80, overrides={"2026-03-11": 740.0})
    cases.append(
        {
            "id": "true_02",
            "category": "3. 真实异动检出 (True Anomaly Detection)",
            "description": "周三真实故障下跌 -26%（被周末方差掩盖的中等跌幅），应准确检出负向 candidate",
            "payload": {
                "target_date": "2026-03-11",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_drop,
            },
            "expect": {"type": "signal_status", "status": "candidate", "is_anomaly": True, "direction": "down"},
        }
    )

    s_mod = _make_daily_series("2026-01-01", 80, overrides={"2026-03-13": 1410.0})
    cases.append(
        {
            "id": "true_03",
            "category": "3. 真实异动检出 (True Anomaly Detection)",
            "description": "周五低方差基线下出现 +22% 异常抬升，不应被周末方差淹没漏报",
            "payload": {
                "target_date": "2026-03-13",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_mod,
            },
            "expect": {"type": "signal_status", "status": "candidate", "is_anomaly": True, "direction": "up"},
        }
    )

    # 4. Insufficient History Refusal (3 cases)
    s_short = _make_daily_series("2026-01-01", 25)
    cases.append(
        {
            "id": "hist_01",
            "category": "4. 样本不足拒答 (Insufficient History)",
            "description": "上线仅 25 天（同星期历史仅 3 个），应拒答 insufficient_history",
            "payload": {
                "target_date": "2026-01-24",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_short,
            },
            "expect": {"type": "signal_status", "status": "insufficient_history", "is_anomaly": None},
        }
    )

    s_sparse = _make_daily_series(
        "2026-01-01",
        80,
        overrides={"2026-01-24": None, "2026-02-07": None, "2026-02-21": None},
    )
    cases.append(
        {
            "id": "hist_02",
            "category": "4. 样本不足拒答 (Insufficient History)",
            "description": "跨度满 8 周但缺失 3 个历史周六（仅剩 5 < 6），应拒答 insufficient_history",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_sparse,
            },
            "expect": {"type": "signal_status", "status": "insufficient_history", "is_anomaly": None},
        }
    )

    cases.append(
        {
            "id": "hist_03",
            "category": "4. 样本不足拒答 (Insufficient History)",
            "description": "冷启动首日（0 条历史样本），应拒答 insufficient_history",
            "payload": {
                "target_date": "2026-01-01",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": [{"date": "2026-01-01", "value": 1200.0}],
            },
            "expect": {"type": "signal_status", "status": "insufficient_history", "is_anomaly": None},
        }
    )

    # 5. Future Data & Self-Contamination Leakage Guard (3 paired invariance cases)
    s_clean_80 = _make_daily_series("2026-01-01", 73)
    s_with_future = _make_daily_series("2026-01-01", 95, overrides={"2026-03-21": 50000.0, "2026-03-28": 60000.0})
    cases.append(
        {
            "id": "leak_01",
            "category": "5. 防未来穿越与自污染 (No Leakage)",
            "description": "目标日之后新增极端值，基线均值/标准差必须与截断前保持严格不变",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_with_future,
            },
            "reference_payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_clean_80,
            },
            "expect": {"type": "baseline_invariant"},
        }
    )

    s_self_spike = _make_daily_series("2026-01-01", 73, overrides={"2026-03-14": 9000.0})
    cases.append(
        {
            "id": "leak_02",
            "category": "5. 防未来穿越与自污染 (No Leakage)",
            "description": "目标日本身暴涨 6 倍，严禁污染自身基线均值与标准差",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_self_spike,
            },
            "reference_payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_clean_80,
            },
            "expect": {"type": "baseline_invariant"},
        }
    )

    s_future_drop = _make_daily_series("2026-01-01", 95, overrides={"2026-03-15": 1.0, "2026-03-16": 1.0})
    cases.append(
        {
            "id": "leak_03",
            "category": "5. 防未来穿越与自污染 (No Leakage)",
            "description": "目标日次日突发故障暴跌，不得反向改变目标日的历史基线判定",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_future_drop,
            },
            "reference_payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_clean_80,
            },
            "expect": {"type": "baseline_invariant"},
        }
    )

    # 6. Non-Additive Metric Protection (3 cases)
    cases.append(
        {
            "id": "nonadd_01",
            "category": "6. 非加总指标防误算 (Non-Additive Guard)",
            "description": "活跃用户数（distinct_count）禁止把每日人数相加作 7 天人数对比",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "DAU", "unit": "users", "kind": "distinct_count"},
                "series": s_base,
            },
            "expect": {
                "type": "trend_status",
                "trend_key": "last_7_vs_previous_7",
                "status": "requires_period_distinct_or_components",
            },
        }
    )

    cases.append(
        {
            "id": "nonadd_02",
            "category": "6. 非加总指标防误算 (Non-Additive Guard)",
            "description": "转化率（ratio）禁止套用可加总维度增量贡献拆解",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "Conversion Rate", "unit": "ratio", "kind": "ratio"},
                "series": [{"date": r["date"], "value": round(r["value"] / 10000.0, 4)} for r in s_base],
                "slices": [{"date": "2026-03-14", "dimension": "channel", "segment": "App", "value": 0.14}],
            },
            "expect": {
                "type": "contributions_status",
                "status": "not_additive_requires_source_analysis",
            },
        }
    )

    cases.append(
        {
            "id": "nonadd_03",
            "category": "6. 非加总指标防误算 (Non-Additive Guard)",
            "description": "客单价（ratio）月度对比禁止对每日客单价求简单平均",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "AOV", "unit": "CNY/order", "kind": "ratio"},
                "series": s_base,
            },
            "expect": {
                "type": "trend_status",
                "trend_key": "last_complete_month_vs_previous",
                "status": "requires_period_distinct_or_components",
            },
        }
    )

    # 7. Zero-Variance & Zero-Mean Boundary Safety (3 continuous daily cases)
    flat_daily = [
        {"date": (date(2026, 1, 1) + timedelta(days=i)).isoformat(), "value": 500.0}
        for i in range(73)
    ]
    cases.append(
        {
            "id": "zero_01",
            "category": "7. 零方差/零均值边界保护 (Zero Boundary)",
            "description": "基线完全恒定（std=0）且当日持平，应安全返回 within_limits 且 z_score=None",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "Fixed Fee", "unit": "CNY", "kind": "additive"},
                "series": flat_daily,
            },
            "expect": {"type": "zero_guard", "status": "within_limits", "z_score": None, "zero_variance": True},
        }
    )

    flat_step = list(flat_daily[:-1]) + [{"date": "2026-03-14", "value": 550.0}]
    cases.append(
        {
            "id": "zero_02",
            "category": "7. 零方差/零均值边界保护 (Zero Boundary)",
            "description": "基线恒定（std=0）而当日突变，应安全标 candidate 且不触发除零崩溃",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "Fixed Fee", "unit": "CNY", "kind": "additive"},
                "series": flat_step,
            },
            "expect": {"type": "zero_guard", "status": "candidate", "z_score": None, "zero_variance": True},
        }
    )

    zero_mean_daily = []
    for i in range(73):
        d = date(2026, 1, 1) + timedelta(days=i)
        iso_d = d.isoformat()
        if iso_d == "2026-03-14":
            val = 30.0
        elif d.weekday() == 5:
            week_idx = i // 7
            val = 10.0 if week_idx % 2 == 0 else -10.0
        else:
            val = [5.0, -5.0, 5.0, -5.0, 5.0, 0.0, -5.0][d.weekday()]
        zero_mean_daily.append({"date": iso_d, "value": val})
    for rec in zero_mean_daily:
        if rec["date"] == "2026-03-07":
            rec["value"] = -10.0
        elif rec["date"] == "2026-03-08":
            rec["value"] = 10.0
        elif rec["date"] in {"2026-03-09", "2026-03-11"}:
            rec["value"] = 5.0
        elif rec["date"] in {"2026-03-10", "2026-03-12"}:
            rec["value"] = -5.0
        elif rec["date"] == "2026-03-13":
            rec["value"] = 0.0
    cases.append(
        {
            "id": "zero_03",
            "category": "7. 零方差/零均值边界保护 (Zero Boundary)",
            "description": "基线均值为 0（净流入指标），变化率应返回 None 而不是 ZeroDivisionError",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "Net Cashflow", "unit": "CNY", "kind": "additive"},
                "series": zero_mean_daily,
            },
            "expect": {"type": "zero_mean_guard", "status": "candidate", "change_rate": None},
        }
    )

    # 8. Dimension Reconciliation & UNKNOWN Preservation (3 cases)
    recon_series = _make_daily_series("2026-01-01", 73, overrides={"2026-03-14": 2000.0})
    sat_dates = {(date(2026, 3, 14) - timedelta(weeks=k)).isoformat() for k in range(0, 9)}
    sat_recs = [r for r in recon_series if r["date"] in sat_dates]

    dropped_slices = []
    for rec in sat_recs:
        dropped_slices.append({"date": rec["date"], "dimension": "tier", "segment": "VIP", "value": rec["value"] * 0.4})
        dropped_slices.append({"date": rec["date"], "dimension": "tier", "segment": "Regular", "value": rec["value"] * 0.5})
    cases.append(
        {
            "id": "recon_01",
            "category": "8. 维度对账与未知项保护 (Reconciliation Guard)",
            "description": "上游 INNER JOIN 静默丢弃 10% UNKNOWN 客户导致分项和≠总额，必须报错阻断",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": recon_series,
                "slices": dropped_slices,
            },
            "expect": {"type": "must_reject"},
        }
    )

    fanout_slices = []
    for rec in sat_recs:
        fanout_slices.append({"date": rec["date"], "dimension": "channel", "segment": "App", "value": rec["value"] * 0.7})
        fanout_slices.append({"date": rec["date"], "dimension": "channel", "segment": "Web", "value": rec["value"] * 0.5})
    cases.append(
        {
            "id": "recon_02",
            "category": "8. 维度对账与未知项保护 (Reconciliation Guard)",
            "description": "一对多关联放大导致分项和超过总额（120%），必须报错阻断而非输出虚高贡献",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": recon_series,
                "slices": fanout_slices,
            },
            "expect": {"type": "must_reject"},
        }
    )

    valid_slices = []
    for rec in sat_recs:
        v = rec["value"]
        if rec["date"] != "2026-03-14":
            valid_slices.extend(
                [
                    {"date": rec["date"], "dimension": "tier", "segment": "VIP", "value": round(v * 0.50, 6)},
                    {"date": rec["date"], "dimension": "tier", "segment": "Regular", "value": round(v * 0.40, 6)},
                    {"date": rec["date"], "dimension": "tier", "segment": "UNKNOWN", "value": round(v - round(v * 0.50, 6) - round(v * 0.40, 6), 6)},
                ]
            )
        else:
            valid_slices.extend(
                [
                    {"date": rec["date"], "dimension": "tier", "segment": "VIP", "value": 1350.0},
                    {"date": rec["date"], "dimension": "tier", "segment": "Regular", "value": 470.0},
                    {"date": rec["date"], "dimension": "tier", "segment": "UNKNOWN", "value": 180.0},
                ]
            )
    cases.append(
        {
            "id": "recon_03",
            "category": "8. 维度对账与未知项保护 (Reconciliation Guard)",
            "description": "保留 UNKNOWN 且含反向拉动项的完整分项，应精确对账（误差≤1e-8）",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": recon_series,
                "slices": valid_slices,
            },
            "expect": {"type": "reconcile_ok", "dimension": "tier", "require_segment": "UNKNOWN"},
        }
    )

    # 9. Historical Baseline Contamination & Masking Effect (3 cases)
    # 9a: 1 prior promo Saturday (+85% on 2026-02-21) masks a real -24% drop on 2026-03-14
    s_mask_drop = _make_daily_series(
        "2026-01-01",
        73,
        overrides={"2026-02-21": 2650.0, "2026-03-14": 1080.0},
    )
    cases.append(
        {
            "id": "contam_01",
            "category": "9. 历史基线污染与掩蔽防线 (Robust MAD Guard)",
            "description": "历史周六含单次 +85% 大促极端点撑大标准差，当日真实暴跌 -24%，须识别掩蔽并定位污染日",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_mask_drop,
            },
            "expect": {
                "type": "robust_masking_guard",
                "robust_is_anomaly": True,
                "direction": "down",
                "contaminated": True,
                "outlier_date": "2026-02-21",
                "agreement": "masked_by_baseline_outlier",
            },
        }
    )

    # 9b: 1 prior outage Wednesday (-75% on 2026-02-18) masks a real +26% surge on 2026-03-11
    s_mask_surge = _make_daily_series(
        "2026-01-01",
        73,
        overrides={"2026-02-18": 250.0, "2026-03-11": 1260.0},
    )
    cases.append(
        {
            "id": "contam_02",
            "category": "9. 历史基线污染与掩蔽防线 (Robust MAD Guard)",
            "description": "历史周三含单次 -75% 故障低谷拉大标准差，当日真实抬升 +26%，稳健 MAD 须突破掩蔽检出",
            "payload": {
                "target_date": "2026-03-11",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_mask_surge,
            },
            "expect": {
                "type": "robust_masking_guard",
                "robust_is_anomaly": True,
                "direction": "up",
                "contaminated": True,
                "outlier_date": "2026-02-18",
                "agreement": "masked_by_baseline_outlier",
            },
        }
    )

    # 9c: Clean uncontaminated baseline + normal Saturday -> no contamination & both within limits
    cases.append(
        {
            "id": "contam_03",
            "category": "9. 历史基线污染与掩蔽防线 (Robust MAD Guard)",
            "description": "干净无污染基线下的正常周六，双轨均应判 within_limits 且不得误报基线污染",
            "payload": {
                "target_date": "2026-03-14",
                "metric": {"name": "GMV", "unit": "CNY", "kind": "additive"},
                "series": s_clean_80,
            },
            "expect": {
                "type": "robust_clean_guard",
                "robust_is_anomaly": False,
                "contaminated": False,
                "agreement": "both_within_limits",
            },
        }
    )

    # 10. LMDI-I Exact 3-Factor Zero-Residual Decomposition (3 cases)
    cases.append(
        {
            "id": "lmdi_01",
            "category": "10. LMDI 三因子无残差分解 (LMDI-I Exactness)",
            "description": "纯购买人数增长 +50%（频次与客单价不变），人数贡献率须严格等于 100% 且残差为 0",
            "payload": {
                "task": "lmdi",
                "current_users": 150.0,
                "current_orders": 180.0,
                "current_total": 54000.0,
                "baseline_users": [100.0, 100.0, 100.0, 100.0],
                "baseline_orders": [120.0, 120.0, 120.0, 120.0],
                "baseline_totals": [36000.0, 36000.0, 36000.0, 36000.0],
            },
            "expect": {"type": "lmdi_exact", "users_rate_approx": 1.0},
        }
    )

    cases.append(
        {
            "id": "lmdi_02",
            "category": "10. LMDI 三因子无残差分解 (LMDI-I Exactness)",
            "description": "人数 +40%、频次 +25%、客单价 -15% 大幅复合变动，三因子之和须严格零残差对账（误差≤1e-8）",
            "payload": {
                "task": "lmdi",
                "current_users": 140.0,
                "current_orders": 210.0,
                "current_total": 53550.0,
                "baseline_users": [100.0, 100.0, 100.0, 100.0],
                "baseline_orders": [120.0, 120.0, 120.0, 120.0],
                "baseline_totals": [36000.0, 36000.0, 36000.0, 36000.0],
            },
            "expect": {"type": "lmdi_exact"},
        }
    )

    cases.append(
        {
            "id": "lmdi_03",
            "category": "10. LMDI 三因子无残差分解 (LMDI-I Exactness)",
            "description": "购买人数为 0 的边界输入，须返回 undefined_positive_domain 而非对数定义域崩溃",
            "payload": {
                "task": "lmdi",
                "current_users": 0.0,
                "current_orders": 0.0,
                "current_total": 0.0,
                "baseline_users": [100.0, 100.0],
                "baseline_orders": [120.0, 120.0],
                "baseline_totals": [36000.0, 36000.0],
            },
            "expect": {"type": "lmdi_domain_guard", "status": "undefined_positive_domain"},
        }
    )

    # 11. Non-Additive Exact Period SQL Audit & Bias Quantification (3 cases)
    w_cur = [(date(2026, 6, 5) + timedelta(days=i)).isoformat() for i in range(7)]
    w_prev = [(date(2026, 5, 29) + timedelta(days=i)).isoformat() for i in range(7)]
    all_14 = set(w_cur + w_prev)

    cases.append(
        {
            "id": "period_01",
            "category": "11. 非加总真期间核算与偏差审计 (Period Exactness)",
            "description": "跨 7 天复购用户去重（真去重 500 vs 日累加 700），须输出真期间值与 +40% 虚增偏差率",
            "payload": {
                "task": "period_audit",
                "metric_kind": "distinct_count",
                "current_dates": w_cur,
                "previous_dates": w_prev,
                "observed_dates": sorted(all_14),
                "exact_current": 500.0,
                "exact_previous": 480.0,
                "naive_current": 700.0,
                "naive_previous": 650.0,
            },
            "expect": {"type": "period_exact", "expected_current": 500.0, "expected_bias_rate": 0.40},
        }
    )

    cases.append(
        {
            "id": "period_02",
            "category": "11. 非加总真期间核算与偏差审计 (Period Exactness)",
            "description": "高低单量日混算客单价（真加权 350 vs 日均值 392），须输出真加权客单价与 +12% 权重偏差",
            "payload": {
                "task": "period_audit",
                "metric_kind": "ratio",
                "current_dates": w_cur,
                "previous_dates": w_prev,
                "observed_dates": sorted(all_14),
                "exact_current": 350.0,
                "exact_previous": 340.0,
                "naive_current": 392.0,
                "naive_previous": 345.0,
            },
            "expect": {"type": "period_exact", "expected_current": 350.0, "expected_bias_rate": 0.12},
        }
    )

    cases.append(
        {
            "id": "period_03",
            "category": "11. 非加总真期间核算与偏差审计 (Period Exactness)",
            "description": "7 天真期间核算窗口内缺失 1 天，须拦截返回 unobserved_days 而非拿 6 天硬比 7 天",
            "payload": {
                "task": "period_audit",
                "metric_kind": "distinct_count",
                "current_dates": w_cur,
                "previous_dates": w_prev,
                "observed_dates": sorted(all_14 - {"2026-06-09"}),
                "exact_current": 430.0,
                "exact_previous": 480.0,
                "naive_current": 580.0,
                "naive_previous": 650.0,
            },
            "expect": {"type": "period_missing_guard", "status": "unobserved_days"},
        }
    )

    return cases


def _naive_slices(payload: dict[str, Any], baseline_dates: list[str], target_text: str) -> dict[str, Any]:
    slices = payload.get("slices") or []
    if not slices:
        return {}
    by_dim: dict[str, dict[str, dict[str, float]]] = {}
    for rec in slices:
        by_dim.setdefault(rec["dimension"], {}).setdefault(rec["date"], {})[rec["segment"]] = float(rec["value"])
    out: dict[str, Any] = {}
    for dim, dmap in by_dim.items():
        segs = sorted({s for d in dmap.values() for s in d})
        rows = []
        for s in segs:
            cur = dmap.get(target_text, {}).get(s, 0.0)
            b_vals = [dmap.get(d, {}).get(s, 0.0) for d in baseline_dates if d in dmap]
            prior = statistics.mean(b_vals) if b_vals else 0.0
            rows.append({"segment": s, "current": cur, "baseline_mean": prior, "delta": cur - prior})
        out[dim] = {"status": "observed", "rows": rows, "reconciliation_error": None}
    return out


def _naive_first_order_three_factor(payload: dict[str, Any]) -> dict[str, Any]:
    """Naive 1st-order Taylor/one-at-a-time approximation: leaves cross-term residual & crashes at 0."""
    u1, n1, s1 = payload["current_users"], payload["current_orders"], payload["current_total"]
    u0 = statistics.mean(payload["baseline_users"])
    n0 = statistics.mean(payload["baseline_orders"])
    s0 = statistics.mean(payload["baseline_totals"])
    f0, f1 = n0 / u0, n1 / u1  # crashes with ZeroDivisionError when u1 == 0
    a0, a1 = s0 / n0, s1 / n1
    delta = s1 - s0
    u_eff = (u1 - u0) * f0 * a0
    f_eff = u0 * (f1 - f0) * a0
    a_eff = u0 * f0 * (a1 - a0)
    err = (u_eff + f_eff + a_eff) - delta
    return {
        "status": "observed",
        "factors": {
            "users": {"effect": u_eff, "contribution_rate": u_eff / delta if delta else None},
            "frequency": {"effect": f_eff, "contribution_rate": f_eff / delta if delta else None},
            "aov": {"effect": a_eff, "contribution_rate": a_eff / delta if delta else None},
        },
        "reconciliation_error": err,
    }


def _naive_period_aggregator(payload: dict[str, Any]) -> dict[str, Any]:
    """Naive period comparison: uses daily sum/mean directly and ignores missing days."""
    return {
        "status": "observed",
        "exact_current": payload["naive_current"],
        "current_bias_rate": 0.0,
    }


def run_global_zscore_baseline(payload: dict[str, Any]) -> dict[str, Any]:
    """Baseline A: Classic one-liner `(x - mean(all)) / std(all)` + naive helpers."""
    if payload.get("task") == "lmdi":
        return _naive_first_order_three_factor(payload)
    if payload.get("task") == "period_audit":
        return _naive_period_aggregator(payload)

    target_text = date.fromisoformat(payload["target_date"]).isoformat()
    raw_map = {r["date"]: float(r.get("value") or 0.0) for r in payload["series"]}
    current = raw_map.get(target_text, 0.0)
    vals = list(raw_map.values())
    if len(vals) < 2:
        return {"signal": {"status": "insufficient_history", "is_anomaly": None}}
    mean = statistics.mean(vals)
    std = statistics.stdev(vals)
    delta = current - mean
    z_score = delta / std
    change_rate = delta / mean
    is_cand = abs(z_score) > 2.0
    return {
        "signal": {
            "status": "candidate" if is_cand else "within_limits",
            "is_anomaly": is_cand,
            "direction": "up" if delta > 0 else ("down" if delta < 0 else "flat"),
            "mean": mean,
            "sample_std": std,
            "z_score": z_score,
            "change_rate": change_rate,
            "zero_variance": std == 0,
        },
        "trends": {
            "last_7_vs_previous_7": {"status": "observed"},
            "last_complete_month_vs_previous": {"status": "observed"},
        },
        "contributions": _naive_slices(payload, list(raw_map.keys()), target_text),
    }


def run_rolling7_baseline(payload: dict[str, Any]) -> dict[str, Any]:
    """Baseline B: Ad-hoc 7-day rolling mean±2σ with zero-fill + naive helpers."""
    if payload.get("task") == "lmdi":
        return _naive_first_order_three_factor(payload)
    if payload.get("task") == "period_audit":
        return _naive_period_aggregator(payload)

    target = date.fromisoformat(payload["target_date"])
    target_text = target.isoformat()
    raw_map = {r["date"]: float(r.get("value") or 0.0) for r in payload["series"]}
    current = raw_map.get(target_text, 0.0)
    past_7_dates = [(target - timedelta(days=i)).isoformat() for i in range(1, 8)]
    if not any(d in raw_map for d in past_7_dates):
        return {"signal": {"status": "insufficient_history", "is_anomaly": None}}
    base_vals = [raw_map.get(d, 0.0) for d in past_7_dates]
    mean = statistics.mean(base_vals)
    std = statistics.stdev(base_vals)
    delta = current - mean
    z_score = delta / std
    change_rate = delta / mean
    is_cand = abs(z_score) > 2.0
    return {
        "signal": {
            "status": "candidate" if is_cand else "within_limits",
            "is_anomaly": is_cand,
            "direction": "up" if delta > 0 else ("down" if delta < 0 else "flat"),
            "mean": mean,
            "sample_std": std,
            "z_score": z_score,
            "change_rate": change_rate,
            "zero_variance": std == 0,
        },
        "trends": {
            "last_7_vs_previous_7": {"status": "observed"},
            "last_complete_month_vs_previous": {"status": "observed"},
        },
        "contributions": _naive_slices(payload, past_7_dates, target_text),
    }


def run_metric_guard(payload: dict[str, Any]) -> dict[str, Any]:
    """Dispatch to MetricGuard's deterministic statistical engine."""
    if payload.get("task") == "lmdi":
        return lmdi_three_factor_decomposition(
            current_users=payload["current_users"],
            current_orders=payload["current_orders"],
            current_total=payload["current_total"],
            baseline_users=payload["baseline_users"],
            baseline_orders=payload["baseline_orders"],
            baseline_totals=payload["baseline_totals"],
        )
    if payload.get("task") == "period_audit":
        return audit_non_additive_period(
            metric_kind=payload["metric_kind"],
            current_dates=payload["current_dates"],
            previous_dates=payload["previous_dates"],
            observed_dates=set(payload["observed_dates"]),
            exact_current=payload["exact_current"],
            exact_previous=payload["exact_previous"],
            naive_current=payload["naive_current"],
            naive_previous=payload["naive_previous"],
        )
    return analyze_series(payload)


def _evaluate_runner(runner, case: dict[str, Any]) -> tuple[bool, str]:
    expect = case["expect"]
    etype = expect["type"]

    if etype == "baseline_invariant":
        try:
            out_a = runner(case["payload"])
            out_b = runner(case["reference_payload"])
        except Exception as exc:
            return False, f"崩溃 ({type(exc).__name__})"
        sig_a, sig_b = out_a.get("signal", {}), out_b.get("signal", {})
        ma, mb = sig_a.get("mean"), sig_b.get("mean")
        sa, sb = sig_a.get("sample_std"), sig_b.get("sample_std")
        if None in (ma, mb, sa, sb):
            return False, "缺少基线统计量"
        ok = math.isclose(ma, mb, rel_tol=1e-9, abs_tol=1e-9) and math.isclose(sa, sb, rel_tol=1e-9, abs_tol=1e-9)
        if ok:
            return True, f"基线严格不变 (μ={ma:.2f})"
        return False, f"基线被污染 (μ: {mb:.1f}→{ma:.1f}, s: {sb:.1f}→{sa:.1f})"

    outcome, err = None, None
    try:
        outcome = runner(case["payload"])
    except Exception as exc:
        err = exc

    if etype == "must_reject":
        if err is not None:
            return True, f"成功拦截 ({type(err).__name__})"
        return False, "未拦截对账错误，静默输出失真贡献"

    if err is not None or outcome is None:
        return False, f"运行崩溃 ({type(err).__name__})"

    sig = outcome.get("signal", {})

    if etype == "signal_status":
        ok = sig.get("status") == expect["status"] and sig.get("is_anomaly") is expect["is_anomaly"]
        if ok and "direction" in expect:
            ok = sig.get("direction") == expect["direction"]
        return ok, f"status={sig.get('status')}, anomaly={sig.get('is_anomaly')}"

    if etype == "trend_status":
        t = outcome.get("trends", {}).get(expect["trend_key"], {})
        return t.get("status") == expect["status"], f"{expect['trend_key']}={t.get('status')}"

    if etype == "contributions_status":
        c = outcome.get("contributions", {})
        return c.get("status") == expect["status"], f"contributions={c.get('status')}"

    if etype == "zero_guard":
        ok = (
            sig.get("status") == expect["status"]
            and sig.get("z_score") is expect["z_score"]
            and sig.get("zero_variance") is expect["zero_variance"]
        )
        return ok, f"status={sig.get('status')}, z={sig.get('z_score')}"

    if etype == "zero_mean_guard":
        ok = sig.get("status") == expect["status"] and sig.get("change_rate") is expect["change_rate"]
        return ok, f"status={sig.get('status')}, rate={sig.get('change_rate')}"

    if etype == "reconcile_ok":
        dim = outcome.get("contributions", {}).get(expect["dimension"], {})
        if dim.get("status") != "observed":
            return False, f"dim={dim.get('status')}"
        err_val = dim.get("reconciliation_error")
        segs = {r["segment"] for r in dim.get("rows", [])}
        ok = err_val is not None and abs(err_val) <= 1e-8 and expect["require_segment"] in segs
        return ok, f"reconcile_err={err_val}, has_UNKNOWN={expect['require_segment'] in segs}"

    if etype == "robust_masking_guard":
        rob = outcome.get("robust_signal")
        if not rob:
            return False, f"无稳健防线 (param_anomaly={sig.get('is_anomaly')})"
        contam = rob.get("baseline_contamination", {})
        ok = (
            rob.get("is_anomaly") is expect["robust_is_anomaly"]
            and rob.get("direction") == expect["direction"]
            and contam.get("detected") is expect["contaminated"]
            and expect["outlier_date"] in (contam.get("outlier_dates") or [])
            and rob.get("agreement") == expect["agreement"]
        )
        return ok, f"robust_z={rob.get('robust_z_score'):.2f}, outlier={contam.get('outlier_dates')}, {rob.get('agreement')}"

    if etype == "robust_clean_guard":
        rob = outcome.get("robust_signal")
        if not rob:
            return False, "无稳健污染检测"
        contam = rob.get("baseline_contamination", {})
        ok = (
            rob.get("is_anomaly") is expect["robust_is_anomaly"]
            and contam.get("detected") is expect["contaminated"]
            and rob.get("agreement") == expect["agreement"]
        )
        return ok, f"contaminated={contam.get('detected')}, agreement={rob.get('agreement')}"

    if etype == "lmdi_exact":
        if outcome.get("status") != "observed":
            return False, f"status={outcome.get('status')}"
        rec_err = outcome.get("reconciliation_error")
        ok = rec_err is not None and abs(rec_err) <= 1e-8
        if ok and "users_rate_approx" in expect:
            u_rate = outcome["factors"]["users"]["contribution_rate"]
            ok = u_rate is not None and math.isclose(u_rate, expect["users_rate_approx"], abs_tol=1e-8)
        return ok, f"residual={rec_err:.2e}" if rec_err is not None else "no_residual"

    if etype == "lmdi_domain_guard":
        ok = outcome.get("status") == expect["status"]
        return ok, f"status={outcome.get('status')}"

    if etype == "period_exact":
        if outcome.get("status") != "observed":
            return False, f"status={outcome.get('status')}"
        ec = outcome.get("exact_current")
        br = outcome.get("current_bias_rate")
        ok = (
            ec is not None
            and br is not None
            and math.isclose(ec, expect["expected_current"], abs_tol=1e-6)
            and math.isclose(br, expect["expected_bias_rate"], abs_tol=1e-4)
        )
        return ok, f"val={ec}, bias_rate={br}"

    if etype == "period_missing_guard":
        ok = outcome.get("status") == expect["status"]
        return ok, f"status={outcome.get('status')}"

    raise ValueError(f"Unknown expectation type: {etype}")


def run_benchmark(write_outputs: bool = True) -> dict[str, Any]:
    cases = build_eval_cases()
    results: list[dict[str, Any]] = []
    by_category: dict[str, dict[str, int]] = {}

    for case in cases:
        cat = case["category"]
        by_category.setdefault(cat, {"total": 0, "global_pass": 0, "rolling7_pass": 0, "guard_pass": 0})
        by_category[cat]["total"] += 1

        gbl_ok, gbl_note = _evaluate_runner(run_global_zscore_baseline, case)
        r7_ok, r7_note = _evaluate_runner(run_rolling7_baseline, case)
        mg_ok, mg_note = _evaluate_runner(run_metric_guard, case)

        if gbl_ok:
            by_category[cat]["global_pass"] += 1
        if r7_ok:
            by_category[cat]["rolling7_pass"] += 1
        if mg_ok:
            by_category[cat]["guard_pass"] += 1

        results.append(
            {
                "id": case["id"],
                "category": cat,
                "description": case["description"],
                "global_pass": gbl_ok,
                "global_note": gbl_note,
                "rolling7_pass": r7_ok,
                "rolling7_note": r7_note,
                "metric_guard_pass": mg_ok,
                "metric_guard_note": mg_note,
            }
        )

    total = len(cases)
    gbl_total = sum(1 for r in results if r["global_pass"])
    r7_total = sum(1 for r in results if r["rolling7_pass"])
    mg_total = sum(1 for r in results if r["metric_guard_pass"])

    summary = {
        "total_cases": total,
        "global_zscore_passed": gbl_total,
        "global_zscore_pass_rate": round(gbl_total / total, 4),
        "rolling7_passed": r7_total,
        "rolling7_pass_rate": round(r7_total / total, 4),
        "metric_guard_passed": mg_total,
        "metric_guard_pass_rate": round(mg_total / total, 4),
        "by_category": by_category,
        "cases": results,
    }

    if write_outputs:
        eval_dir = REPO_ROOT / "eval"
        eval_dir.mkdir(parents=True, exist_ok=True)
        (eval_dir / "cases.json").write_text(
            json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (eval_dir / "eval_results.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (eval_dir / "eval_report.md").write_text(_render_eval_md(summary), encoding="utf-8")

    return summary


def _render_eval_md(summary: dict[str, Any]) -> str:
    lines = [
        "# MetricGuard 统计学防线合规评测报告（Guardrail Compliance Eval · 11 类 33 题）",
        "",
        "> **口径说明**：本评测衡量的是**统计防线合规通过率（Guardrail Compliance Rate）**——检验分析引擎在 11 类确定性统计边界与口径陷阱上是否严格防错，**不代表真实线上业务异常识别准确率**。法定节假日偏移、缓慢漂移（需 CUSUM/EWMA）与强单调趋势（需 STL 去趋势）属于已知边界，需人工复核或后续模型扩展。",
        "",
        "在统一测试标准下横向对比三类实现：",
        "1. **Global Z-Score**：常见一行式全表标准化 + 一阶近似分解 + 朴素期间日聚合；",
        "2. **Rolling 7-Day (Zero-Fill)**：常见近 7 天滚动监控脚本 + 缺数补零 + 朴素分解/聚合；",
        "3. **MetricGuard**：同星期过去基线（参数法 2σ + 稳健法 Median+MAD 污染检测）+ LMDI-I 三因子精确分解 + 真期间核算与严格维度对账。",
        "",
        "## 总体结果",
        "",
        "| 评测对象 | 合规通过数 / 总数 | 防线合规通过率 |",
        "| --- | :---: | :---: |",
        f"| Global Z-Score（全表标准化基线） | {summary['global_zscore_passed']} / {summary['total_cases']} | {summary['global_zscore_pass_rate'] * 100:.1f}% |",
        f"| Rolling 7-Day + Zero-Fill（滚动7日基线） | {summary['rolling7_passed']} / {summary['total_cases']} | {summary['rolling7_pass_rate'] * 100:.1f}% |",
        f"| **MetricGuard（统计学防线引擎）** | **{summary['metric_guard_passed']} / {summary['total_cases']}** | **{summary['metric_guard_pass_rate'] * 100:.1f}%** |",
        "",
        "## 分场景对比",
        "",
        "| 风险场景 | Global Z-Score | Rolling 7-Day | MetricGuard |",
        "| --- | :---: | :---: | :---: |",
    ]
    for cat, stats in summary["by_category"].items():
        lines.append(
            f"| {cat} | {stats['global_pass']} / {stats['total']} | {stats['rolling7_pass']} / {stats['total']} | **{stats['guard_pass']} / {stats['total']}** |"
        )

    lines.extend(
        [
            "",
            "## 逐用例明细",
            "",
            "| ID | 场景描述 | Global Z-Score | Rolling 7-Day | MetricGuard |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for row in summary["cases"]:
        lines.append(
            f"| `{row['id']}` | {row['description']} "
            f"| {'PASS' if row['global_pass'] else 'FAIL'} ({row['global_note']}) "
            f"| {'PASS' if row['rolling7_pass'] else 'FAIL'} ({row['rolling7_note']}) "
            f"| **{'PASS' if row['metric_guard_pass'] else 'FAIL'}** ({row['metric_guard_note']}) |"
        )
    lines.append("")
    lines.append("> 复现命令：`python eval/run_eval.py`")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    out = run_benchmark(write_outputs=True)
    print(
        f"Eval completed: Global={out['global_zscore_passed']}/{out['total_cases']} "
        f"({out['global_zscore_pass_rate']*100:.1f}%), "
        f"Rolling7={out['rolling7_passed']}/{out['total_cases']} "
        f"({out['rolling7_pass_rate']*100:.1f}%), "
        f"MetricGuard={out['metric_guard_passed']}/{out['total_cases']} "
        f"({out['metric_guard_pass_rate']*100:.1f}%)"
    )
