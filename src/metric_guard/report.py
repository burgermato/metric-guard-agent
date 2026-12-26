"""Render auditable Markdown reports and Human-in-the-Loop review artifacts from evidence JSON."""

from __future__ import annotations

import json
from typing import Any


def _fmt_num(val: float | None, decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    return f"{val:,.{decimals}f}"


def _fmt_pct(val: float | None, decimals: int = 1) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100:+.{decimals}f}%"


def build_human_review_stub(evidence: dict[str, Any]) -> dict[str, Any]:
    """Create a pending human review record tied to the exact evidence SHA-256."""
    return {
        "status": "pending_human_review",
        "reviewer": None,
        "reviewed_at": None,
        "target_date": evidence.get("target_date"),
        "metric": evidence.get("metric", {}).get("name"),
        "evidence_sha256": evidence.get("evidence_sha256"),
        "rule_version": evidence.get("rule_version"),
        "is_false_positive": None,
        "confirmed_root_causes": [],
        "notes": "",
    }


def render_markdown_report(evidence: dict[str, Any], top_n: int = 5) -> str:
    """Render a structured Markdown anomaly diagnosis report strictly from computed evidence."""
    metric = evidence["metric"]
    target = evidence["target_date"]
    signal = evidence["signal"]
    robust = evidence.get("robust_signal") or {}
    unit = metric["unit"]
    lines: list[str] = []

    lines.append(f"# 指标异动诊断报告：{metric['name']}（{target}）")
    lines.append("")
    lines.append(f"- **复核状态**：`{evidence.get('review_status', 'pending_human_review')}`（AI 仅输出统计证据与待验证线索，不代签业务根因）")
    lines.append(f"- **规则版本**：`{evidence.get('rule_version')}`")
    lines.append(f"- **证据哈希 (SHA-256)**：`{evidence.get('evidence_sha256', '')[:16]}...`")
    lines.append("")

    # 1. Conclusion
    lines.append("## 1. 结论摘要")
    status = signal["status"]
    if status == "unobserved":
        lines.append(f"- 目标日 `{target}` 无有效观测数据（未到齐或缺失），引擎按规则标记为 `unobserved`，**不补零、不触发异常告警**。")
    elif status == "insufficient_history":
        lines.append(
            f"- 目标日 `{target}` 可用历史同星期样本仅 {signal.get('available_observations')} 天"
            f"（要求至少 {signal.get('required_observations')} 天），标记为 `insufficient_history`，不强行判定异常。"
        )
    else:
        if robust.get("agreement") == "masked_by_baseline_outlier":
            contam = robust["baseline_contamination"]
            lines.append(
                f"- **⚠️ 触发稳健防线预警（历史基线污染导致 2σ 掩蔽漏报）**："
                f"传统参数法 `μ ± 2s` 因历史基线中存在极端点 `{', '.join(contam['outlier_dates'])}`"
                f"（标准差被放大 `{_fmt_num(contam['std_inflation_ratio'])}x`）而未触发；"
                f"但 **Robust Median+MAD** 检出显著偏离（中位数 {_fmt_num(robust['median'])} → 当日 {_fmt_num(signal['current'])} {unit}，"
                f"变化 {_fmt_pct(robust['change_rate'])}，robust z = `{_fmt_num(robust['robust_z_score'])}`）。"
            )
        else:
            verdict = "触发统计异动候选（超 2σ 界限）" if signal["is_anomaly"] else "处于同星期 2σ 正常波动区间内"
            lines.append(
                f"- **{verdict}**：当日 `{metric['name']}` 为 **{_fmt_num(signal['current'])} {unit}**，"
                f"同星期基线均值 **{_fmt_num(signal['mean'])} {unit}**，变化 **{_fmt_num(signal['delta'])} {unit}**"
                f"（{_fmt_pct(signal['change_rate'])}，z-score = `{_fmt_num(signal['z_score'])}`）。"
            )
    lines.append("")

    # 2. Signal & Robust Comparison & Trends
    if status in {"candidate", "within_limits"}:
        lines.append("## 2. 双轨统计检测（参数法 2σ vs 稳健法 Median+MAD）")
        lines.append("")
        lines.append("| 指标项 | 参数法 (Mean ± 2s) | 稳健法 (Median ± 3·σ_MAD) |")
        lines.append("| --- | ---: | ---: |")
        lines.append(f"| 当日实测 | {_fmt_num(signal['current'])} {unit} | {_fmt_num(signal['current'])} {unit} |")
        lines.append(f"| 中心基线 (n={len(signal['baseline_dates'])}) | {_fmt_num(signal['mean'])} {unit} | {_fmt_num(robust.get('median'))} {unit} |")
        lines.append(f"| 离散度 (s / σ_MAD) | {_fmt_num(signal['sample_std'])} {unit} | {_fmt_num(robust.get('sigma_mad'))} {unit} |")
        lines.append(
            f"| 正常阈值区间 | [{_fmt_num(signal['lower'])}, {_fmt_num(signal['upper'])}] "
            f"| [{_fmt_num(robust.get('lower'))}, {_fmt_num(robust.get('upper'))}] |"
        )
        lines.append(f"| 偏离得分 (z / robust_z) | {_fmt_num(signal['z_score'])} | {_fmt_num(robust.get('robust_z_score'))} |")
        lines.append(f"| 判定状态 | `{signal['status']}` | `{robust.get('status')}` |")
        lines.append("")
        lines.append(f"- **同星期历史基线日期（严格早于目标日）**：`{', '.join(signal['baseline_dates'])}`")

        contam = robust.get("baseline_contamination") or {}
        if contam.get("detected"):
            lines.append(
                f"- **历史基线污染审计**：检测到基线含极端历史点 `{', '.join(contam['outlier_dates'])}`，"
                f"参数法标准差较稳健 σ_MAD 膨胀 `{_fmt_num(contam.get('std_inflation_ratio'))}x`（双轨一致性：`{robust.get('agreement')}`）。"
            )

        trends = evidence.get("trends", {})
        w7 = trends.get("last_7_vs_previous_7", {})
        m1 = trends.get("last_complete_month_vs_previous", {})
        if w7.get("status") == "observed":
            lines.append(
                f"- **近 7 天 vs 前 7 天**：{_fmt_num(w7['current'])} vs {_fmt_num(w7['previous'])} {unit}"
                f"（{_fmt_pct(w7['change_rate'])}）"
            )
        else:
            lines.append(f"- **近 7 天 vs 前 7 天**：`{w7.get('status')}`")

        if m1.get("status") == "observed":
            lines.append(
                f"- **最近完整月 vs 上一完整月**：总额 {_fmt_pct(m1['change_rate'])}，"
                f"日均 {_fmt_pct(m1['daily_average_change_rate'])}"
            )
        else:
            lines.append(f"- **最近完整月 vs 上一完整月**：`{m1.get('status')}`")
        lines.append("")

        # 2b. Exact SQL Period Audit for Non-Additive Metrics
        p_audit = evidence.get("exact_period_audit")
        if p_audit:
            lines.append("## 2b. 非加总指标真期间 SQL 核算与朴素聚合偏差审计")
            lines.append("")
            lines.append("| 周期窗口 | 真期间 SQL 值 (当期 vs 上期) | 真实变化率 | 朴素日聚合值 | 偏差率 |")
            lines.append("| --- | --- | ---: | --- | ---: |")
            for win_key, label in [
                ("last_7_vs_previous_7", "近 7 天 vs 前 7 天"),
                ("last_complete_month_vs_previous", "最近完整月 vs 上月"),
            ]:
                item = p_audit.get(win_key, {})
                if item.get("status") == "observed":
                    lines.append(
                        f"| {label} | {_fmt_num(item['exact_current'])} vs {_fmt_num(item['exact_previous'])} "
                        f"| {_fmt_pct(item['exact_change_rate'])} "
                        f"| {_fmt_num(item['naive_current'])} vs {_fmt_num(item['naive_previous'])} "
                        f"| {_fmt_pct(item['current_bias_rate'])} |"
                    )
                else:
                    lines.append(f"| {label} | `{item.get('status')}` | N/A | N/A | N/A |")
            lines.append("")

        # 3. LMDI 3-Factor & Symmetric 2-Factor Decomposition
        lmdi = evidence.get("lmdi_decomposition")
        if lmdi and lmdi.get("status") == "observed":
            lines.append("## 3. LMDI-I 三因子精确无残差分解（`GMV = U × F × A`）")
            lines.append(f"- 恒等式：`{lmdi['identity']}`（对账误差：`{lmdi['reconciliation_error']:.2e}`）")
            lines.append("")
            lines.append("| 驱动因子 | 基线 → 当日 | 因子变化率 | 贡献额 | 贡献占比 |")
            lines.append("| --- | --- | ---: | ---: | ---: |")
            for key in ("users", "frequency", "aov"):
                f = lmdi["factors"][key]
                lines.append(
                    f"| {f['label']} | {_fmt_num(f['baseline'], 2)} → {_fmt_num(f['current'], 2)} "
                    f"| {_fmt_pct(f['change_rate'])} | {_fmt_num(f['effect'])} {unit} | {_fmt_pct(f['contribution_rate'])} |"
                )
            lines.append("")
        elif evidence.get("factor_decomposition"):
            fdec = evidence["factor_decomposition"]
            lines.append("## 3. 对称乘积因素分解")
            if fdec.get("status") == "observed":
                lines.append(f"- 恒等式：`{fdec['identity']}`（对账误差：`{fdec['reconciliation_error']:.2e}`）")
                lines.append("")
                lines.append("| 驱动因子 | 贡献额 | 贡献占比 |")
                lines.append("| --- | ---: | ---: |")
                lines.append(
                    f"| 量驱动 ({fdec['volume_name']}) | {_fmt_num(fdec['volume_effect'])} {unit} | {_fmt_pct(fdec['volume_contribution_rate'])} |"
                )
                lines.append(
                    f"| 价驱动 ({fdec['rate_name']}) | {_fmt_num(fdec['rate_effect'])} {unit} | {_fmt_pct(fdec['rate_contribution_rate'])} |"
                )
            else:
                lines.append(f"- 因素分解状态：`{fdec.get('status')}`")
            lines.append("")

        # 4. Dimension Contributions
        contribs = evidence.get("contributions", {})
        if contribs:
            lines.append("## 4. 人货场维度贡献拆解（严格对账）")
            if contribs.get("status") == "not_additive_requires_source_analysis":
                lines.append("- 当前指标非可加总类型（`ratio` 或 `distinct_count`），按统计防线不套用可加总维度增量拆解，已于 2b 节提供真期间 SQL 核算。")
            else:
                for dim, detail in contribs.items():
                    lines.append(f"### 维度：`{dim}`")
                    if detail.get("status") != "observed":
                        lines.append(f"- 状态：`{detail.get('status')}`")
                        continue
                    lines.append(f"- 贡献和与总增量对账误差：`{detail['reconciliation_error']:.2e}`")
                    lines.append("")
                    lines.append("| 细分项 | 当日值 | 基线均值 | 增量 Δ | 有符号贡献率 |")
                    lines.append("| --- | ---: | ---: | ---: | ---: |")
                    rows = detail["rows"]
                    for row in rows[:top_n]:
                        lines.append(
                            f"| {row['segment']} | {_fmt_num(row['current'])} | {_fmt_num(row['baseline_mean'])} "
                            f"| {_fmt_num(row['delta'])} | {_fmt_pct(row['signed_contribution_rate'])} |"
                        )
                    if len(rows) > top_n:
                        rest = rows[top_n:]
                        rest_cur = sum(r["current"] for r in rest)
                        rest_base = sum(r["baseline_mean"] for r in rest)
                        rest_delta = sum(r["delta"] for r in rest)
                        total_d = signal["delta"]
                        rest_rate = rest_delta / total_d if abs(total_d) > 1e-12 else None
                        lines.append(
                            f"| 其余 {len(rest)} 项合计 | {_fmt_num(rest_cur)} | {_fmt_num(rest_base)} "
                            f"| {_fmt_num(rest_delta)} | {_fmt_pct(rest_rate)} |"
                        )
                    lines.append("")

    # 5. Operational clues
    clues = evidence.get("operational_clues")
    if clues:
        lines.append("## 5. 同期内部线索（待人工核验，非已证实因果）")
        events = clues.get("active_events") or []
        if not events:
            lines.append("- 同期未查询到已登记的内部活动或系统变更记录；建议人工核查上游链路、价格/库存或外部舆情。")
        else:
            lines.append("| 事件ID | 名称 | 类型 | 涉及渠道 | 券核销数 | 备注 |")
            lines.append("| --- | --- | --- | --- | ---: | --- |")
            for ev in events:
                lines.append(
                    f"| {ev['campaign_id']} | {ev['campaign_name']} | {ev['event_type']} "
                    f"| {ev['target_channel']} | {ev['voucher_redemptions']} | {ev['notes']} |"
                )
        lines.append("")
        lines.append(f"> 说明：{clues.get('interpretation_boundary', '')}")
        lines.append("")

    # 6. Human Review Stub
    lines.append("## 6. 人工复核签收模板（Human-in-the-Loop）")
    lines.append("```json")
    lines.append(json.dumps(build_human_review_stub(evidence), ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines) + "\n"
