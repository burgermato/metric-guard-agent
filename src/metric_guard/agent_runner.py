"""Natural-language Agent orchestrator backed by real JSON-RPC 2.0 MCP tool calls.

Interprets Chinese/English analytics questions into deterministic MCP tool invocations
(inspect_dataset -> scan_anomalies / analyze_anomaly -> get_operational_clues -> render_review_report),
records the full auditable tool-call trace, and optionally supports BYOK OpenAI-compatible
narrative polishing under strict anti-hallucination guardrails.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re
import time
from typing import Any
from urllib import error as url_error
from urllib import request as url_request

from .mcp_server import MetricGuardMCPServer

DEFAULT_YEAR = 2026

METRIC_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("aov", ("客单价", "均价", "篮均", "aov", "average order value")),
    ("active_customers", ("活跃用户", "购买人数", "客户数", "用户数", "dau", "active_customers", "customers")),
    ("orders", ("订单数", "订单量", "单量", "笔数", "orders")),
    ("gmv", ("gmv", "销售额", "营收", "交易额", "成交额", "消费额", "销售", "收入", "sales")),
]

PRESET_PROMPTS: list[dict[str, str]] = [
    {
        "label": "⚠️ 排查 6/11 暴跌",
        "prompt": "帮我查一下 2026-06-11 GMV 为什么暴跌了，主要受哪个渠道影响？",
    },
    {
        "label": "💎 拆解 6/3 量价驱动",
        "prompt": "2026-06-03 GMV 暴涨是订单量拉的还是客单价拉的？",
    },
    {
        "label": "🔥 诊断 5/16 闪购大促",
        "prompt": "分析 2026-05-16 的 GMV 异动，做人货场拆解并核查同期活动线索。",
    },
    {
        "label": "🚫 核验 6/18 缺数陷阱",
        "prompt": "2026-06-18 是不是业务崩盘了？帮我核查一下数据状态。",
    },
    {
        "label": "📈 扫描上半年 GMV 异动",
        "prompt": "扫描整个上半年的 GMV 异动候选，列出最值得关注的前几个日期。",
    },
]


def parse_question(question: str, default_year: int = DEFAULT_YEAR) -> dict[str, Any]:
    """Extract target date, metric, and intent ('diagnose' vs 'scan') from natural language."""
    text = question.strip()
    lowered = text.lower()

    # 1. Extract date: ISO YYYY-MM-DD, YYYY/MM/DD, or Chinese M月D日/号
    target_date: str | None = None
    iso_match = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if iso_match:
        y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        target_date = date(y, m, d).isoformat()
    else:
        cn_match = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", text)
        if cn_match:
            m, d = int(cn_match.group(1)), int(cn_match.group(2))
            target_date = date(default_year, m, d).isoformat()
        else:
            slash_md = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", text)
            if slash_md:
                m, d = int(slash_md.group(1)), int(slash_md.group(2))
                target_date = date(default_year, m, d).isoformat()

    # 2. Extract metric (default to gmv if comparing orders vs aov or general sales)
    metric = "gmv"
    if not (("订单" in text or "单量" in text) and ("客单价" in text or "aov" in lowered)):
        for m_key, kws in METRIC_KEYWORDS:
            if any(kw in lowered for kw in kws):
                metric = m_key
                break

    # 3. Determine intent
    scan_hints = ("扫描", "全部", "总览", "有哪些", "上半年", "所有异动", "scan", "overview")
    if target_date and not any(h in lowered for h in scan_hints):
        intent = "diagnose"
    elif target_date:
        intent = "diagnose"
    else:
        intent = "scan"

    return {
        "question": text,
        "intent": intent,
        "metric": metric,
        "target_date": target_date,
    }


def _fmt_num(val: float | None, decimals: int = 2) -> str:
    return "N/A" if val is None else f"{val:,.{decimals}f}"


def _fmt_pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val * 100:+.1f}%"


def build_grounded_summary(parsed: dict[str, Any], artifacts: dict[str, Any]) -> str:
    """Build a concise, strictly grounded executive narrative from computed MCP outputs."""
    if parsed["intent"] == "scan":
        scan = artifacts["scan"]
        s = scan["summary"]
        metric_name = scan["metric"]["name"]
        unit = scan["metric"]["unit"]
        top_cands = scan["candidates"][:4]
        lines = [
            f"已完成 **{metric_name}** 全区间同星期 `μ ± 2s` 扫描（共 {s['total_calendar_days']} 天，"
            f"可评估 {s['evaluable_days']} 天，检出统计候选 **{s['candidate_days']} 天**，"
            f"显式标记未观测缺失日 **{s['unobserved_days']} 天**）。",
            "",
            "**最值得优先人工复核的 Top 统计候选：**",
        ]
        for c in top_cands:
            arrow = "偏高" if c["direction"] == "up" else "偏低"
            lines.append(
                f"- `{c['date']}`（{arrow}）：实测 **{_fmt_num(c['value'])} {unit}** vs 同星期基线 "
                f"{_fmt_num(c['mean'])} {unit}（**{_fmt_pct(c['change_rate'])}**，z = `{_fmt_num(c['z_score'])}`）"
            )
        if scan.get("unobserved_dates"):
            lines.append("")
            lines.append(
                f"🛡️ **缺数保护已生效**：`{', '.join(scan['unobserved_dates'])}` 无有效观测记录，"
                "已标为 `unobserved`，未补零触发虚假暴跌。"
            )
        lines.append("")
        lines.append("> 注：以上均为统计候选与数据事实，当前复核状态为 `pending_human_review`，请结合业务证据确认。")
        return "\n".join(lines)

    ev = artifacts["analysis"]
    sig = ev["signal"]
    target = ev["target_date"]
    metric_name = ev["metric"]["name"]
    unit = ev["metric"]["unit"]
    status = sig["status"]

    if status == "unobserved":
        clues = ev.get("operational_clues", {}).get("active_events") or []
        clue_text = (
            f"同期系统日志记录到：`{clues[0]['campaign_name']}`（{clues[0]['notes']}）。"
            if clues
            else "同期未查到已登记日志，建议优先排查上游 ETL 任务与分区水位。"
        )
        return (
            f"🛡️ **这不是业务崩盘，而是未观测缺失日（`unobserved`）！**\n\n"
            f"- 经只读审计，`{target}` 在订单事实表中**没有任何有效记录**。\n"
            f"- MetricGuard 统计防线严格拒绝自动补零，因此判定 `is_anomaly = null`，避免产生 `-100%` 虚假暴跌告警。\n"
            f"- **同期线索**：{clue_text}\n\n"
            "> 复核状态：`pending_human_review`（建议待数据补齐后再重新执行诊断）。"
        )

    if status == "insufficient_history":
        return (
            f"ℹ️ **`{target}` 历史同星期样本不足（`insufficient_history`）**\n\n"
            f"- 仅观测到 {sig['available_observations']} 个历史同星期样本（规则要求至少 {sig['required_observations']} 个），"
            "引擎按边界保护拒答，不强行计算不稳定标准差。"
        )

    verdict = "触发统计异动候选" if sig["is_anomaly"] else "处于正常波动区间内"
    lines = [
        f"### 诊断结论：`{target}` {metric_name} **{verdict}**",
        "",
        f"- **统计信号**：当日 **{_fmt_num(sig['current'])} {unit}** vs 同星期基线均值 "
        f"{_fmt_num(sig['mean'])} {unit}，变化 **{_fmt_num(sig['delta'])} {unit}**"
        f"（**{_fmt_pct(sig['change_rate'])}**，z-score = `{_fmt_num(sig['z_score'])}`）。",
    ]

    fdec = ev.get("factor_decomposition")
    if fdec and fdec.get("status") == "observed":
        v_rate = fdec["volume_contribution_rate"]
        r_rate = fdec["rate_contribution_rate"]
        driver = "订单量主导（量驱动）" if abs(v_rate or 0) >= abs(r_rate or 0) else "客单价主导（价驱动）"
        lines.append(
            f"- **量价对称分解（`GMV = Orders × AOV`）**：**{driver}** —— "
            f"订单量贡献 **{_fmt_num(fdec['volume_effect'])} {unit} ({_fmt_pct(v_rate)})**，"
            f"客单价贡献 **{_fmt_num(fdec['rate_effect'])} {unit} ({_fmt_pct(r_rate)})**"
            f"（对账误差 `{fdec['reconciliation_error']:.2e}`）。"
        )

    contribs = ev.get("contributions", {})
    if contribs.get("status") == "not_additive_requires_source_analysis":
        lines.append(
            "- **非加总防线**：当前指标属于 `ratio` / `distinct_count`，已拦截可加总维度增量拆解，请回源核查分子分母或期间去重。"
        )
    elif isinstance(contribs, dict):
        highlights = []
        dim_labels = {"channel": "渠道", "category": "品类", "customer_tier": "客户分层"}
        for dim in ("channel", "category", "customer_tier"):
            detail = contribs.get(dim)
            if detail and detail.get("status") == "observed" and detail.get("rows"):
                top = detail["rows"][0]
                highlights.append(
                    f"{dim_labels.get(dim, dim)} Top 1 为 **`{top['segment']}`**（{_fmt_num(top['delta'])} {unit}，贡献 {_fmt_pct(top['signed_contribution_rate'])}）"
                )
        if highlights:
            lines.append("- **人货场关键定位（已严格对账）**：" + "；".join(highlights) + "。")

    clues = ev.get("operational_clues", {}).get("active_events") or []
    if clues:
        ev0 = clues[0]
        lines.append(
            f"- **同期内部线索（待人工核验，非已证实因果）**：`{ev0['campaign_id']} {ev0['campaign_name']}`"
            f"（涉及 `{ev0['target_channel']}`，券核销 `{ev0['voucher_redemptions']}`）—— {ev0['notes']}"
        )
    else:
        lines.append("- **同期内部线索**：未检索到已登记内部活动或系统变更，需人工排查外部环境或链路。")

    lines.append("")
    lines.append(
        f"> 证据哈希：`{ev.get('evidence_sha256', '')[:16]}...` | 状态：`pending_human_review`（可切换至“单日深度归因与复核”签收并导出）。"
    )
    return "\n".join(lines)


def _optional_llm_polish(
    question: str,
    evidence_payload: dict[str, Any],
    api_key: str,
    base_url: str,
    model: str,
) -> tuple[str | None, str | None]:
    """Optional OpenAI-compatible chat completion strictly grounded on computed MCP evidence."""
    endpoint = base_url.rstrip("/") + "/chat/completions"
    system_prompt = (
        "你是 MetricGuard 严谨数据分析助手。严格基于用户提供的 JSON 统计证据回答问题：\n"
        "1. 禁止编造或修改任何数字，必须与 JSON 完全一致；\n"
        "2. 禁止将同期活动/日志直接断言为已证实因果，必须标注为“待人工核验的相关线索”；\n"
        "3. 若状态为 unobserved 或 insufficient_history，明确说明统计防线拒答原因；\n"
        "4. 输出简洁、结构化中文（250字以内）。"
    )
    body = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"问题：{question}\n\n确定性 MCP 计算证据：\n{json.dumps(evidence_payload, ensure_ascii=False)}",
            },
        ],
    }
    req = url_request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with url_request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"].strip()
        return content, None
    except (url_error.URLError, KeyError, ValueError, TimeoutError) as exc:
        return None, f"LLM 接口调用失败，已自动回退至确定性本地总结：{exc}"


def run_agent_session(
    question: str,
    db_path: str | Path,
    baseline: dict[str, Any] | None = None,
    llm_config: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Execute a full Skill-guided MCP tool-calling session and return trace + artifacts."""
    server = MetricGuardMCPServer(default_db=db_path)
    parsed = parse_question(question)
    base_cfg = baseline or {}
    steps: list[dict[str, Any]] = []
    artifacts: dict[str, Any] = {}
    req_id = 1

    def invoke(step_title: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal req_id
        rpc_req = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        req_id += 1
        t0 = time.perf_counter()
        rpc_res = server.handle_message(rpc_req)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        assert rpc_res is not None
        tool_result = rpc_res["result"]
        steps.append(
            {
                "step": len(steps) + 1,
                "title": step_title,
                "tool": tool_name,
                "elapsed_ms": elapsed_ms,
                "is_error": bool(tool_result.get("isError")),
                "request": rpc_req,
                "response_summary": tool_result.get("structuredContent"),
            }
        )
        return tool_result.get("structuredContent") or {}

    # Step 1: Always audit dataset metadata & data quality first (Skill Step 1-2)
    artifacts["audit"] = invoke("Step 1 · 元数据与数据质量只读审计", "inspect_dataset", {})

    if parsed["intent"] == "scan":
        scan_args: dict[str, Any] = {"metric": parsed["metric"], **base_cfg}
        artifacts["scan"] = invoke("Step 2 · 全区间同星期 2σ 异动扫描", "scan_anomalies", scan_args)
    else:
        target = parsed["target_date"]
        assert target is not None
        analyze_args: dict[str, Any] = {
            "target_date": target,
            "metric": parsed["metric"],
            **base_cfg,
        }
        artifacts["analysis"] = invoke("Step 2 · 确定性统计检测与严格对账拆解", "analyze_anomaly", analyze_args)
        artifacts["clues"] = invoke("Step 3 · 检索同期内部活动与系统线索", "get_operational_clues", {"target_date": target})
        artifacts["report"] = invoke(
            "Step 4 · 渲染带 SHA-256 哈希的可复核报告",
            "render_review_report",
            {"target_date": target, "metric": parsed["metric"]},
        )

    deterministic_summary = build_grounded_summary(parsed, artifacts)
    final_summary = deterministic_summary
    llm_note: str | None = None
    used_llm = False

    if llm_config and llm_config.get("api_key", "").strip():
        compact_evidence = artifacts.get("analysis") or artifacts.get("scan") or {}
        polished, err = _optional_llm_polish(
            question=question,
            evidence_payload=compact_evidence,
            api_key=llm_config["api_key"].strip(),
            base_url=llm_config.get("base_url", "https://api.deepseek.com/v1").strip(),
            model=llm_config.get("model", "deepseek-chat").strip(),
        )
        if polished:
            final_summary = polished
            used_llm = True
        else:
            llm_note = err

    return {
        "parsed": parsed,
        "steps": steps,
        "artifacts": artifacts,
        "summary_markdown": final_summary,
        "deterministic_summary": deterministic_summary,
        "used_llm": used_llm,
        "llm_note": llm_note,
    }
