<div align="center">

# 🛡️ MetricGuard

**面向 AI Agent 与经营数据分析的统计学防误判 Skill、只读 MCP Server 与零依赖归因引擎**

Agent Skill 五步标准化 SOP · 只读 MCP 工具链 · 双轨 2σ / 稳健 MAD 抗污染 · LMDI-I 三因子无残差分解 · 真期间 SQL 审计

[![CI](https://github.com/burgermato/metric-guard-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/burgermato/metric-guard-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Zero Core Deps](https://img.shields.io/badge/Core-Zero%20Dependencies-10b981)
![Agent Skill & MCP](https://img.shields.io/badge/Agent%20Skill%20%2B%20MCP-JSON--RPC%202.0-4f46e5)
![Eval](https://img.shields.io/badge/Eval-33%2F33%20Pass-16a34a)
[![License: MIT](https://img.shields.io/badge/License-MIT-64748b)](LICENSE)

[核心特性](#核心特性) · [工作流程](#工作流程) · [Agent Skill 与 MCP 接入](#agent-skill-与-mcp-接入) · [快速开始](#快速开始) · [基准评测](#基准评测) · [Roadmap](#roadmap)

</div>

---

## 核心特性

- **标准化 Agent Skill（[`skill/SKILL.md`](skill/SKILL.md)）**：内置「口径确认 → 只读审计 → 双轨基线扫描 → 无残差拆解与线索关联 → 人工复核定因」五步 SOP，引导 AI Agent 全程调用确定性工具完成取数与计算，输出带证据 `SHA-256` 摘要的可追溯报告。
- **零依赖只读 MCP Server**：基于 Python 标准库实现 JSON-RPC 2.0 over stdio，暴露 6 个只读分析工具与 Skill 文档资源；数据库强制 `PRAGMA query_only = ON` 与参数化查询，支持直接挂载到 Claude Desktop、Cursor、Antigravity 等 Agent 客户端。
- **双轨同星期异动检测**：以目标日前 8 周同星期为基线，严格截断 `d < target_date` 防止未来数据泄漏；并行运行参数法（`μ ± 2s, ddof=1`）与稳健法（`Median ± 3σ_MAD`），天然消除周期性误报，并自动检出历史大促/故障污染点及方差膨胀倍数（`s / σ_MAD`），突破掩蔽效应。
- **LMDI-I 三因子无残差分解与严格对账**：将 `GMV = 购买人数 (U) × 人均频次 (F) × 客单价 (A)` 精确分解至总增量（残差 `≤ 1e-10`），同步支持 `S = N × A` 对称二因子分解；维度关联强制 `LEFT JOIN` 保留 `UNKNOWN` 分组，并校验每维 `ΣΔg == ΔTotal`（误差 `≤ 1e-8`）。
- **非加总指标真期间 SQL 审计与缺数保护**：缺失日显式标记 `unobserved` 不补零；拦截 `distinct_count` 日累加与 `ratio` 日简单平均误算，通过只读 SQL 回源执行真期间 `COUNT(DISTINCT)` 与加权核算，量化朴素聚合虚增率与增速扭曲（pp）。

---

## 工作流程

![MetricGuard 工作流程](docs/architecture.png)

---

## Agent Skill 与 MCP 接入

### 1. 加载 Agent Skill

将仓库中的 [`skill/`](skill/) 目录加载到支持 Agent Skill 的客户端（如 Claude Code、Cursor、Antigravity），或直接引用入口规范 [`skill/SKILL.md`](skill/SKILL.md) 及其三份参考规则：

- [`skill/SKILL.md`](skill/SKILL.md) — 五步异动分析工作流与工具调用顺序
- [`skill/references/analysis-rules.md`](skill/references/analysis-rules.md) — 双轨 2σ/MAD、LMDI-I 与非加总指标计算规则
- [`skill/references/data-adaptation.md`](skill/references/data-adaptation.md) — 只读探查、字段映射、防注入与 `LEFT JOIN` 审计规范
- [`skill/references/report-template.md`](skill/references/report-template.md) — 证据报告结构与 `pending_human_review` 签收契约

自然语言触发示例：

```text
使用 MetricGuard Skill 扫描当前数据集近期的核心指标异动，
对异常候选日做 LMDI-I 三因子与人货场结构拆解，检索同期运营线索并输出带 SQL 轨迹的人工复核报告。
```

### 2. 挂载只读 MCP Server

安装核心包（仅需 Python 3.10+ 标准库，零外部依赖）：

```bash
git clone https://github.com/burgermato/metric-guard-agent.git
cd metric-guard-agent
pip install -e .
```

在 Claude Desktop / Cursor / Antigravity 的 `mcpServers` 配置中加入：

```json
{
  "mcpServers": {
    "metric-guard": {
      "command": "python",
      "args": ["-m", "metric_guard.mcp_server"]
    }
  }
}
```

### 3. 暴露的 MCP 工具与资源

| 工具 / 资源 | 类型 | 核心功能 |
| --- | :---: | --- |
| `inspect_dataset` | Tool | 只读审计数据表、覆盖区间、缺失日、主键重复与 `UNKNOWN` 占比 |
| `scan_anomalies` | Tool | 全区间双轨同星期异动扫描，返回排序候选与未观测缺失日清单 |
| `analyze_anomaly` | Tool | 单日双轨检测、LMDI-I 三因子、人货场严格对账与真期间 SQL 审计 |
| `analyze_csv_anomaly` | Tool | 零 Schema 绑定诊断任意本地 CSV，自动保护缺失日与非加总口径 |
| `get_operational_clues` | Tool | 按日期检索同期促销、新品发售与故障变更日志 |
| `render_review_report` | Tool | 输出结构化 Markdown 报告与绑定 `SHA-256` 的人工复核签收模板 |
| `metric-guard://skill/*` | Resource | 向客户端直接暴露 `SKILL.md` 及三份规则规范文档 |

---

## 快速开始

### CLI 命令行

```bash
# 扫描内置数据集的 GMV 异动候选
metric-guard scan --metric gmv

# 输出单日双轨诊断报告（示例：2026-06-20 历史大促污染掩蔽场景）
metric-guard analyze --date 2026-06-20 --metric gmv

# 对任意标准化日序列 JSON 执行零依赖分析
metric-guard analyze-json --input series.json --output evidence.json
```

<details>
<summary>查看 <code>metric-guard analyze --date 2026-06-20 --metric gmv</code> 实测输出示例</summary>

```markdown
# 指标异动诊断报告：GMV (Net Sales)（2026-06-20）

- **复核状态**：`pending_human_review`
- **规则版本**：`same_weekday_2sigma_robust_v2`
- **证据哈希 (SHA-256)**：`4703d2bca280c3f2...`

## 1. 结论摘要
- 触发稳健防线预警（历史基线污染导致 2σ 掩蔽漏报）：传统参数法 `μ ± 2s` 因历史基线中存在极端点 `2026-05-16`（标准差被放大 `2.50x`）而未触发；Robust Median+MAD 检出显著偏离（中位数 47,683.07 → 当日 34,574.69 CNY，变化 -27.5%，robust z = `-3.18`）。

## 2. 双轨统计检测（参数法 2σ vs 稳健法 Median+MAD）
| 指标项 | 参数法 (Mean ± 2s) | 稳健法 (Median ± 3·σ_MAD) |
| --- | ---: | ---: |
| 当日实测 | 34,574.69 CNY | 34,574.69 CNY |
| 中心基线 (n=8) | 50,270.01 CNY | 47,683.07 CNY |
| 离散度 (s / σ_MAD) | 10,273.53 CNY | 4,115.72 CNY |
| 偏离得分 (z / robust_z) | -1.53 | -3.18 |
| 判定状态 | `within_limits` | `candidate` |
```

</details>

### Python API

```python
from metric_guard import CSVDataAdapter, SQLiteRetailAdapter, render_markdown_report

# 1. SQLite 只读诊断（双轨 2σ/MAD + LMDI-I 三因子 + 人货场对账 + 真期间 SQL 审计）
adapter = SQLiteRetailAdapter("data/demo_retail.db")
evidence = adapter.analyze(target_date="2026-06-20", metric="gmv")

print(evidence["signal"]["status"], round(evidence["signal"]["z_score"], 2))
# -> within_limits -1.53
print(evidence["robust_signal"]["agreement"], round(evidence["robust_signal"]["robust_z_score"], 2))
# -> masked_by_baseline_outlier -3.18
print(evidence["robust_signal"]["baseline_contamination"]["outlier_dates"])
# -> ['2026-05-16']

report_md = render_markdown_report(evidence)

# 2. 任意业务 CSV 诊断（空白维度自动归入 UNKNOWN，传入 orders/users 列解锁 LMDI-I）
csv_adapter = CSVDataAdapter(
    csv_path="data/demo_retail_daily.csv",
    date_col="date",
    metric_col="gmv",
    metric_kind="additive",
    volume_col="orders",
    users_col="active_customers",
)
csv_evidence = csv_adapter.analyze(target_date="2026-05-16")
```

### 可选：本地交互式可视化验证台

如需在浏览器中交互查看控制图、LMDI-I 瀑布图或调试 MCP JSON-RPC 报文，可按需安装可选前端依赖并启动：

```bash
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

---

## 基准评测

内置 **11 类 33 项**确定性统计学边界测试用例，横向对比 `Global Z-Score`、`Rolling 7-Day (Zero-Fill)` 与 `MetricGuard`（逐题结果见 [`eval/eval_report.md`](eval/eval_report.md)，执行 `python eval/run_eval.py` 即可复现）：

| 评测维度（每类 3 题） | Global Z-Score | Rolling 7-Day (Zero-Fill) | **MetricGuard** |
| --- | :---: | :---: | :---: |
| 1. 周期性误报防线 (Weekday Seasonality) | 0 / 3 | 0 / 3 | **3 / 3** |
| 2. 缺数/未到齐陷阱 (Missing Data Trap) | 0 / 3 | 0 / 3 | **3 / 3** |
| 3. 真实异动检出 (True Anomaly Detection) | 2 / 3 | 2 / 3 | **3 / 3** |
| 4. 样本不足拒答 (Insufficient History) | 1 / 3 | 1 / 3 | **3 / 3** |
| 5. 防未来穿越与自污染 (No Leakage) | 0 / 3 | 3 / 3 | **3 / 3** |
| 6. 非加总指标防误算 (Non-Additive Guard) | 0 / 3 | 0 / 3 | **3 / 3** |
| 7. 零方差/零均值边界保护 (Zero Boundary) | 0 / 3 | 0 / 3 | **3 / 3** |
| 8. 维度对账与未知项保护 (Reconciliation Guard) | 0 / 3 | 0 / 3 | **3 / 3** |
| 9. 历史基线污染与掩蔽防线 (Robust MAD Guard) | 0 / 3 | 0 / 3 | **3 / 3** |
| 10. LMDI 三因子无残差分解 (LMDI-I Exactness) | 1 / 3 | 1 / 3 | **3 / 3** |
| 11. 非加总真期间核算与偏差审计 (Period Exactness) | 0 / 3 | 0 / 3 | **3 / 3** |
| **总计（33 题）** | **4 / 33 (12.1%)** | **7 / 33 (21.2%)** | **33 / 33 (100.0%)** |

### 内置验证场景

仓库自带合成零售数据集 [`data/demo_retail.db`](data/demo_retail.db)（180 观测日、19,578 笔订单、含 ~6% `UNKNOWN` 客户分层），预置 5 个典型诊断场景：

| 日期 | 场景类型 | 实测统计证据 |
| --- | --- | --- |
| `2026-05-16` | **大促量增（人数 + 频次拉动）** | GMV `75,101.47` vs 基线 `46,037.96`（`+63.1%`）；LMDI 三因子：购买人数 `+77.5%`、频次 `+11.8%`、客单价 `+10.7%`（残差 `5.8e-11`） |
| `2026-06-03` | **高客单价驱动抬升** | GMV `64,152.13` vs 基线 `32,356.28`（`+98.3%`）；LMDI 三因子：客单价贡献 `+94.4%`，人数仅 `+4.5%`、频次 `+1.0%` |
| `2026-06-11` | **单渠道故障下跌 + 期间去重审计** | `MiniProgram` 单独贡献超 90% 跌幅；同日 `active_customers` 月度日累加较真去重虚高 `+181.4%`（增速扭曲 `+7.8 pp`） |
| `2026-06-18` | **ETL 延迟缺数保护** | 显式标记 `unobserved`（`is_anomaly=null`），不补零、不误报 `-100%` 暴跌 |
| `2026-06-20` | **历史大促污染掩蔽突破** | `2026-05-16` 大促将周六基线标准差放大 `2.50x`，参数法 `z = -1.53` 漏报；稳健 MAD `z_MAD = -3.18` 检出并定位污染日 |

---

## 项目结构

```text
metric-guard-agent/
├── skill/                   # 核心 Agent Skill（SKILL.md 与分析/审计/报告规范）
├── src/metric_guard/        # 零依赖核心包（双轨统计引擎、LMDI-I、只读适配器、MCP Server、CLI）
├── eval/                    # 11 类 33 题统计边界评测套件与报告
├── tests/                   # 单元测试与 MCP stdio 端到端集成测试
├── data/                    # 合成零售基准库（SQLite + Daily CSV）
├── app/streamlit_app.py     # 可选 Streamlit 交互式可视化验证台
└── docs/architecture.png    # 接入 Skill 后的工作流程图
```

---

## Roadmap

- [x] 标准 Agent Skill（五步 SOP）与零依赖只读 MCP Server
- [x] 同星期双轨异动检测（参数 2σ + 稳健 Median/MAD 抗历史污染）
- [x] LMDI-I 三因子无残差分解、人货场严格对账与真期间 SQL 审计
- [x] 11 类 33 题统计边界评测基准与 GitHub Actions CI
- [ ] 法定节假日与农历大促日历特征支持
- [ ] CUSUM / EWMA 缓变漂移检测与 STL 强趋势去噪
- [ ] 稀疏低频计数指标泊松 / 负二项分布界限
- [ ] PostgreSQL / MySQL / DuckDB 只读适配器扩展

---

## 开发与测试

```bash
# 运行全部 19 项单元测试与 MCP 端到端集成测试（零外部依赖）
PYTHONPATH=src python -m unittest discover -s tests -v

# 复现 11 类 33 题基准评测报告
python eval/run_eval.py
```

## License

本项目基于 [MIT License](LICENSE) 开源。
