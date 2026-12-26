# 异动诊断证据报告模板

## 1. 结论摘要
- 明确说明目标日期、关注指标、是否触发统计候选、偏离幅度及当前复核状态（默认 `pending_human_review`）。

## 2. 数据口径与质量审计
- 列出数据源、时间区间、指标类型、过滤口径、未知项占比与缺失日清单。

## 3. 统计检测与长期趋势背景
- 展示当前值、同星期基线日期、参数法（`μ ± 2s, ddof=1`）与稳健法（`Median ± 3·σ_MAD`）上下界、偏离得分及历史污染诊断。
- 展示近 7 天 vs 前 7 天、最近两个完整月对比；非加总指标同步展示真期间 SQL 核算与朴素聚合偏差审计。

## 4. 人货场维度拆解与无残差因素分解
- 按实际支持的维度展示 Top 贡献项与其余合计，并附每维对账误差（`≤ 1e-8`）。
- 展示 LMDI-I 三因子（`GMV = U × F × A`）或对称二因子（`GMV = N × A`）无残差分解结果。

## 5. 同期运营线索与待验证假设
- 以“线索/假设 | 客观数据依据 | 需人工验证事项”表格列出，区分客观证据与待验证假设。

## 6. 人工复核签收区（Human-in-the-Loop）

```json
{
  "status": "pending_human_review",
  "reviewer": null,
  "reviewed_at": null,
  "evidence_sha256": "<本次证据摘要哈希>",
  "rule_version": "same_weekday_2sigma_robust_v2",
  "is_false_positive": null,
  "confirmed_root_causes": [],
  "notes": ""
}
```
