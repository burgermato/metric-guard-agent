"""MetricGuard — Modern SaaS Data Analytics Workbench (Parametric 2σ + Robust MAD + LMDI-I + SQL Period Audit).

Run locally:
    streamlit run app/streamlit_app.py
"""

from __future__ import annotations

from datetime import datetime, timezone
import html
import json
from pathlib import Path
import sys
import tempfile
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
EVAL_DIR = REPO_ROOT / "eval"
for p in (str(SRC_DIR), str(EVAL_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from metric_guard.agent_runner import PRESET_PROMPTS, run_agent_session  # noqa: E402
from metric_guard.data_adapter import (  # noqa: E402
    RETAIL_DIMENSIONS,
    RETAIL_METRICS,
    CSVDataAdapter,
    SQLiteRetailAdapter,
)
from metric_guard.report import build_human_review_stub, render_markdown_report  # noqa: E402
from metric_guard.sample_data import build_demo_dataset  # noqa: E402
from run_eval import run_benchmark  # noqa: E402

st.set_page_config(
    page_title="MetricGuard | 经营指标统计学防误判与异动归因引擎",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

DIM_LABELS = {
    "channel": "场 · 渠道 (channel)",
    "category": "货 · 品类 (category)",
    "customer_tier": "人 · 客户分层 (customer_tier)",
}

EVAL_SHORT_LABELS = [
    "周期误报",
    "缺数陷阱",
    "真实检出",
    "样本不足",
    "防未来穿越",
    "非加总保护",
    "零边界保护",
    "维度对账",
    "基线污染掩蔽",
    "LMDI三因子",
    "真期间核算",
]

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', 'PingFang SC', 'Microsoft YaHei', -apple-system, BlinkMacSystemFont, sans-serif;
}

.block-container {
    padding-top: 1.25rem;
    padding-bottom: 2.5rem;
    max-width: 1360px;
}

.mg-hero {
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 58%, #2563eb 100%);
    border-radius: 16px;
    padding: 1.45rem 1.75rem;
    color: #ffffff;
    margin-bottom: 1.1rem;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.14);
}
.mg-hero-title {
    font-size: 1.55rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    margin: 0 0 0.35rem 0;
}
.mg-hero-sub {
    color: #cbd5e1;
    font-size: 0.92rem;
    margin: 0 0 0.95rem 0;
    line-height: 1.5;
}
.mg-pills { display: flex; flex-wrap: wrap; gap: 0.5rem; }
.mg-pill {
    display: inline-flex; align-items: center; gap: 0.35rem;
    background: rgba(255, 255, 255, 0.12); border: 1px solid rgba(255, 255, 255, 0.22);
    padding: 0.24rem 0.72rem; border-radius: 999px; font-size: 0.78rem; font-weight: 500; color: #f8fafc;
}

.mg-kpi {
    background: #ffffff; border: 1px solid #e2e8f0; border-top: 3px solid #2563eb;
    border-radius: 12px; padding: 1rem 1.15rem;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04), 0 4px 14px rgba(15, 23, 42, 0.03);
    height: 100%;
}
.mg-kpi.accent-emerald { border-top-color: #10b981; }
.mg-kpi.accent-rose { border-top-color: #ef4444; }
.mg-kpi.accent-amber { border-top-color: #f59e0b; }
.mg-kpi.accent-slate { border-top-color: #475569; }
.mg-kpi.accent-purple { border-top-color: #7c3aed; }

.mg-kpi-label { font-size: 0.78rem; font-weight: 600; color: #64748b; margin-bottom: 0.35rem; }
.mg-kpi-value { font-size: 1.48rem; font-weight: 700; color: #0f172a; font-variant-numeric: tabular-nums; line-height: 1.25; }
.mg-kpi-footer { margin-top: 0.45rem; display: flex; align-items: center; justify-content: space-between; gap: 0.4rem; flex-wrap: wrap; }
.mg-kpi-sub { font-size: 0.76rem; color: #64748b; }

.mg-badge { display: inline-block; padding: 0.14rem 0.52rem; border-radius: 999px; font-size: 0.74rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.mg-badge.blue { background: #eff6ff; color: #1d4ed8; }
.mg-badge.green { background: #ecfdf5; color: #047857; }
.mg-badge.red { background: #fef2f2; color: #b91c1c; }
.mg-badge.amber { background: #fffbeb; color: #b45309; }
.mg-badge.purple { background: #f5f3ff; color: #6d28d9; }
.mg-badge.slate { background: #f1f5f9; color: #475569; }

.mg-verdict {
    background: #ffffff; border: 1px solid #e2e8f0; border-left: 5px solid #2563eb;
    border-radius: 12px; padding: 0.95rem 1.2rem; margin-bottom: 1rem;
    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
}
.mg-verdict.danger { border-left-color: #ef4444; background: #fffafa; }
.mg-verdict.success { border-left-color: #10b981; background: #f8fffb; }
.mg-verdict.warn { border-left-color: #f59e0b; background: #fffdf5; }
.mg-verdict.purple { border-left-color: #7c3aed; background: #faf5ff; }
.mg-verdict-title { font-size: 1.02rem; font-weight: 700; color: #0f172a; margin-bottom: 0.25rem; }
.mg-verdict-desc { font-size: 0.87rem; color: #475569; line-height: 1.5; }

.mg-step-pill {
    display: inline-flex; align-items: center; gap: 0.4rem;
    background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px;
    padding: 0.45rem 0.8rem; font-size: 0.8rem; color: #0f172a;
}
.mg-dot { width: 8px; height: 8px; border-radius: 50%; background: #10b981; display: inline-block; }

.stTabs [data-baseweb="tab-list"] {
    background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;
    padding: 0.35rem; gap: 0.35rem; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}
.stTabs [data-baseweb="tab"] { border-radius: 8px; padding: 0.5rem 1rem; font-weight: 600; font-size: 0.88rem; color: #475569; }
.stTabs [aria-selected="true"] { background: #eff6ff !important; color: #1d4ed8 !important; }

.mg-side-card {
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px;
    padding: 0.8rem 0.9rem; font-size: 0.81rem; color: #334155; line-height: 1.65;
}

[data-testid="stVerticalBlockBorderWrapper"] {
    background: #ffffff; border-radius: 14px !important; border-color: #e2e8f0 !important;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04), 0 6px 18px rgba(15, 23, 42, 0.03);
}
</style>
"""


@st.cache_resource
def ensure_demo_db() -> Path:
    db_path = REPO_ROOT / "data" / "demo_retail.db"
    if not db_path.exists():
        build_demo_dataset(db_path.parent)
    return db_path


def fmt_pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val * 100:+.1f}%"


def fmt_num(val: float | None, decimals: int = 2) -> str:
    return "N/A" if val is None else f"{val:,.{decimals}f}"


def render_kpi_card(
    label: str,
    value: str,
    sub: str = "",
    badge: str = "",
    badge_tone: str = "blue",
    accent: str = "blue",
) -> None:
    badge_html = f'<span class="mg-badge {html.escape(badge_tone)}">{html.escape(badge)}</span>' if badge else ""
    sub_html = f'<span class="mg-kpi-sub">{html.escape(sub)}</span>' if sub else ""
    st.markdown(
        f"""
        <div class="mg-kpi accent-{html.escape(accent)}">
            <div class="mg-kpi-label">{html.escape(label)}</div>
            <div class="mg-kpi-value">{html.escape(value)}</div>
            <div class="mg-kpi-footer">{badge_html}{sub_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_verdict_banner(tone: str, title: str, desc: str) -> None:
    st.markdown(
        f"""
        <div class="mg-verdict {html.escape(tone)}">
            <div class="mg-verdict-title">{html.escape(title)}</div>
            <div class="mg-verdict-desc">{html.escape(desc)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def plot_control_chart(points: list[dict[str, Any]], metric_label: str, unit: str) -> go.Figure:
    df = pd.DataFrame(points)
    fig = go.Figure()

    eval_df = df[df["status"].isin(["candidate", "within_limits"])].copy()
    if not eval_df.empty:
        fig.add_trace(
            go.Scatter(x=eval_df["date"], y=eval_df["upper"], mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip")
        )
        fig.add_trace(
            go.Scatter(
                x=eval_df["date"],
                y=eval_df["lower"],
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(37, 99, 235, 0.11)",
                name="参数法 μ ± k·s 正常带",
                hoverinfo="skip",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=eval_df["date"],
                y=eval_df["mean"],
                mode="lines",
                line={"color": "#94a3b8", "width": 1.4, "dash": "dot"},
                name="同星期均值 μ",
            )
        )

    fig.add_trace(
        go.Scatter(
            x=df["date"],
            y=df["value"],
            mode="lines",
            line={"color": "#1e3a8a", "width": 2.2},
            name=f"实际观测值 ({unit})",
            connectgaps=False,
        )
    )

    cand_df = df[df["is_anomaly"] == True]  # noqa: E712
    if not cand_df.empty:
        fig.add_trace(
            go.Scatter(
                x=cand_df["date"],
                y=cand_df["value"],
                mode="markers",
                marker={"color": "#ef4444", "size": 9, "symbol": "diamond", "line": {"color": "#ffffff", "width": 1.4}},
                name="参数法 2σ 候选",
                text=[
                    f"<b>{r['date']}</b><br>实测: {r['value']:,.2f} {unit}<br>均值基线: {r['mean']:,.2f}<br>z={r['z_score']:.2f}"
                    if r.get("z_score") is not None
                    else f"<b>{r['date']}</b><br>实测: {r['value']:,.2f}"
                    for _, r in cand_df.iterrows()
                ],
                hoverinfo="text",
            )
        )

    # Highlight days masked from parametric 2-sigma by historical baseline contamination!
    if "agreement" in df.columns:
        masked_df = df[df["agreement"] == "masked_by_baseline_outlier"]
        if not masked_df.empty:
            fig.add_trace(
                go.Scatter(
                    x=masked_df["date"],
                    y=masked_df["value"],
                    mode="markers",
                    marker={"color": "#7c3aed", "size": 12, "symbol": "star", "line": {"color": "#ffffff", "width": 1.4}},
                    name="稳健 MAD 突破掩蔽检出",
                    text=[
                        f"<b>⚠️ {r['date']}（历史大促掩蔽）</b><br>实测: {r['value']:,.2f} {unit}<br>"
                        f"参数法 z={r['z_score']:.2f} (漏报)<br>稳健 MAD z={r['robust_z_score']:.2f} (检出)"
                        for _, r in masked_df.iterrows()
                    ],
                    hoverinfo="text",
                )
            )

    for md in df[df["status"] == "unobserved"]["date"].tolist():
        fig.add_vline(x=md, line_width=1.8, line_dash="dash", line_color="#f59e0b")
        fig.add_annotation(
            x=md,
            y=1.03,
            yref="paper",
            text=f"未观测缺失 {md}",
            showarrow=False,
            bgcolor="#fffbeb",
            bordercolor="#f59e0b",
            borderwidth=1,
            borderpad=3,
            font={"color": "#b45309", "size": 11},
        )

    fig.update_layout(
        template="plotly_white",
        title={"text": f"{metric_label} — 双轨统计控制图（参数 2σ + 稳健 MAD 掩蔽预警）", "font": {"size": 16, "color": "#0f172a"}},
        xaxis={
            "title": "",
            "showgrid": False,
            "rangeselector": {
                "buttons": [
                    {"count": 1, "label": "近 1 月", "step": "month", "stepmode": "backward"},
                    {"count": 3, "label": "近 3 月", "step": "month", "stepmode": "backward"},
                    {"step": "all", "label": "全量"},
                ],
                "bgcolor": "#f8fafc",
                "activecolor": "#dbeafe",
            },
        },
        yaxis={"title": unit, "gridcolor": "#eef2f6", "zerolinecolor": "#e2e8f0"},
        hovermode="x unified",
        height=445,
        margin={"l": 45, "r": 20, "t": 78, "b": 30},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.04, "xanchor": "right", "x": 1},
    )
    return fig


def plot_lmdi_waterfall(lmdi: dict[str, Any], unit: str) -> go.Figure:
    """Exact zero-residual LMDI-I 3-factor waterfall: Baseline -> Users -> Freq -> AOV -> Current."""
    s0 = lmdi["baseline_total"]
    s1 = lmdi["current_total"]
    fu = lmdi["factors"]["users"]
    ff = lmdi["factors"]["frequency"]
    fa = lmdi["factors"]["aov"]

    fig = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=["absolute", "relative", "relative", "relative", "total"],
            x=["同星期基线", "购买人数 (U)", "人均频次 (F)", "客单价 (A)", "当日实测"],
            y=[s0, fu["effect"], ff["effect"], fa["effect"], s1],
            text=[
                f"{s0:,.0f}",
                f"{fu['effect']:+,.0f}<br>({fmt_pct(fu['contribution_rate'])})",
                f"{ff['effect']:+,.0f}<br>({fmt_pct(ff['contribution_rate'])})",
                f"{fa['effect']:+,.0f}<br>({fmt_pct(fa['contribution_rate'])})",
                f"{s1:,.0f}",
            ],
            textposition="outside",
            connector={"line": {"color": "#cbd5e1", "width": 1.3, "dash": "dot"}},
            increasing={"marker": {"color": "#10b981"}},
            decreasing={"marker": {"color": "#ef4444"}},
            totals={"marker": {"color": "#1e3a8a"}},
        )
    )
    peak = max(s0, s1, s0 + fu["effect"], s0 + fu["effect"] + ff["effect"]) * 1.22
    fig.update_layout(
        template="plotly_white",
        title={"text": "LMDI-I 三因子精确分解瀑布图 (GMV = U × F × A)", "font": {"size": 15, "color": "#0f172a"}},
        yaxis={"title": unit, "gridcolor": "#eef2f6", "range": [0, peak]},
        xaxis={"showgrid": False},
        height=365,
        margin={"l": 45, "r": 20, "t": 55, "b": 30},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        showlegend=False,
    )
    return fig


def plot_factor_waterfall(fdec: dict[str, Any], unit: str) -> go.Figure:
    base_total = fdec["baseline_mean_volume"] * fdec["baseline_weighted_rate"]
    cur_total = fdec["current_volume"] * fdec["current_rate"]
    vol_eff = fdec["volume_effect"]
    rate_eff = fdec["rate_effect"]

    fig = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=["absolute", "relative", "relative", "total"],
            x=["同星期基线", "订单量贡献 (N)", "客单价贡献 (A)", "当日实测"],
            y=[base_total, vol_eff, rate_eff, cur_total],
            text=[
                f"{base_total:,.0f}",
                f"{vol_eff:+,.0f}<br>({fmt_pct(fdec['volume_contribution_rate'])})",
                f"{rate_eff:+,.0f}<br>({fmt_pct(fdec['rate_contribution_rate'])})",
                f"{cur_total:,.0f}",
            ],
            textposition="outside",
            connector={"line": {"color": "#cbd5e1", "width": 1.3, "dash": "dot"}},
            increasing={"marker": {"color": "#10b981"}},
            decreasing={"marker": {"color": "#ef4444"}},
            totals={"marker": {"color": "#1e3a8a"}},
        )
    )
    max_y = max(base_total, cur_total, base_total + vol_eff) * 1.22
    fig.update_layout(
        template="plotly_white",
        title={"text": "对称二因子分解瀑布图 (GMV = Orders × AOV)", "font": {"size": 15, "color": "#0f172a"}},
        yaxis={"title": unit, "gridcolor": "#eef2f6", "range": [0, max_y]},
        xaxis={"showgrid": False},
        height=365,
        margin={"l": 45, "r": 20, "t": 55, "b": 30},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        showlegend=False,
    )
    return fig


def plot_dimension_bar(rows: list[dict[str, Any]], dim_title: str, unit: str) -> go.Figure:
    df = pd.DataFrame(rows).sort_values("delta", ascending=True)
    colors = ["#ef4444" if v < 0 else "#2563eb" for v in df["delta"]]
    max_abs = max((abs(v) for v in df["delta"]), default=1.0)
    pad = max_abs * 0.52 if max_abs > 0 else 10.0

    fig = go.Figure(
        go.Bar(
            x=df["delta"],
            y=df["segment"],
            orientation="h",
            marker={"color": colors, "line": {"width": 0}},
            text=[f"  {r['delta']:+,.0f} ({fmt_pct(r['signed_contribution_rate'])})  " for _, r in df.iterrows()],
            textposition="outside",
            cliponaxis=False,
        )
    )
    min_x = min(0.0, float(df["delta"].min())) - pad
    max_x = max(0.0, float(df["delta"].max())) + pad
    fig.update_layout(
        template="plotly_white",
        title={"text": f"{dim_title} — 增量贡献拆解 ({unit})", "font": {"size": 15, "color": "#0f172a"}},
        xaxis={"title": f"较同星期基线增量 Δ ({unit})", "gridcolor": "#eef2f6", "zerolinecolor": "#94a3b8", "range": [min_x, max_x]},
        yaxis={"title": "", "showgrid": False},
        height=max(290, 52 * len(df) + 95),
        margin={"l": 15, "r": 35, "t": 52, "b": 35},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
    )
    return fig


def plot_eval_chart(eval_summary: dict[str, Any]) -> go.Figure:
    cats = list(eval_summary["by_category"].keys())
    short_x = EVAL_SHORT_LABELS[: len(cats)] if len(cats) == len(EVAL_SHORT_LABELS) else cats
    fig = go.Figure(
        data=[
            go.Bar(
                name=f"Global Z-Score ({eval_summary['global_zscore_pass_rate'] * 100:.1f}%)",
                x=short_x,
                y=[eval_summary["by_category"][c]["global_pass"] for c in cats],
                marker_color="#cbd5e1",
                text=[f"{eval_summary['by_category'][c]['global_pass']}/3" for c in cats],
                textposition="outside",
            ),
            go.Bar(
                name=f"Rolling 7-Day ({eval_summary['rolling7_pass_rate'] * 100:.1f}%)",
                x=short_x,
                y=[eval_summary["by_category"][c]["rolling7_pass"] for c in cats],
                marker_color="#f59e0b",
                text=[f"{eval_summary['by_category'][c]['rolling7_pass']}/3" for c in cats],
                textposition="outside",
            ),
            go.Bar(
                name=f"MetricGuard ({eval_summary['metric_guard_pass_rate'] * 100:.1f}%)",
                x=short_x,
                y=[eval_summary["by_category"][c]["guard_pass"] for c in cats],
                marker_color="#2563eb",
                text=[f"{eval_summary['by_category'][c]['guard_pass']}/3" for c in cats],
                textposition="outside",
            ),
        ]
    )
    fig.update_layout(
        template="plotly_white",
        barmode="group",
        title={"text": "11 类统计学边界风险实测通过数对比（每类满分 3 题，共 33 题）", "font": {"size": 15, "color": "#0f172a"}},
        yaxis={"title": "通过用例数", "range": [0, 3.6], "dtick": 1, "gridcolor": "#eef2f6"},
        xaxis={"showgrid": False, "tickangle": -15},
        height=410,
        margin={"l": 35, "r": 20, "t": 68, "b": 60},
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.03, "xanchor": "right", "x": 1},
    )
    return fig


def render_evidence_visuals(evidence: dict[str, Any], key_prefix: str = "day") -> None:
    """Spacious 2-column analytics visual (LMDI-I 3-factor / 2-factor Waterfall + Tabbed 人/货/场 + Period SQL Audit)."""
    sig = evidence["signal"]
    unit = evidence["metric"]["unit"]
    if sig["status"] not in {"candidate", "within_limits"}:
        return

    # 1. Exact SQL Period Audit for non-additive metrics (active_customers / aov)
    p_audit = evidence.get("exact_period_audit")
    if p_audit:
        with st.container(border=True):
            st.markdown("#### 🧮 非加总指标：真期间 SQL 核算 vs 朴素日聚合偏差审计")
            st.caption(
                "仅用日汇总表直接加总活跃人数（重复计数）或平均每日客单价（权重失真）都会严重扭曲业务结论；"
                "下方直接回源执行只读 SQL `COUNT(DISTINCT)` / 加权 `SUM/COUNT` 并量化偏差。"
            )
            rows_pa = []
            for k, lbl in [
                ("last_7_vs_previous_7", "近 7 天 vs 前 7 天"),
                ("last_complete_month_vs_previous", "最近完整月 vs 上一完整月"),
            ]:
                item = p_audit.get(k, {})
                if item.get("status") == "observed":
                    rows_pa.append(
                        {
                            "对比窗口": lbl,
                            "真期间 SQL (当期 / 上期)": f"{fmt_num(item['exact_current'])} / {fmt_num(item['exact_previous'])}",
                            "真实变化率": fmt_pct(item["exact_change_rate"]),
                            "朴素日聚合 (当期 / 上期)": f"{fmt_num(item['naive_current'])} / {fmt_num(item['naive_previous'])}",
                            "朴素高估/偏差率": fmt_pct(item["current_bias_rate"]),
                            "增速扭曲 (百分点)": f"{item['change_rate_distortion'] * 100:+.1f} pp"
                            if item.get("change_rate_distortion") is not None
                            else "N/A",
                        }
                    )
                else:
                    rows_pa.append(
                        {
                            "对比窗口": lbl,
                            "真期间 SQL (当期 / 上期)": f"已拦截 ({item.get('status')})",
                            "真实变化率": "N/A",
                            "朴素日聚合 (当期 / 上期)": f"缺失日: {', '.join(item.get('missing_dates', []))}",
                            "朴素高估/偏差率": "N/A",
                            "增速扭曲 (百分点)": "N/A",
                        }
                    )
            st.dataframe(pd.DataFrame(rows_pa), width="stretch", hide_index=True)

    # 2. Waterfall Decomposition + Tabbed 人/货/场
    lmdi = evidence.get("lmdi_decomposition")
    fdec = evidence.get("factor_decomposition")
    contribs = evidence.get("contributions", {})
    has_decomp = bool((lmdi and lmdi.get("status") == "observed") or (fdec and fdec.get("status") == "observed"))

    if has_decomp:
        col_left, col_right = st.columns([1.05, 1.15], gap="large")
    else:
        col_left = None
        col_right = st.container()

    if col_left is not None:
        with col_left:
            with st.container(border=True):
                if lmdi and lmdi.get("status") == "observed" and fdec and fdec.get("status") == "observed":
                    mode = st.radio(
                        "因素分解模型",
                        options=["LMDI-I 三因子 (人数 × 频次 × 客单价)", "对称二因子 (订单量 × 客单价)"],
                        horizontal=True,
                        key=f"{key_prefix}_decomp_mode",
                    )
                elif lmdi and lmdi.get("status") == "observed":
                    mode = "LMDI-I 三因子 (人数 × 频次 × 客单价)"
                else:
                    mode = "对称二因子 (订单量 × 客单价)"

                if mode.startswith("LMDI-I") and lmdi:
                    st.plotly_chart(plot_lmdi_waterfall(lmdi, unit), width="stretch")
                    fu, ff, fa = lmdi["factors"]["users"], lmdi["factors"]["frequency"], lmdi["factors"]["aov"]
                    st.caption(
                        f"人数 U `{fu['baseline']:.1f}→{fu['current']:.0f}` ({fmt_pct(fu['change_rate'])}) · "
                        f"频次 F `{ff['baseline']:.2f}→{ff['current']:.2f}` ({fmt_pct(ff['change_rate'])}) · "
                        f"客单价 A `{fa['baseline']:.1f}→{fa['current']:.1f}` ({fmt_pct(fa['change_rate'])}) · "
                        f"LMDI 残差 `{lmdi['reconciliation_error']:.2e}`"
                    )
                elif fdec:
                    st.plotly_chart(plot_factor_waterfall(fdec, unit), width="stretch")
                    st.caption(
                        f"订单量 `{fdec['baseline_mean_volume']:.1f}→{fdec['current_volume']:.0f}` · "
                        f"客单价 `{fdec['baseline_weighted_rate']:.2f}→{fdec['current_rate']:.2f}` · "
                        f"对账误差 `{fdec['reconciliation_error']:.2e}`"
                    )

    with col_right:
        with st.container(border=True):
            if contribs.get("status") == "not_additive_requires_source_analysis":
                render_verdict_banner(
                    "warn",
                    "🛡️ 非加总指标统计防线已拦截维度增量拆解",
                    "当前指标属于 ratio 或 distinct_count，禁止套用可加总金额贡献公式；上方已通过只读 SQL 输出真期间核算与偏差审计。",
                )
            elif isinstance(contribs, dict) and contribs:
                avail_dims = [d for d in ("channel", "category", "customer_tier") if d in contribs] or list(contribs.keys())
                sub_tabs = st.tabs([DIM_LABELS.get(d, d) for d in avail_dims])
                for s_tab, dim_key in zip(sub_tabs, avail_dims):
                    with s_tab:
                        detail = contribs[dim_key]
                        if detail.get("status") != "observed":
                            st.info(f"维度 `{dim_key}` 状态：`{detail.get('status')}`")
                            continue
                        st.plotly_chart(
                            plot_dimension_bar(detail["rows"], DIM_LABELS.get(dim_key, dim_key), unit),
                            width="stretch",
                        )
                        tbl = pd.DataFrame(detail["rows"])[
                            ["segment", "current", "baseline_mean", "delta", "signed_contribution_rate"]
                        ].copy()
                        tbl["current"] = tbl["current"].apply(lambda x: fmt_num(x, 2))
                        tbl["baseline_mean"] = tbl["baseline_mean"].apply(lambda x: fmt_num(x, 2))
                        tbl["delta"] = tbl["delta"].apply(lambda x: f"{x:+,.2f}")
                        tbl["signed_contribution_rate"] = tbl["signed_contribution_rate"].apply(fmt_pct)
                        tbl.columns = ["细分项", "当日值", "基线均值", "增量 Δ", "有符号贡献率"]
                        st.dataframe(tbl, width="stretch", hide_index=True)
                        st.caption(f"严格对账误差：`{detail['reconciliation_error']:.2e}`（UNKNOWN 项完整保留）")


def main() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    db_path = ensure_demo_db()
    dataset_info = SQLiteRetailAdapter(db_path).inspect_dataset()
    audit = dataset_info["audit"]

    with st.sidebar:
        st.markdown("### ⚙️ 双轨统计防线参数")
        metric_key = st.selectbox(
            "分析指标",
            options=["gmv", "orders", "active_customers", "aov"],
            format_func=lambda k: f"{RETAIL_METRICS[k]['name']} ({RETAIL_METRICS[k]['kind']})",
        )
        sigma = st.slider("参数法阈值 k (μ ± k·s)", min_value=1.5, max_value=3.5, value=2.0, step=0.1)
        robust_sigma = st.slider("稳健法阈值 k_MAD (Median ± k·σ_MAD)", min_value=2.0, max_value=4.5, value=3.0, step=0.1)
        weeks = st.slider("同星期历史窗口 (周)", min_value=6, max_value=12, value=8, step=1)
        min_obs = st.slider("最少有效样本 (天)", min_value=4, max_value=weeks, value=min(6, weeks), step=1)

        st.divider()
        st.markdown("### 📦 内置基准库审计")
        missing_str = ", ".join(audit["missing_calendar_dates"]) or "无"
        st.markdown(
            f"""
            <div class="mg-side-card">
                <b>订单行数</b>：{audit['total_rows']:,} 行 · 重复 {audit['duplicate_order_id_count']}<br/>
                <b>覆盖区间</b>：{audit['min_date']} ~ {audit['max_date']}<br/>
                <b>缺失日 (不补零)</b>：<span class="mg-badge amber">{html.escape(missing_str)}</span><br/>
                <b>UNKNOWN 占比</b>：<span class="mg-badge blue">{audit['unknown_customer_tier_ratio'] * 100:.1f}%</span><br/>
                <span style="color:#64748b;font-size:0.74rem;">内置合成零售基准库 · 5 个典型场景</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.divider()
        with st.expander("🔑 可选：接入 OpenAI 兼容模型"):
            llm_api_key = st.text_input("OpenAI 兼容 API Key", type="password", placeholder="sk-...")
            llm_base_url = st.text_input("Base URL", value="https://api.deepseek.com/v1")
            llm_model = st.text_input("Model", value="deepseek-chat")

    baseline_cfg = {
        "weeks": weeks,
        "min_observations": min_obs,
        "sigma": sigma,
        "robust_sigma": robust_sigma,
    }
    llm_cfg = {"api_key": llm_api_key, "base_url": llm_base_url, "model": llm_model}

    st.markdown(
        """
        <div class="mg-hero">
            <div class="mg-hero-title">🛡️ MetricGuard — 经营指标统计学防误判与异动归因引擎</div>
            <div class="mg-hero-sub">
                双轨同星期基线（参数 2σ + 稳健 Median/MAD）· LMDI-I 三因子无残差分解（人数×频次×客单价）· 非加总真期间 SQL 去重审计 · 严格人货场对账
            </div>
            <div class="mg-pills">
                <span class="mg-pill">📊 双轨 2σ / MAD</span>
                <span class="mg-pill">⚖️ LMDI-I 三因子</span>
                <span class="mg-pill">🧮 真期间 SQL 审计</span>
                <span class="mg-pill">🧪 33 题 Eval</span>
                <span class="mg-pill">🔌 只读 MCP & Skill</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    scan_res = SQLiteRetailAdapter(db_path).scan(metric=metric_key, baseline=baseline_cfg)

    tab_overview, tab_day, tab_eval, tab_csv, tab_agent = st.tabs(
        [
            "📈 异动监测总览",
            "🔍 单日归因与人工复核",
            "🧪 33 题统计学 Eval",
            "📤 上传自定义 CSV",
            "🔌 MCP 工具链调试",
        ]
    )

    # =====================================================================
    # TAB 1: CONTROL CHART OVERVIEW
    # =====================================================================
    with tab_overview:
        s = scan_res["summary"]
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi_card("可评估天数", f"{s['evaluable_days']} / {s['total_calendar_days']} 天", sub=f"历史不足 {s['insufficient_history_days']} 天已拒答", badge="防冷启动", badge_tone="blue", accent="blue")
        with k2:
            render_kpi_card("参数法 2σ 候选", f"{s['candidate_days']} 天", sub="超同星期 μ ± k·s 界限", badge="待人工复核", badge_tone="red", accent="rose")
        with k3:
            render_kpi_card("稳健 MAD 掩蔽预警", f"{s['masked_by_contamination_days']} 天", sub="历史极端点掩蔽漏报", badge="抗基线污染", badge_tone="purple", accent="purple")
        with k4:
            render_kpi_card("未观测缺失日", f"{s['unobserved_days']} 天", sub="显式标 unobserved", badge="绝不补零", badge_tone="amber", accent="amber")

        st.markdown("<div style='height:0.7rem'></div>", unsafe_allow_html=True)
        with st.container(border=True):
            st.plotly_chart(
                plot_control_chart(scan_res["points"], scan_res["metric"]["name"], scan_res["metric"]["unit"]),
                width="stretch",
            )

        with st.container(border=True):
            st.markdown("#### 📋 双轨统计候选清单（含历史基线污染掩蔽预警，按最大 |z| 降序）")
            if scan_res["candidates"]:
                cand_df = pd.DataFrame(scan_res["candidates"])[
                    ["date", "direction", "value", "mean", "change_rate", "z_score", "robust_z_score", "agreement"]
                ].copy()
                cand_df["direction"] = cand_df["direction"].map({"up": "▲ 偏高", "down": "▼ 偏低", "flat": "—"})
                cand_df["change_rate"] = cand_df["change_rate"].apply(fmt_pct)
                cand_df["z_score"] = cand_df["z_score"].apply(lambda x: fmt_num(x, 2))
                cand_df["robust_z_score"] = cand_df["robust_z_score"].apply(lambda x: fmt_num(x, 2))
                cand_df["agreement"] = cand_df["agreement"].map(
                    {
                        "both_candidate": "双轨共同检出",
                        "masked_by_baseline_outlier": "⚠️ 稳健突破掩蔽",
                        "parametric_only_candidate": "仅参数法检出",
                        "robust_only_candidate": "仅稳健法检出",
                    }
                )
                cand_df.columns = ["日期", "方向", "当日实测", "同星期均值", "偏离幅度", "参数 z", "稳健 z_MAD", "双轨一致性"]
                st.dataframe(cand_df, width="stretch", hide_index=True)
            else:
                st.success("当前阈值设置下无超界统计候选。")

    # =====================================================================
    # TAB 2: SINGLE-DAY ROOT-CAUSE & HITL WORKBENCH
    # =====================================================================
    with tab_day:
        if "selected_date" not in st.session_state:
            st.session_state["selected_date"] = "2026-06-20"

        with st.container(border=True):
            st.markdown("#### 🎯 快速切换 5 个统计分析验证场景")
            b1, b2, b3, b4, b5 = st.columns(5)
            if b1.button("🔥 5/16 闪购量增", width="stretch"):
                st.session_state["selected_date"] = "2026-05-16"
            if b2.button("💎 6/03 客单价暴涨", width="stretch"):
                st.session_state["selected_date"] = "2026-06-03"
            if b3.button("⚠️ 6/11 小程序故障", width="stretch"):
                st.session_state["selected_date"] = "2026-06-11"
            if b4.button("🚫 6/18 缺数未到齐", width="stretch"):
                st.session_state["selected_date"] = "2026-06-18"
            if b5.button("🛡️ 6/20 大促掩蔽跌", width="stretch"):
                st.session_state["selected_date"] = "2026-06-20"

            all_dates = [p["date"] for p in scan_res["points"]]
            default_idx = all_dates.index(st.session_state["selected_date"]) if st.session_state["selected_date"] in all_dates else len(all_dates) - 1
            target_date = st.selectbox("或任意选择业务日期", options=all_dates, index=default_idx)
            st.session_state["selected_date"] = target_date

        evidence = SQLiteRetailAdapter(db_path).analyze(
            target_date=target_date,
            metric=metric_key,
            dimensions=list(RETAIL_DIMENSIONS),
            baseline=baseline_cfg,
        )
        sig = evidence["signal"]
        rob = evidence.get("robust_signal") or {}
        unit = evidence["metric"]["unit"]

        if sig["status"] == "unobserved":
            render_verdict_banner(
                "warn",
                f"🚫 {target_date} 为未观测缺失日（unobserved）",
                "事实表中无该日记录（模拟 T+1 同步延迟）。统计防线严格拒绝自动补零，不触发虚假 -100% 暴跌告警。",
            )
        elif sig["status"] == "insufficient_history":
            render_verdict_banner(
                "warn",
                f"ℹ️ {target_date} 历史同星期样本不足（insufficient_history）",
                f"仅观测到 {sig['available_observations']} 个历史同星期点（规则要求 ≥ {sig['required_observations']}），引擎自动拒答。",
            )
        else:
            contam = rob.get("baseline_contamination") or {}
            if rob.get("agreement") == "masked_by_baseline_outlier":
                render_verdict_banner(
                    "purple",
                    f"🛡️ 稳健防线预警：{target_date} 被历史基线污染掩蔽（参数法 2σ 漏报，稳健 MAD 成功检出！）",
                    f"历史同星期基线中含极端点 {', '.join(contam.get('outlier_dates', []))}，"
                    f"将参数法标准差撑大至稳健 σ_MAD 的 {fmt_num(contam.get('std_inflation_ratio'))} 倍，"
                    f"导致参数法 z = {fmt_num(sig['z_score'])} 未超界；稳健中位数基线 {fmt_num(rob['median'])} {unit} 下当日偏离 {fmt_pct(rob['change_rate'])}（z_MAD = {fmt_num(rob['robust_z_score'])}）。",
                )
            else:
                is_cand = bool(sig["is_anomaly"])
                tone = "danger" if is_cand else "success"
                title = (
                    f"🚨 触发统计异动候选 — {evidence['metric']['name']} ({target_date})"
                    if is_cand
                    else f"✅ 处于正常波动区间 — {evidence['metric']['name']} ({target_date})"
                )
                desc = (
                    f"参数法：当日 {fmt_num(sig['current'])} {unit} vs 均值 {fmt_num(sig['mean'])}（{fmt_pct(sig['change_rate'])}，z={fmt_num(sig['z_score'])}）；"
                    f"稳健法：中位数 {fmt_num(rob.get('median'))}（z_MAD={fmt_num(rob.get('robust_z_score'))}，双轨结论：{rob.get('agreement')}）。"
                )
                render_verdict_banner(tone, title, desc)

            c1, c2, c3, c4 = st.columns(4)
            with c1:
                render_kpi_card(
                    "当日实测值",
                    f"{fmt_num(sig['current'])} {unit}",
                    sub=f"较均值 {fmt_num(sig['delta'])}",
                    badge=fmt_pct(sig["change_rate"]),
                    badge_tone="red" if sig["delta"] < 0 else "green",
                    accent="rose" if sig["is_anomaly"] else "blue",
                )
            with c2:
                render_kpi_card(
                    "参数法基线 (Mean ± k·s)",
                    f"{fmt_num(sig['mean'])} {unit}",
                    sub=f"s = {fmt_num(sig['sample_std'])} | z = {fmt_num(sig['z_score'])}",
                    badge=sig["status"],
                    badge_tone="red" if sig["is_anomaly"] else "slate",
                    accent="blue",
                )
            with c3:
                render_kpi_card(
                    "稳健法基线 (Median + MAD)",
                    f"{fmt_num(rob.get('median'))} {unit}",
                    sub=f"σ_MAD = {fmt_num(rob.get('sigma_mad'))} | z_MAD = {fmt_num(rob.get('robust_z_score'))}",
                    badge=rob.get("status", "N/A"),
                    badge_tone="purple" if rob.get("is_anomaly") else "green",
                    accent="purple",
                )
            with c4:
                ratio_val = contam.get("std_inflation_ratio")
                render_kpi_card(
                    "基线污染诊断 (s / σ_MAD)",
                    f"{fmt_num(ratio_val)}x" if ratio_val is not None else "N/A",
                    sub=f"污染日: {', '.join(contam.get('outlier_dates', [])) or '无'}",
                    badge="已检出污染" if contam.get("detected") else "基线干净",
                    badge_tone="amber" if contam.get("detected") else "green",
                    accent="amber" if contam.get("detected") else "emerald",
                )

            st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)
            render_evidence_visuals(evidence, key_prefix="day")

        with st.container(border=True):
            st.markdown("#### 📌 同期运营活动与变更记录")
            events = (evidence.get("operational_clues") or {}).get("active_events") or []
            if events:
                st.dataframe(pd.DataFrame(events), width="stretch", hide_index=True)
            else:
                st.info("同期无已登记内部促销/变更/故障事件，建议人工排查外部因素或上游链路。")

            with st.expander("🔎 审计参数化只读 SQL 执行记录与结果 SHA-256"):
                st.json(evidence.get("query_trace", []))

        with st.container(border=True):
            st.markdown("#### ✍️ Human-in-the-Loop 人工复核签收")
            r_left, r_right = st.columns([1.2, 1.0], gap="large")
            with r_left:
                reviewer = st.text_input("复核人", placeholder="例如：Data Analyst")
                fp_choice = st.radio(
                    "人工核验判定",
                    options=["待核查 (pending)", "确认真实业务异动", "判定为统计误报 (False Positive)"],
                    horizontal=True,
                )
                notes = st.text_area("业务证据与复核备注", placeholder="记录已核对的日志、营销活动或链路确认结果...")
                review_obj = build_human_review_stub(evidence)
                if reviewer.strip() and fp_choice != "待核查 (pending)":
                    review_obj["status"] = "reviewed"
                    review_obj["reviewer"] = reviewer.strip()
                    review_obj["reviewed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    review_obj["is_false_positive"] = fp_choice.startswith("判定为统计误报")
                    review_obj["notes"] = notes.strip()
            with r_right:
                md_report = render_markdown_report(evidence)
                st.caption(f"证据 SHA-256 摘要：`{evidence.get('evidence_sha256', '')[:24]}...`")
                st.download_button(
                    "📄 下载 Markdown 诊断证据报告",
                    data=md_report,
                    file_name=f"metric_guard_report_{metric_key}_{target_date}.md",
                    mime="text/markdown",
                    width="stretch",
                )
                st.download_button(
                    "🔐 下载人工复核 JSON 凭证",
                    data=json.dumps(review_obj, ensure_ascii=False, indent=2),
                    file_name=f"human_review_{metric_key}_{target_date}.json",
                    mime="application/json",
                    width="stretch",
                )
                with st.expander("预览 Markdown 完整报告"):
                    st.markdown(md_report)

    # =====================================================================
    # TAB 3: 33-CASE STATISTICAL GUARDRAIL EVAL BENCHMARK
    # =====================================================================
    with tab_eval:
        eval_summary = run_benchmark(write_outputs=False)
        render_verdict_banner(
            "success",
            "🧪 统计学边界基准评测（11 类 33 题）",
            "在同一批 33 个确定性统计边界与口径用例上，横向对比 Global Z-Score、Rolling 7-Day 与 MetricGuard 引擎的表现。",
        )
        e1, e2, e3 = st.columns(3)
        with e1:
            render_kpi_card(
                "Global Z-Score 基线",
                f"{eval_summary['global_zscore_pass_rate'] * 100:.1f}%",
                sub="全表均值±2σ + 一阶近似 + 朴素日聚合",
                badge=f"{eval_summary['global_zscore_passed']} / {eval_summary['total_cases']} 通过",
                badge_tone="slate",
                accent="slate",
            )
        with e2:
            render_kpi_card(
                "Rolling 7-Day + Zero-Fill",
                f"{eval_summary['rolling7_pass_rate'] * 100:.1f}%",
                sub="近 7 日滚动监控 + 朴素分解/聚合",
                badge=f"{eval_summary['rolling7_passed']} / {eval_summary['total_cases']} 通过",
                badge_tone="amber",
                accent="amber",
            )
        with e3:
            render_kpi_card(
                "MetricGuard 统计防线",
                f"{eval_summary['metric_guard_pass_rate'] * 100:.1f}%",
                sub="双轨 2σ/MAD + LMDI-I + 真期间核算",
                badge=f"{eval_summary['metric_guard_passed']} / {eval_summary['total_cases']} 通过",
                badge_tone="green",
                accent="emerald",
            )

        st.markdown("<div style='height:0.7rem'></div>", unsafe_allow_html=True)
        with st.container(border=True):
            st.plotly_chart(plot_eval_chart(eval_summary), width="stretch")

        with st.container(border=True):
            st.markdown("#### 🔍 33 题逐用例实测明细（11 类统计学风险）")
            cat_filter = st.selectbox(
                "按风险类别筛选",
                options=["全部 11 类 (33 题)"] + list(eval_summary["by_category"].keys()),
            )
            rows_eval = eval_summary["cases"]
            if cat_filter != "全部 11 类 (33 题)":
                rows_eval = [r for r in rows_eval if r["category"] == cat_filter]

            eval_df = pd.DataFrame(rows_eval)[
                ["id", "category", "description", "global_pass", "rolling7_pass", "metric_guard_pass", "metric_guard_note"]
            ].copy()
            eval_df["global_pass"] = eval_df["global_pass"].map({True: "✅ PASS", False: "❌ FAIL"})
            eval_df["rolling7_pass"] = eval_df["rolling7_pass"].map({True: "✅ PASS", False: "❌ FAIL"})
            eval_df["metric_guard_pass"] = eval_df["metric_guard_pass"].map({True: "✅ PASS", False: "❌ FAIL"})
            eval_df.columns = ["用例ID", "风险类别", "测试场景", "Global Z-Score", "Rolling 7-Day", "MetricGuard", "防线判定证据"]
            st.dataframe(eval_df, width="stretch", hide_index=True)

    # =====================================================================
    # TAB 4: BRING YOUR OWN CSV
    # =====================================================================
    with tab_csv:
        with st.container(border=True):
            st.markdown("#### 📤 上传任意业务 CSV，一键套用双轨统计防线与 LMDI 分解")
            st.caption("支持日汇总表或明细表；空白维度自动补标 `UNKNOWN`，缺失日绝不补零，填好订单量与人数列后自动解锁 LMDI-I 三因子分解。")

            sample_csv_path = REPO_ROOT / "data" / "demo_retail_daily.csv"
            if sample_csv_path.exists():
                st.download_button(
                    "⬇️ 下载示范 CSV 模板 (demo_retail_daily.csv)",
                    data=sample_csv_path.read_text(encoding="utf-8"),
                    file_name="demo_retail_daily.csv",
                    mime="text/csv",
                )

            uploaded = st.file_uploader("拖拽或选择 CSV 文件（UTF-8）", type=["csv"])
            if uploaded is not None:
                with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
                    tmp.write(uploaded.getvalue())
                    tmp_path = Path(tmp.name)
                try:
                    preview_df = pd.read_csv(tmp_path)
                    st.dataframe(preview_df.head(5), width="stretch", hide_index=True)
                    cols = list(preview_df.columns)
                    u1, u2, u3 = st.columns(3)
                    date_col = u1.selectbox("日期列 (YYYY-MM-DD)", options=cols)
                    metric_col = u2.selectbox("核心指标列", options=cols, index=min(1, len(cols) - 1))
                    kind = u3.selectbox("指标口径类型", options=["additive", "ratio", "distinct_count"])
                    u4, u5, u6 = st.columns(3)
                    dim_cols = u4.multiselect(
                        "维度列（仅 additive 支持拆解）",
                        options=[c for c in cols if c not in {date_col, metric_col}],
                    )
                    opt_cols = ["(不使用)"] + [c for c in cols if c not in {date_col, metric_col}]
                    vol_pick = u5.selectbox("可选：订单量列 (N)", options=opt_cols)
                    usr_pick = u6.selectbox("可选：购买人数列 (U，解锁 LMDI)", options=opt_cols)
                    vol_col = None if vol_pick == "(不使用)" else vol_pick
                    usr_col = None if usr_pick == "(不使用)" else usr_pick

                    csv_adapter = CSVDataAdapter(
                        csv_path=tmp_path,
                        date_col=date_col,
                        metric_col=metric_col,
                        metric_kind=kind,
                        dimension_cols=dim_cols,
                        volume_col=vol_col,
                        users_col=usr_col,
                    )
                    csv_scan = csv_adapter.scan(baseline=baseline_cfg)
                    st.plotly_chart(plot_control_chart(csv_scan["points"], metric_col, "unit"), width="stretch")
                    csv_dates = [p["date"] for p in csv_scan["points"]]
                    pick_day = st.selectbox("选择单日查看详细诊断", options=csv_dates, index=len(csv_dates) - 1)
                    csv_ev = csv_adapter.analyze(target_date=pick_day, baseline=baseline_cfg)
                    st.markdown(render_markdown_report(csv_ev))
                except Exception as exc:
                    st.error(f"统计防线拦截或格式错误：{exc}")
                finally:
                    tmp_path.unlink(missing_ok=True)

    # =====================================================================
    # TAB 5: LIGHTWEIGHT MCP PROTOCOL DEMO
    # =====================================================================
    with tab_agent:
        if "agent_query" not in st.session_state:
            st.session_state["agent_query"] = PRESET_PROMPTS[0]["prompt"]

        with st.container(border=True):
            st.markdown("#### 🔌 MCP 只读工具链调试（JSON-RPC 2.0）")
            st.caption("在线调用只读 MCP 工具并查看完整 JSON-RPC 2.0 请求与响应；生产环境可直接挂载至 Claude Desktop、Cursor 等原生 MCP 客户端。")

            p_cols = st.columns(len(PRESET_PROMPTS))
            for col, item in zip(p_cols, PRESET_PROMPTS):
                if col.button(item["label"], width="stretch"):
                    st.session_state["agent_query"] = item["prompt"]

            q_col, btn_col = st.columns([5, 1])
            user_q = q_col.text_input(
                "输入测试问题",
                value=st.session_state["agent_query"],
                label_visibility="collapsed",
            )
            if btn_col.button("▶ 调用 MCP 工具链", type="primary", width="stretch") and user_q.strip():
                st.session_state["agent_query"] = user_q.strip()

        session = run_agent_session(
            question=st.session_state["agent_query"],
            db_path=db_path,
            baseline=baseline_cfg,
            llm_config=llm_cfg,
        )

        step_pills = "".join(
            f'<span class="mg-step-pill"><span class="mg-dot"></span>'
            f'<b>Step {s["step"]}</b> · <code>{html.escape(s["tool"])}</code> '
            f'<span style="color:#64748b;">({s["elapsed_ms"]} ms)</span></span>'
            for s in session["steps"]
        )
        st.markdown(
            f'<div style="display:flex;flex-wrap:wrap;gap:0.55rem;margin:0.3rem 0 0.9rem 0;">{step_pills}</div>',
            unsafe_allow_html=True,
        )

        ans_col, trace_col = st.columns([1.25, 1.0], gap="large")
        with ans_col:
            with st.container(border=True):
                st.markdown(session["summary_markdown"])
        with trace_col:
            with st.container(border=True):
                st.markdown("#### 🔌 MCP JSON-RPC 2.0 请求与只读响应")
                for s in session["steps"]:
                    with st.expander(f"✅ {s['title']}  (`{s['tool']}` · {s['elapsed_ms']} ms)"):
                        st.json(s["request"])
                        resp_preview = s["response_summary"]
                        if s["tool"] == "render_review_report" and isinstance(resp_preview, dict):
                            st.json({"evidence_sha256": resp_preview.get("evidence_sha256"), "human_review_stub": resp_preview.get("human_review_stub")})
                        else:
                            st.json(resp_preview)


if __name__ == "__main__":
    main()
