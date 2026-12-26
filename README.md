<div align="center">

# 🛡️ MetricGuard

**面向经营数据分析的确定性统计学异动检测与归因引擎**

零核心依赖 · 双轨 2σ / 稳健 MAD 抗基线污染 · LMDI-I 三因子无残差分解 · 真期间 SQL 审计 · 原生 MCP & Agent Skill

[![CI](https://github.com/burgermato/metric-guard-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/burgermato/metric-guard-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Zero Core Deps](https://img.shields.io/badge/Core-Zero%20Dependencies-10b981)
![Eval](https://img.shields.io/badge/Eval-33%2F33%20Pass-16a34a)
[![License: MIT](https://img.shields.io/badge/License-MIT-64748b)](LICENSE)

[核心特性](#核心特性) · [系统架构](#系统架构) · [界面预览](#界面预览) · [快速开始](#快速开始) · [Python API](#python-api) · [MCP 工具](#mcp-server-与-agent-skill) · [基准评测](#基准评测) · [Roadmap](#roadmap)

</div>

---

## 核心特性

- **双轨同星期异动检测**：以目标日前 8 周同星期为基线，严格截断 `d < target_date` 防止未来数据泄漏；并行计算参数法（`μ ± 2s, ddof=1`）与稳健法（`Median ± 3σ_MAD`），天然消除周期性误报，并自动检出历史大促/故障污染点及方差膨胀倍数（`s / σ_MAD`），突破掩蔽效应。
- **LMDI-I 三因子无残差分解**：将乘积指标 `GMV = 购买人数 (U) × 人均频次 (F) × 客单价 (A)` 精确分解至总增量（对账误差 `≤ 1e-10`），同步支持 `S = N × A` 对称二因子分解与正定义域保护。
- **非加总指标真期间 SQL 审计**：拦截 `distinct_count`（如活跃用户数）日累加与 `ratio`（如客单价）日简单平均误算；通过只读 SQL 回源执行真期间 `COUNT(DISTINCT)` 与加权比值核算，量化朴素聚合虚增率与增速扭曲（pp）。
- **严格人货场对账与缺数保护**：缺失日显式标记 `unobserved` 绝不补零；维度关联强制 `LEFT JOIN` 完整保留 `UNKNOWN` 分组，校验每维分项增量和与总增量一致（误差 `≤ 1e-8`）。
- **只读可追溯交付与 Agent 生态**：数据库连接强制 `PRAGMA query_only = ON` 与参数化绑定，输出完整 SQL 轨迹、证据 `SHA-256` 摘要及 `pending_human_review` 复核凭证；内置 CLI、Python 库、Streamlit 分析台、标准 JSON-RPC 2.0 MCP Server 与 Agent Skill。

---

## 系统架构

![MetricGuard 系统架构](docs/architecture.png)

---

## 界面预览

**双轨统计控制图（支持历史污染掩蔽星标与缺失日断档标注）**

![异动监测总览](docs/demo_overview.png)

**单日根因诊断（LMDI-I 三因子瀑布图 + 人/货/场严格对账贡献拆解）**

![单日归因与人工复核](docs/demo_attribution.png)

---

## 快速开始

### 1. 安装

核心统计引擎、CLI 与 MCP Server 仅依赖 Python 3.10+ 标准库：

```bash
git clone https://github.com/burgermato/metric-guard-agent.git
cd metric-guard-agent
pip install -e .
```

### 2. CLI 诊断

```bash
# 扫描内置数据集的 GMV 异动候选
metric-guard scan --metric gmv

# 输出单日双轨诊断报告（示例：2026-06-20 历史大促污染掩蔽场景）
metric-guard analyze --date 2026-06-20 --metric gmv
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

### 3. 启动交互式分析台

```bash
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

---

## Python API

支持直接接入 SQLite 数据库、自定义业务 CSV 或任意日序列 JSON：

```python
from metric_guard import CSVDataAdapter, SQLiteRetailAdapter, render_markdown_report

# 1. SQLite 只读诊断（含双轨 2σ/MAD、LMDI-I 三因子、人货场对账与真期间 SQL 审计）
adapter = SQLiteRetailAdapter("data/demo_retail.db")
evidence = adapter.analyze(target_date="2026-06-20", metric="gmv")

print(evidence["signal"]["status"], round(evidence["signal"]["z_score"], 2))
# -> within_limits -1.53
print(evidence["robust_signal"]["agreement"], round(evidence["robust_signal"]["robust_z_score"], 2))
# -> masked_by_baseline_outlier -3.18
print(evidence["robust_signal"]["baseline_contamination"]["outlier_dates"])
# -> ['2026-05-16']

# 导出带 SHA-256 证据摘要与复核模板的 Markdown 报告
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

---

## MCP Server 与 Agent Skill

在 Claude Desktop、Cursor 或其他支持 MCP 的客户端配置中加入：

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

### 暴露的只读 MCP 工具与资源

| 工具 / 资源 | 类型 | 核心功能 |
| --- | :---: | --- |
| `inspect_dataset` | Tool | 只读审计数据表、覆盖日期、缺失日、主键重复与 `UNKNOWN` 占比 |
| `scan_anomalies` | Tool | 全区间双轨同星期异动扫描，返回排序候选与未观测缺失日清单 |
| `analyze_anomaly` | Tool | 单日双轨检测、LMDI-I 三因子、人货场严格对账与真期间 SQL 审计 |
| `analyze_csv_anomaly` | Tool | 零 Schema 绑定诊断任意本地 CSV，自动保护缺失日与非加总口径 |
| `get_operational_clues` | Tool | 按日期检索同期促销、新品发售与故障变更日志 |
| `render_review_report` | Tool | 输出结构化 Markdown 报告与绑定 `SHA-256` 的人工复核签收模板 |
| `metric-guard://skill/*` | Resource | 暴露 [`skill/SKILL.md`](skill/SKILL.md) 五步标准化分析 SOP 与规则参考文档 |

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

### 内置演示场景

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
├── src/metric_guard/        # 零依赖核心包（双轨统计引擎、LMDI-I、只读适配器、CLI、MCP Server）
├── app/streamlit_app.py     # Streamlit 交互式数据分析台
├── eval/                    # 11 类 33 题统计边界评测套件与报告
├── skill/                   # 标准 Agent Skill（SKILL.md 与分析/审计/报告规范）
├── data/                    # 合成零售基准库（SQLite + Daily CSV）
├── tests/                   # 单元测试与 MCP stdio 端到端集成测试
└── docs/                    # 系统架构图与界面预览图
```

---

## Roadmap

- [x] 同星期双轨异动检测（参数 2σ + 稳健 Median/MAD 抗历史污染）
- [x] LMDI-I 三因子无残差分解与人货场严格对账
- [x] 非加总指标真期间 SQL 去重与加权偏差审计
- [x] 零依赖只读 MCP Server、Agent Skill、Streamlit 分析台与 33 题 Eval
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
