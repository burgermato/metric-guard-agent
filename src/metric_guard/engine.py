"""Deterministic, schema-independent statistical engine for metric anomaly analysis.

Design guarantees:
- Strictly past-only same-weekday baseline (d < target_date, never leaks future rows)
- Dual detection: Parametric (mean ± k*s, ddof=1) AND Robust (Median ± k*1.4826*MAD)
  with automatic historical baseline outlier contamination & masking alerts
- Explicit handling of missing/unobserved days (never auto-imputes 0)
- Protects non-additive metrics (ratio / distinct_count) from invalid daily summation
  and provides exact period overcount / weighting-bias audit helpers
- Enforces strict daily and delta reconciliation across all dimension slices
- Exact zero-residual factor decompositions:
  - 2-factor symmetric decomposition: S = N * A
  - 3-factor LMDI-I decomposition: S = U * F * A (Users * Frequency * AOV)
"""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import math
import statistics
from typing import Any

RULE_VERSION = "same_weekday_2sigma_robust_v2"
VALID_METRIC_KINDS = {"additive", "ratio", "distinct_count"}
MAD_NORMAL_CONSISTENCY = 1.4826  # 1 / Phi^{-1}(0.75)
CONTAMINATION_Z_THRESHOLD = 3.5  # Iglewicz & Hoaglin (1993) standard


def _finite_number(value: Any, label: str = "value") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number; got {value!r}")
    return float(value)


def calendar_days(start: date, end: date) -> list[str]:
    if end < start:
        return []
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def normalize_series(records: list[dict[str, Any]]) -> dict[str, float | None]:
    """Normalize daily records into {iso_date: float | None}. Rejects duplicate dates."""
    series: dict[str, float | None] = {}
    for record in records:
        day = date.fromisoformat(record["date"]).isoformat()
        if day in series:
            raise ValueError(f"Duplicate daily aggregate for {day}; aggregate or deduplicate upstream.")
        available = record.get("available", True)
        if type(available) is not bool:
            raise ValueError(f"'available' must be a boolean for {day}; got {available!r}")
        if not available or record.get("value") is None:
            series[day] = None
        else:
            series[day] = _finite_number(record["value"], f"series[{day}]")
    return series


def robust_baseline_signal(
    current: float,
    baseline_dates: list[str],
    baseline_values: list[float],
    sample_std: float,
    parametric_is_anomaly: bool,
    robust_sigma: float = 3.0,
    contamination_z: float = CONTAMINATION_Z_THRESHOLD,
) -> dict[str, Any]:
    """Compute Median + MAD robust anomaly signal and historical baseline contamination audit.

    Detects the classic 'masking effect' where a single historical promo/outage inside the
    8-week baseline inflates sample_std and hides a real anomaly from parametric mean ± 2s.
    """
    if len(baseline_dates) != len(baseline_values) or len(baseline_values) < 2:
        raise ValueError("Robust baseline requires at least 2 aligned dates and values.")

    med = statistics.median(baseline_values)
    abs_devs = [abs(v - med) for v in baseline_values]
    mad = statistics.median(abs_devs)
    sigma_mad = MAD_NORMAL_CONSISTENCY * mad
    delta = current - med

    if sigma_mad > 0:
        lower = med - robust_sigma * sigma_mad
        upper = med + robust_sigma * sigma_mad
        is_cand = current < lower or current > upper
        robust_z: float | None = delta / sigma_mad
        zero_mad = False

        # Identify historical outliers contaminating the baseline itself
        outlier_dates: list[str] = []
        outlier_values: list[float] = []
        outlier_zs: list[float] = []
        for d, v in zip(baseline_dates, baseline_values):
            mz = (v - med) / sigma_mad
            if abs(mz) > contamination_z:
                outlier_dates.append(d)
                outlier_values.append(v)
                outlier_zs.append(round(mz, 3))
        std_inflation_ratio: float | None = sample_std / sigma_mad
    else:
        lower = med
        upper = med
        is_cand = not math.isclose(current, med, rel_tol=0.0, abs_tol=1e-12)
        robust_z = None
        zero_mad = True
        outlier_dates = [d for d, v in zip(baseline_dates, baseline_values) if not math.isclose(v, med, rel_tol=0.0, abs_tol=1e-12)]
        outlier_values = [v for v in baseline_values if not math.isclose(v, med, rel_tol=0.0, abs_tol=1e-12)]
        outlier_zs = []
        std_inflation_ratio = None

    contaminated = len(outlier_dates) > 0

    if parametric_is_anomaly and is_cand:
        agreement = "both_candidate"
    elif not parametric_is_anomaly and not is_cand:
        agreement = "both_within_limits"
    elif (not parametric_is_anomaly) and is_cand:
        agreement = "masked_by_baseline_outlier" if contaminated else "robust_only_candidate"
    else:
        agreement = "parametric_only_candidate"

    return {
        "status": "candidate" if is_cand else "within_limits",
        "is_anomaly": is_cand,
        "direction": "up" if delta > 0 else ("down" if delta < 0 else "flat"),
        "median": med,
        "mad": mad,
        "sigma_mad": sigma_mad,
        "robust_sigma_multiplier": robust_sigma,
        "lower": lower,
        "upper": upper,
        "delta": delta,
        "change_rate": delta / med if abs(med) > 1e-12 else None,
        "robust_z_score": robust_z,
        "zero_mad": zero_mad,
        "baseline_contamination": {
            "detected": contaminated,
            "threshold_z": contamination_z,
            "outlier_count": len(outlier_dates),
            "outlier_dates": outlier_dates,
            "outlier_values": outlier_values,
            "outlier_robust_zs": outlier_zs,
            "std_inflation_ratio": std_inflation_ratio,
        },
        "agreement": agreement,
    }


def period_comparison(
    series: dict[str, float | None],
    current: list[str],
    previous: list[str],
    kind: str,
) -> dict[str, Any]:
    """Compare two date windows. Refuses missing days and non-additive daily aggregation."""
    result: dict[str, Any] = {
        "current_start": current[0],
        "current_end": current[-1],
        "previous_start": previous[0],
        "previous_end": previous[-1],
    }
    missing = sorted({d for d in current + previous if series.get(d) is None})
    if missing:
        return {**result, "status": "unobserved_days", "missing_dates": missing, "change_rate": None}
    if kind != "additive":
        return {**result, "status": "requires_period_distinct_or_components", "change_rate": None}

    current_total = math.fsum(series[d] for d in current)  # type: ignore[arg-type]
    previous_total = math.fsum(series[d] for d in previous)  # type: ignore[arg-type]
    current_avg = current_total / len(current)
    previous_avg = previous_total / len(previous)
    return {
        **result,
        "status": "observed",
        "current": current_total,
        "previous": previous_total,
        "change_rate": (current_total - previous_total) / previous_total if previous_total else None,
        "current_daily_average": current_avg,
        "previous_daily_average": previous_avg,
        "daily_average_change_rate": (current_avg - previous_avg) / previous_avg if previous_avg else None,
    }


def audit_non_additive_period(
    metric_kind: str,
    current_dates: list[str],
    previous_dates: list[str],
    observed_dates: set[str],
    exact_current: float | None,
    exact_previous: float | None,
    naive_current: float | None,
    naive_previous: float | None,
) -> dict[str, Any]:
    """Audit exact period truth vs naive daily aggregation bias for distinct_count and ratio metrics."""
    base: dict[str, Any] = {
        "metric_kind": metric_kind,
        "current_start": current_dates[0],
        "current_end": current_dates[-1],
        "previous_start": previous_dates[0],
        "previous_end": previous_dates[-1],
    }
    missing = sorted({d for d in current_dates + previous_dates if d not in observed_dates})
    if missing:
        return {**base, "status": "unobserved_days", "missing_dates": missing}

    if exact_current is None or exact_previous is None or naive_current is None or naive_previous is None:
        return {**base, "status": "undefined_denominator"}

    ec = _finite_number(exact_current, "exact_current")
    ep = _finite_number(exact_previous, "exact_previous")
    nc = _finite_number(naive_current, "naive_current")
    np_ = _finite_number(naive_previous, "naive_previous")

    exact_change = (ec - ep) / ep if abs(ep) > 1e-12 else None
    naive_change = (nc - np_) / np_ if abs(np_) > 1e-12 else None
    cur_bias = nc - ec
    cur_bias_rate = cur_bias / ec if abs(ec) > 1e-12 else None
    prev_bias = np_ - ep
    prev_bias_rate = prev_bias / ep if abs(ep) > 1e-12 else None
    distortion = (
        (naive_change - exact_change)
        if (naive_change is not None and exact_change is not None)
        else None
    )

    bias_label = (
        "naive_daily_sum_overcount" if metric_kind == "distinct_count" else "naive_unweighted_mean_bias"
    )
    return {
        **base,
        "status": "observed",
        "bias_type": bias_label,
        "exact_current": ec,
        "exact_previous": ep,
        "exact_change_rate": exact_change,
        "naive_current": nc,
        "naive_previous": np_,
        "naive_change_rate": naive_change,
        "current_bias": cur_bias,
        "current_bias_rate": cur_bias_rate,
        "previous_bias": prev_bias,
        "previous_bias_rate": prev_bias_rate,
        "change_rate_distortion": distortion,
    }


def dimension_contributions(
    records: list[dict[str, Any]],
    series: dict[str, float | None],
    baseline_dates: list[str],
    target: str,
) -> dict[str, Any]:
    """Compute exact additive dimension contributions and verify daily + delta reconciliation."""
    by_dimension: dict[str, dict[str, dict[str, float]]] = {}
    seen_keys: set[tuple[str, str, str]] = set()

    for record in records:
        day = date.fromisoformat(record["date"]).isoformat()
        dimension = record["dimension"]
        segment = record["segment"]
        if not isinstance(dimension, str) or not dimension.strip():
            raise ValueError("Dimension name must be a non-empty string.")
        if not isinstance(segment, str) or not segment.strip():
            raise ValueError(
                f"Segment for dimension '{dimension}' on {day} must be a non-empty string; "
                "label missing values explicitly as 'UNKNOWN'."
            )
        key = (dimension, day, segment)
        if key in seen_keys:
            raise ValueError(f"Duplicate slice record: {key}")
        seen_keys.add(key)
        by_dimension.setdefault(dimension, {}).setdefault(day, {})[segment] = _finite_number(
            record["value"], f"slice[{dimension}:{day}:{segment}]"
        )

    output: dict[str, Any] = {}
    required_days = baseline_dates + [target]
    target_val = series[target]
    assert target_val is not None
    baseline_mean = statistics.mean(series[d] for d in baseline_dates)  # type: ignore[arg-type]
    total_delta = target_val - baseline_mean

    for dimension, dates_map in by_dimension.items():
        missing = [d for d in required_days if d not in dates_map]
        if missing:
            output[dimension] = {"status": "missing_slice_dates", "missing_dates": missing}
            continue

        for day in required_days:
            observed = math.fsum(dates_map[day].values())
            expected = series[day]
            assert expected is not None
            if not math.isclose(observed, expected, rel_tol=1e-10, abs_tol=1e-8):
                raise ValueError(
                    f"Slice totals do not reconcile for dimension '{dimension}' on {day}: "
                    f"sum(slices)={observed} vs series={expected}. "
                    "Check for dropped UNKNOWN records or fan-out joins."
                )

        segments = sorted({seg for d in required_days for seg in dates_map[d]})
        rows = []
        for segment in segments:
            current_seg = dates_map[target].get(segment, 0.0)
            prior_seg = statistics.mean(dates_map[d].get(segment, 0.0) for d in baseline_dates)
            seg_delta = current_seg - prior_seg
            rows.append(
                {
                    "segment": segment,
                    "current": current_seg,
                    "baseline_mean": prior_seg,
                    "delta": seg_delta,
                    "signed_contribution_rate": (
                        seg_delta / total_delta if abs(total_delta) > 1e-12 else None
                    ),
                }
            )

        reconciliation_error = math.fsum(r["delta"] for r in rows) - total_delta
        if not math.isclose(reconciliation_error, 0.0, abs_tol=1e-8, rel_tol=0.0):
            raise ValueError(
                f"Contribution reconciliation failed for dimension '{dimension}': "
                f"error={reconciliation_error}"
            )

        rows.sort(key=lambda r: abs(r["delta"]), reverse=True)
        output[dimension] = {
            "status": "observed",
            "rows": rows,
            "reconciliation_error": reconciliation_error,
        }

    return output


def factor_decomposition(
    current_volume: float,
    current_total: float,
    baseline_volumes: list[float],
    baseline_totals: list[float],
    volume_name: str = "orders",
    rate_name: str = "aov",
) -> dict[str, Any]:
    """Symmetric 2-factor multiplicative decomposition for S = N * A (e.g. GMV = Orders * AOV).

    Uses weighted baseline rate A0 = mean(S0) / mean(N0) and symmetric midpoints:
        delta_S = (N1 - N0) * (A1 + A0) / 2 + (A1 - A0) * (N1 + N0) / 2
    """
    if not baseline_volumes or len(baseline_volumes) != len(baseline_totals):
        raise ValueError("Baseline volume and total lists must be non-empty and equal length.")

    n1 = _finite_number(current_volume, "current_volume")
    s1 = _finite_number(current_total, "current_total")
    n0 = statistics.mean(_finite_number(v, "baseline_volume") for v in baseline_volumes)
    s0 = statistics.mean(_finite_number(v, "baseline_total") for v in baseline_totals)

    if n0 <= 0 or n1 <= 0:
        return {
            "status": "undefined_denominator",
            "reason": "Volume denominator must be positive for multiplicative decomposition.",
        }

    a0 = s0 / n0
    a1 = s1 / n1
    delta_total = s1 - s0
    volume_effect = (n1 - n0) * (a1 + a0) / 2.0
    rate_effect = (a1 - a0) * (n1 + n0) / 2.0
    reconciliation_error = (volume_effect + rate_effect) - delta_total

    return {
        "status": "observed",
        "identity": f"total = {volume_name} * {rate_name}",
        "volume_name": volume_name,
        "rate_name": rate_name,
        "baseline_mean_volume": n0,
        "current_volume": n1,
        "baseline_weighted_rate": a0,
        "current_rate": a1,
        "total_delta": delta_total,
        "volume_effect": volume_effect,
        "rate_effect": rate_effect,
        "volume_contribution_rate": volume_effect / delta_total if abs(delta_total) > 1e-12 else None,
        "rate_contribution_rate": rate_effect / delta_total if abs(delta_total) > 1e-12 else None,
        "reconciliation_error": reconciliation_error,
    }


def _logarithmic_mean(a: float, b: float) -> float:
    """Exact logarithmic mean L(a, b) = (a - b) / (ln(a) - ln(b)), with limit L(a, a) = a."""
    if math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12):
        return (a + b) / 2.0
    return (a - b) / (math.log(a) - math.log(b))


def lmdi_three_factor_decomposition(
    current_users: float,
    current_orders: float,
    current_total: float,
    baseline_users: list[float],
    baseline_orders: list[float],
    baseline_totals: list[float],
) -> dict[str, Any]:
    """Exact zero-residual LMDI-I 3-factor decomposition for GMV = Users * Frequency * AOV.

    Identity:
        S = U * F * A,  where F = N / U (orders per active customer) and A = S / N (AOV).
    LMDI-I additive decomposition (Ang, 2004):
        delta_S = L(S1, S0) * ln(U1 / U0)
                + L(S1, S0) * ln(F1 / F0)
                + L(S1, S0) * ln(A1 / A0)
    Guarantees exact zero residual, time-reversal symmetry, and factor-order invariance.
    """
    if not baseline_users or not (len(baseline_users) == len(baseline_orders) == len(baseline_totals)):
        raise ValueError("Baseline users, orders, and totals must be non-empty and equal length.")

    u1 = _finite_number(current_users, "current_users")
    n1 = _finite_number(current_orders, "current_orders")
    s1 = _finite_number(current_total, "current_total")
    u0 = statistics.mean(_finite_number(v, "baseline_users") for v in baseline_users)
    n0 = statistics.mean(_finite_number(v, "baseline_orders") for v in baseline_orders)
    s0 = statistics.mean(_finite_number(v, "baseline_totals") for v in baseline_totals)

    if any(x <= 0 for x in (u0, u1, n0, n1, s0, s1)):
        return {
            "status": "undefined_positive_domain",
            "reason": "LMDI logarithmic decomposition requires strictly positive users, orders, and total.",
        }

    f0, f1 = n0 / u0, n1 / u1
    a0, a1 = s0 / n0, s1 / n1
    delta_total = s1 - s0
    weight = _logarithmic_mean(s1, s0)

    users_effect = weight * math.log(u1 / u0)
    freq_effect = weight * math.log(f1 / f0)
    aov_effect = weight * math.log(a1 / a0)
    reconciliation_error = (users_effect + freq_effect + aov_effect) - delta_total

    def _contrib(eff: float) -> float | None:
        return eff / delta_total if abs(delta_total) > 1e-12 else None

    return {
        "status": "observed",
        "method": "LMDI-I (Logarithmic Mean Divisia Index)",
        "identity": "GMV = Active_Customers (U) * Orders_Per_Customer (F) * AOV (A)",
        "baseline_total": s0,
        "current_total": s1,
        "total_delta": delta_total,
        "logarithmic_weight": weight,
        "factors": {
            "users": {
                "label": "购买人数 (U)",
                "baseline": u0,
                "current": u1,
                "change_rate": (u1 - u0) / u0,
                "effect": users_effect,
                "contribution_rate": _contrib(users_effect),
            },
            "frequency": {
                "label": "人均下单频次 (F)",
                "baseline": f0,
                "current": f1,
                "change_rate": (f1 - f0) / f0,
                "effect": freq_effect,
                "contribution_rate": _contrib(freq_effect),
            },
            "aov": {
                "label": "客单价 (A)",
                "baseline": a0,
                "current": a1,
                "change_rate": (a1 - a0) / a0,
                "effect": aov_effect,
                "contribution_rate": _contrib(aov_effect),
            },
        },
        "reconciliation_error": reconciliation_error,
    }


def _validate_baseline_config(config: dict[str, Any]) -> tuple[int, int, float, float]:
    unknown = set(config) - {"weeks", "min_observations", "sigma", "robust_sigma"}
    if unknown:
        raise ValueError(f"Unknown baseline config fields: {sorted(unknown)}")
    weeks = config.get("weeks", 8)
    minimum = config.get("min_observations", 6)
    sigma = config.get("sigma", 2.0)
    robust_sigma = config.get("robust_sigma", 3.0)
    if type(weeks) is not int or type(minimum) is not int or not (2 <= minimum <= weeks <= 52):
        raise ValueError("Baseline requires integers satisfying 2 <= min_observations <= weeks <= 52.")
    sigma_val = _finite_number(sigma, "sigma")
    robust_val = _finite_number(robust_sigma, "robust_sigma")
    if sigma_val <= 0 or robust_val <= 0:
        raise ValueError("sigma and robust_sigma must be positive.")
    return weeks, minimum, sigma_val, robust_val


def compute_evidence_sha256(evidence: dict[str, Any]) -> str:
    """Deterministic SHA-256 fingerprint of an evidence payload (excluding the hash field itself)."""
    clean = {k: v for k, v in evidence.items() if k != "evidence_sha256"}
    encoded = json.dumps(clean, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def analyze_series(payload: dict[str, Any]) -> dict[str, Any]:
    """Run full deterministic anomaly analysis (parametric + robust MAD) on a standardized JSON payload."""
    target = date.fromisoformat(payload["target_date"])
    target_text = target.isoformat()
    metric = payload["metric"]
    if not isinstance(metric.get("name"), str) or not isinstance(metric.get("unit"), str):
        raise ValueError("metric.name and metric.unit must be strings.")
    kind = metric.get("kind")
    if kind not in VALID_METRIC_KINDS:
        raise ValueError(f"metric.kind must be one of {sorted(VALID_METRIC_KINDS)}; got {kind!r}")

    weeks, minimum, sigma, robust_sigma = _validate_baseline_config(payload.get("baseline", {}))
    series = normalize_series(payload["series"])

    result: dict[str, Any] = {
        "rule_version": RULE_VERSION,
        "metric": metric,
        "target_date": target_text,
        "review_status": "pending_human_review",
        "baseline_rule": {
            "mode": "same_weekday",
            "weeks": weeks,
            "min_observations": minimum,
            "sigma": sigma,
            "robust_sigma": robust_sigma,
            "ddof": 1,
        },
    }

    if series.get(target_text) is None:
        result["signal"] = {"status": "unobserved", "is_anomaly": None}
        result["robust_signal"] = {"status": "unobserved", "is_anomaly": None}
        result["evidence_sha256"] = compute_evidence_sha256(result)
        return result

    # Strictly past-only same-weekday dates (d < target_date)
    candidate_dates = sorted((target - timedelta(weeks=i)).isoformat() for i in range(1, weeks + 1))
    baseline_dates = [d for d in candidate_dates if series.get(d) is not None]
    if len(baseline_dates) < minimum:
        insuff = {
            "status": "insufficient_history",
            "is_anomaly": None,
            "baseline_dates": baseline_dates,
            "available_observations": len(baseline_dates),
            "required_observations": minimum,
        }
        result["signal"] = insuff
        result["robust_signal"] = dict(insuff)
        result["evidence_sha256"] = compute_evidence_sha256(result)
        return result

    baseline_values = [series[d] for d in baseline_dates]  # type: ignore[misc]
    mean = statistics.mean(baseline_values)  # type: ignore[arg-type]
    std = statistics.stdev(baseline_values)  # type: ignore[arg-type]  # ddof=1
    current = series[target_text]
    assert current is not None

    lower = mean - sigma * std
    upper = mean + sigma * std
    is_candidate = current < lower or current > upper
    delta = current - mean

    result["signal"] = {
        "status": "candidate" if is_candidate else "within_limits",
        "is_anomaly": is_candidate,
        "direction": "up" if delta > 0 else ("down" if delta < 0 else "flat"),
        "current": current,
        "mean": mean,
        "sample_std": std,
        "lower": lower,
        "upper": upper,
        "delta": delta,
        "change_rate": delta / mean if abs(mean) > 1e-12 else None,
        "z_score": delta / std if std > 0 else None,
        "zero_variance": std == 0,
        "baseline_dates": baseline_dates,
        "baseline_values": baseline_values,
        "baseline_is_past_only": all(d < target_text for d in baseline_dates),
    }

    result["robust_signal"] = robust_baseline_signal(
        current=current,
        baseline_dates=baseline_dates,
        baseline_values=baseline_values,  # type: ignore[arg-type]
        sample_std=std,
        parametric_is_anomaly=is_candidate,
        robust_sigma=robust_sigma,
    )

    last_month_end = target.replace(day=1) - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)
    previous_month_end = last_month_start - timedelta(days=1)
    previous_month_start = previous_month_end.replace(day=1)

    result["trends"] = {
        "last_7_vs_previous_7": period_comparison(
            series,
            calendar_days(target - timedelta(days=6), target),
            calendar_days(target - timedelta(days=13), target - timedelta(days=7)),
            kind,
        ),
        "last_complete_month_vs_previous": period_comparison(
            series,
            calendar_days(last_month_start, last_month_end),
            calendar_days(previous_month_start, previous_month_end),
            kind,
        ),
    }

    slices = payload.get("slices") or []
    if slices and kind != "additive":
        result["contributions"] = {"status": "not_additive_requires_source_analysis"}
    else:
        result["contributions"] = dimension_contributions(slices, series, baseline_dates, target_text)

    result["evidence_sha256"] = compute_evidence_sha256(result)
    return result


def scan_series(
    metric: dict[str, Any],
    records: list[dict[str, Any]],
    baseline: dict[str, Any] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Scan all calendar days in a range and return control-chart points + robust contamination flags."""
    series = normalize_series(records)
    if not series:
        raise ValueError("Series is empty; cannot scan.")

    all_dates = sorted(series.keys())
    start = date.fromisoformat(start_date) if start_date else date.fromisoformat(all_dates[0])
    end = date.fromisoformat(end_date) if end_date else date.fromisoformat(all_dates[-1])
    if end < start:
        raise ValueError("end_date must be >= start_date.")

    weeks, minimum, sigma, robust_sigma = _validate_baseline_config(baseline or {})
    points: list[dict[str, Any]] = []
    counts = {
        "total_calendar_days": 0,
        "evaluable_days": 0,
        "candidate_days": 0,
        "robust_candidate_days": 0,
        "masked_by_contamination_days": 0,
        "within_limits_days": 0,
        "insufficient_history_days": 0,
        "unobserved_days": 0,
    }

    for day_str in calendar_days(start, end):
        counts["total_calendar_days"] += 1
        day_obj = date.fromisoformat(day_str)
        val = series.get(day_str)
        if val is None:
            counts["unobserved_days"] += 1
            points.append({"date": day_str, "value": None, "status": "unobserved", "is_anomaly": None})
            continue

        cand_dates = sorted((day_obj - timedelta(weeks=i)).isoformat() for i in range(1, weeks + 1))
        base_dates = [d for d in cand_dates if series.get(d) is not None]
        if len(base_dates) < minimum:
            counts["insufficient_history_days"] += 1
            points.append(
                {
                    "date": day_str,
                    "value": val,
                    "status": "insufficient_history",
                    "is_anomaly": None,
                }
            )
            continue

        base_vals = [series[d] for d in base_dates]  # type: ignore[misc]
        mean = statistics.mean(base_vals)  # type: ignore[arg-type]
        std = statistics.stdev(base_vals)  # type: ignore[arg-type]
        lower = mean - sigma * std
        upper = mean + sigma * std
        is_cand = val < lower or val > upper
        rob = robust_baseline_signal(
            current=val,
            baseline_dates=base_dates,
            baseline_values=base_vals,  # type: ignore[arg-type]
            sample_std=std,
            parametric_is_anomaly=is_cand,
            robust_sigma=robust_sigma,
        )

        counts["evaluable_days"] += 1
        if is_cand:
            counts["candidate_days"] += 1
        else:
            counts["within_limits_days"] += 1
        if rob["is_anomaly"]:
            counts["robust_candidate_days"] += 1
        if rob["agreement"] == "masked_by_baseline_outlier":
            counts["masked_by_contamination_days"] += 1

        delta = val - mean
        points.append(
            {
                "date": day_str,
                "value": val,
                "status": "candidate" if is_cand else "within_limits",
                "is_anomaly": is_cand,
                "direction": "up" if delta > 0 else ("down" if delta < 0 else "flat"),
                "mean": mean,
                "sample_std": std,
                "lower": lower,
                "upper": upper,
                "delta": delta,
                "change_rate": delta / mean if abs(mean) > 1e-12 else None,
                "z_score": delta / std if std > 0 else None,
                "robust_median": rob["median"],
                "robust_lower": rob["lower"],
                "robust_upper": rob["upper"],
                "robust_is_anomaly": rob["is_anomaly"],
                "robust_z_score": rob["robust_z_score"],
                "baseline_contaminated": rob["baseline_contamination"]["detected"],
                "agreement": rob["agreement"],
            }
        )

    candidates = [
        p for p in points if p.get("is_anomaly") is True or p.get("agreement") == "masked_by_baseline_outlier"
    ]
    candidates.sort(
        key=lambda p: max(
            abs(p["z_score"]) if p.get("z_score") is not None else 0.0,
            abs(p["robust_z_score"]) if p.get("robust_z_score") is not None else 0.0,
        ),
        reverse=True,
    )

    return {
        "rule_version": RULE_VERSION,
        "metric": metric,
        "date_range": {"start": start.isoformat(), "end": end.isoformat()},
        "summary": counts,
        "candidates": candidates,
        "points": points,
    }
