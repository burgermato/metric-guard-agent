# 🛡️ MetricGuard

**面向经营数据分析的统计学防误判与异动归因引擎 —— 零依赖核心（双轨 2σ/MAD 抗掩蔽 + LMDI-I 三因子精确分解 + 真期间 SQL 去重审计）+ 33 题统计学 Eval + 标准 Agent Skill & 只读 MCP Server。**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Core Dependencies](https://img.shields.io/badge/Core%20Engine-Zero%20External%20Deps-10b981)
![Guardrail Compliance](https://img.shields.io/badge/Guardrail%20Compliance-33%2F33%20(100%25)-16a34a)
![MCP](https://img.shields.io/badge/MCP-JSON--RPC%202.0%20Stdio-2563eb)
![License](https://img.shields.io/badge/License-MIT-64748b)

---

## 为什么做这个项目？（真实经营分析中的 6 类统计翻车）

无论是手工写监控脚本，还是让大模型自动分析经营报表，在实际业务中最常出现 **6 类隐蔽但致命的统计学错误**：

1. **周期性误报**：用近 7 天滚动均值判异动，把每周固定会员日/周末峰值误报为异常，同时高周末方差掩盖工作日的真实故障；
2. **历史基线污染（掩蔽效应 / Masking Effect）**：过去 8 个周六只要混入 1 次大促暴涨，参数法 `均值 ± 2σ` 的标准差会被成倍撑大，导致后续周六发生真实 `-25%` 暴跌时**完全漏报**；
3. **缺数补零假暴跌**：上游 ETL 分区未到齐，脚本默认 `.fillna(0)` 直接拉响 `-100%` 假警报；
4. **多因子归因残差失真**：传统一阶线性分解在多因子同时变动时留下显著交叉项残差，无法精确区分“购买人数、人均下单频次、客单价”各自贡献；
5. **非加总指标误算**：把每日 DAU 直接相加当作周活/月活（实测月度虚增超 `+180%`！），或把每日客单价求简单平均引入权重偏差；
6. **维度对账失真与缺乏复核**：`INNER JOIN` 静默丢弃 `UNKNOWN` 客户或一对多放大金额，且缺乏证据哈希和 Human-in-the-Loop 人工复核闭环。

**MetricGuard 的核心设计原则**：
> **统计学防线、真期间 SQL 核算与零残差数学分解全部交给零依赖确定性引擎；AI Agent 只负责只读工具编排与线索整理；业务根因与误报判定留给人工复核。**

---

## 系统架构

```mermaid
flowchart LR
    D[SQLite 只读库 / 业务 CSV] --> E[MetricGuard 零依赖统计学核心]
    subgraph E [确定性统计防线引擎]
        E1[双轨同星期基线<br/>参数 μ±2s + 稳健 Median/MAD 污染检测]
        E2[零残差因素分解<br/>LMDI-I 三因子 U×F×A + 对称二因子]
        E3[严格人货场对账<br/>保留 UNKNOWN · 误差≤1e-8]
        E4[非加总真期间 SQL 审计<br/>COUNT DISTINCT & 加权客单价偏差对比]
    end
    E --> W[Streamlit 数据分析台<br/>控制图 · 瀑布图 · 偏差审计 · HITL]
    E --> M[只读 MCP Server + Agent Skill<br/>挂载 Claude / Cursor / Antigravity]
    E -. 11 类 33 题边界测试 .-> V[统计学防误判 Eval 基准]
```

---

## 🧪 统计学防误判评测结果（Guardrail Compliance Eval · 11 类 33 题）

> **口径说明**：本评测衡量的不是“真实线上业务异常预测准确率”，而是 **统计防线合规通过率（Guardrail Compliance Rate）**——用于验证分析引擎在周期性、缺数未到齐、未来数据防穿越、非加总指标、零边界、维度对账、基线污染掩蔽与 LMDI 残差等 **11 类确定性统计学陷阱**上是否严格不犯错。

运行 `python eval/run_eval.py` 可 100% 复现以下实测对比（逐题明细见 [`eval/eval_report.md`](eval/eval_report.md)）：

| 风险场景（每类 3 题） | Global Z-Score | Rolling 7-Day (Zero-Fill) | **MetricGuard** |
|---|:---:|:---:|:---:|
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

---

## 内置合成零售基准库实测场景

仓库内置 [`data/demo_retail.db`](data/demo_retail.db)（180 观测日、19,578 笔订单、含 ~6% `UNKNOWN` 客户分层，明确定位为开源合成基准数据），预置 5 个经典业务与统计陷阱：

| 日期 | 场景类型 | 核心统计证据 |
|---|---|---|
| `2026-05-16` | **大促量增（人数+频次拉动）** | GMV `75,101.47` vs 基线 `46,037.96`（`+63.1%`）；LMDI 三因子精确分解：**购买人数 `+77.5%`、人均频次 `+11.8%`、客单价 `+10.7%`**（残差 `5.8e-11`） |
| `2026-06-03` | **高客单价驱动抬升** | GMV `64,152.13` vs 基线 `32,356.28`（`+98.3%`）；LMDI 三因子：**客单价贡献 `+94.4%`**，购买人数仅 `+4.5%`、频次 `+1.0%` |
| `2026-06-11` | **单渠道故障下跌 + 期间去重审计** | GMV 下跌中 **`MiniProgram` 单独贡献超 90% 跌幅**；同日查看 `active_customers` 可实测月度朴素日累加较 SQL 真去重虚高 **`+181.4%`**（增速扭曲 `+7.8 pp`） |
| `2026-06-18` | **ETL 延迟缺数陷阱** | 显式标为 `unobserved`（`is_anomaly=null`），**绝不补零、不误报 `-100%` 暴跌** |
| `2026-06-20` | **历史大促污染导致 2σ 掩蔽漏报** | 因 `2026-05-16` 仍在 8 周周六基线内将标准差撑大 **`2.50x`**，传统参数法 `z = -1.53` 漏报；**稳健 MAD 精准突破掩蔽检出（`z_MAD = -3.18`）**并指出污染日 `2026-05-16` |

---

## 快速上手

### 1. 启动交互式数据分析台

```bash
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

### 2. 运行零依赖自动化测试与 33 题 Eval 基准

```bash
# 运行全部 19 项单元测试与 MCP 端到端集成测试（无需 pytest）
PYTHONPATH=src python -m unittest discover -s tests -v

# 复现 11 类 33 题统计学防误判评测报告
python eval/run_eval.py

# 命令行输出单日双轨诊断报告（示例：历史大促掩蔽场景）
PYTHONPATH=src python -m metric_guard.cli analyze --date 2026-06-20 --metric gmv
```

### 3. 挂载只读 MCP Server 与 Agent Skill

核心统计包与 MCP Server **零外部依赖**（仅需 Python 3.10+ 标准库）：

```bash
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

搭配 [`skill/SKILL.md`](skill/SKILL.md) 即可按五步统计学规范调用 6 个只读工具（`inspect_dataset` / `scan_anomalies` / `analyze_anomaly` / `analyze_csv_anomaly` / `get_operational_clues` / `render_review_report`）。

---

## 已知统计边界与后续扩展方向

本引擎旨在用确定性规则封死上述 11 类高频统计与口径陷阱，**不宣称可全自动识别一切复杂业务异常**。以下场景超出当前规则引擎的直接适用范围，需结合人工复核或后续方法扩展：

| 已知局限场景 | 原因说明 | 后续扩展方向 |
|---|---|---|
| **法定节假日 / 农历大促** | 同星期基线仅对齐周几，不区分春节、国庆或双 11 等特殊日历日 | 引入节假日日历特征或人工日历白名单 |
| **缓慢渐进式漂移（温水煮青蛙）** | 如转化率连续多周每日微跌 1%，单日指标仍落在滚动基线内 | 引入 CUSUM / EWMA 累积偏移控制图，并结合周/月趋势 |
| **高速单调增长/衰退期业务** | 新业务若每周自然增长 15%，静态过去 8 周均值会持续偏低导致误报 | 接入 STL 季节趋势分解（先去趋势再测残差） |
| **超稀疏 / 零膨胀分布** | 冷门低频品类日单量仅 0–3 单时严重右偏，且超半数日为 0 时 MAD 退化 | 针对低频计数指标改用泊松/负二项分布界限 |
| **相关线索 ≠ 因果证明** | LMDI 与人货场拆解本质为算术结构分解，同期活动仅作待核验线索 | 因果效应须结合 A/B 实验或准实验（DID/合成控制）验证 |

### 诚实声明

- **数据来源**：`data/demo_retail.db` 与 `data/demo_retail_daily.csv` 均为确定性合成基准数据，不含真实企业机密或个人隐私。
- **人工复核优先**：每份报告默认状态均为 `pending_human_review`，Agent 严禁代签人工复核结论。
