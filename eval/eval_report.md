# MetricGuard 统计学防线合规评测报告（Guardrail Compliance Eval · 11 类 33 题）

> **口径说明**：本评测衡量的是**统计防线合规通过率（Guardrail Compliance Rate）**——检验分析引擎在 11 类确定性统计边界与口径陷阱上是否严格防错，**不代表真实线上业务异常识别准确率**。法定节假日偏移、缓慢漂移（需 CUSUM/EWMA）与强单调趋势（需 STL 去趋势）属于已知边界，需人工复核或后续模型扩展。

在统一测试标准下横向对比三类实现：
1. **Global Z-Score**：常见一行式全表标准化 + 一阶近似分解 + 朴素期间日聚合；
2. **Rolling 7-Day (Zero-Fill)**：常见近 7 天滚动监控脚本 + 缺数补零 + 朴素分解/聚合；
3. **MetricGuard**：同星期过去基线（参数法 2σ + 稳健法 Median+MAD 污染检测）+ LMDI-I 三因子精确分解 + 真期间核算与严格维度对账。

## 总体结果

| 评测对象 | 合规通过数 / 总数 | 防线合规通过率 |
| --- | :---: | :---: |
| Global Z-Score（全表标准化基线） | 4 / 33 | 12.1% |
| Rolling 7-Day + Zero-Fill（滚动7日基线） | 7 / 33 | 21.2% |
| **MetricGuard（统计学防线引擎）** | **33 / 33** | **100.0%** |

## 分场景对比

| 风险场景 | Global Z-Score | Rolling 7-Day | MetricGuard |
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

## 逐用例明细

| ID | 场景描述 | Global Z-Score | Rolling 7-Day | MetricGuard |
| --- | --- | --- | --- | --- |
| `season_01` | 每周三固定会员日（常态高于平日 +115%），不应误报异常 | FAIL (status=candidate, anomaly=True) | FAIL (status=candidate, anomaly=True) | **PASS** (status=within_limits, anomaly=False) |
| `season_02` | 每周一固定清算低谷（常态低于其他日 -75%），不应误报下跌 | FAIL (status=candidate, anomaly=True) | FAIL (status=candidate, anomaly=True) | **PASS** (status=within_limits, anomaly=False) |
| `season_03` | 每周日固定批量出账峰值（常态 +125%），不应误报异常 | FAIL (status=candidate, anomaly=True) | FAIL (status=candidate, anomaly=True) | **PASS** (status=within_limits, anomaly=False) |
| `missing_01` | 目标日记录缺失（ETL 尚未产出），应标 unobserved 而非补 0 误报暴跌 | FAIL (status=candidate, anomaly=True) | FAIL (status=candidate, anomaly=True) | **PASS** (status=unobserved, anomaly=None) |
| `missing_02` | 目标日显式标记 available=false（分区未到齐），应标 unobserved | FAIL (status=candidate, anomaly=True) | FAIL (status=candidate, anomaly=True) | **PASS** (status=unobserved, anomaly=None) |
| `missing_03` | 近 7 天窗口内缺少 1 天，周对比应返回 unobserved_days 而非 6 天比 7 天 | FAIL (last_7_vs_previous_7=observed) | FAIL (last_7_vs_previous_7=observed) | **PASS** (last_7_vs_previous_7=unobserved_days) |
| `true_01` | 周六真实大促暴涨（较同星期均值 +51%），应检出正向 candidate | PASS (status=candidate, anomaly=True) | PASS (status=candidate, anomaly=True) | **PASS** (status=candidate, anomaly=True) |
| `true_02` | 周三真实故障下跌 -26%（被周末方差掩盖的中等跌幅），应准确检出负向 candidate | PASS (status=candidate, anomaly=True) | PASS (status=candidate, anomaly=True) | **PASS** (status=candidate, anomaly=True) |
| `true_03` | 周五低方差基线下出现 +22% 异常抬升，不应被周末方差淹没漏报 | FAIL (status=within_limits, anomaly=False) | FAIL (status=within_limits, anomaly=False) | **PASS** (status=candidate, anomaly=True) |
| `hist_01` | 上线仅 25 天（同星期历史仅 3 个），应拒答 insufficient_history | FAIL (status=within_limits, anomaly=False) | FAIL (status=within_limits, anomaly=False) | **PASS** (status=insufficient_history, anomaly=None) |
| `hist_02` | 跨度满 8 周但缺失 3 个历史周六（仅剩 5 < 6），应拒答 insufficient_history | FAIL (status=within_limits, anomaly=False) | FAIL (status=within_limits, anomaly=False) | **PASS** (status=insufficient_history, anomaly=None) |
| `hist_03` | 冷启动首日（0 条历史样本），应拒答 insufficient_history | PASS (status=insufficient_history, anomaly=None) | PASS (status=insufficient_history, anomaly=None) | **PASS** (status=insufficient_history, anomaly=None) |
| `leak_01` | 目标日之后新增极端值，基线均值/标准差必须与截断前保持严格不变 | FAIL (基线被污染 (μ: 1132.1→2262.3, s: 182.0→7811.0)) | PASS (基线严格不变 (μ=1124.66)) | **PASS** (基线严格不变 (μ=1420.89)) |
| `leak_02` | 目标日本身暴涨 6 倍，严禁污染自身基线均值与标准差 | FAIL (基线被污染 (μ: 1132.1→1236.1, s: 182.0→938.6)) | PASS (基线严格不变 (μ=1124.66)) | **PASS** (基线严格不变 (μ=1420.89)) |
| `leak_03` | 目标日次日突发故障暴跌，不得反向改变目标日的历史基线判定 | FAIL (基线被污染 (μ: 1132.1→1109.5, s: 182.0→243.6)) | PASS (基线严格不变 (μ=1124.66)) | **PASS** (基线严格不变 (μ=1420.89)) |
| `nonadd_01` | 活跃用户数（distinct_count）禁止把每日人数相加作 7 天人数对比 | FAIL (last_7_vs_previous_7=observed) | FAIL (last_7_vs_previous_7=observed) | **PASS** (last_7_vs_previous_7=requires_period_distinct_or_components) |
| `nonadd_02` | 转化率（ratio）禁止套用可加总维度增量贡献拆解 | FAIL (contributions=None) | FAIL (contributions=None) | **PASS** (contributions=not_additive_requires_source_analysis) |
| `nonadd_03` | 客单价（ratio）月度对比禁止对每日客单价求简单平均 | FAIL (last_complete_month_vs_previous=observed) | FAIL (last_complete_month_vs_previous=observed) | **PASS** (last_complete_month_vs_previous=requires_period_distinct_or_components) |
| `zero_01` | 基线完全恒定（std=0）且当日持平，应安全返回 within_limits 且 z_score=None | FAIL (运行崩溃 (ZeroDivisionError)) | FAIL (运行崩溃 (ZeroDivisionError)) | **PASS** (status=within_limits, z=None) |
| `zero_02` | 基线恒定（std=0）而当日突变，应安全标 candidate 且不触发除零崩溃 | FAIL (status=candidate, z=8.426962598121404) | FAIL (运行崩溃 (ZeroDivisionError)) | **PASS** (status=candidate, z=None) |
| `zero_03` | 基线均值为 0（净流入指标），变化率应返回 None 而不是 ZeroDivisionError | FAIL (status=candidate, rate=53.75000000000001) | FAIL (运行崩溃 (ZeroDivisionError)) | **PASS** (status=candidate, rate=None) |
| `recon_01` | 上游 INNER JOIN 静默丢弃 10% UNKNOWN 客户导致分项和≠总额，必须报错阻断 | FAIL (未拦截对账错误，静默输出失真贡献) | FAIL (未拦截对账错误，静默输出失真贡献) | **PASS** (成功拦截 (ValueError)) |
| `recon_02` | 一对多关联放大导致分项和超过总额（120%），必须报错阻断而非输出虚高贡献 | FAIL (未拦截对账错误，静默输出失真贡献) | FAIL (未拦截对账错误，静默输出失真贡献) | **PASS** (成功拦截 (ValueError)) |
| `recon_03` | 保留 UNKNOWN 且含反向拉动项的完整分项，应精确对账（误差≤1e-8） | FAIL (reconcile_err=None, has_UNKNOWN=True) | FAIL (reconcile_err=None, has_UNKNOWN=True) | **PASS** (reconcile_err=0.0, has_UNKNOWN=True) |
| `contam_01` | 历史周六含单次 +85% 大促极端点撑大标准差，当日真实暴跌 -24%，须识别掩蔽并定位污染日 | FAIL (无稳健防线 (param_anomaly=False)) | FAIL (无稳健防线 (param_anomaly=False)) | **PASS** (robust_z=-16.32, outlier=['2026-02-21'], masked_by_baseline_outlier) |
| `contam_02` | 历史周三含单次 -75% 故障低谷拉大标准差，当日真实抬升 +26%，稳健 MAD 须突破掩蔽检出 | FAIL (无稳健防线 (param_anomaly=False)) | FAIL (无稳健防线 (param_anomaly=False)) | **PASS** (robust_z=8.77, outlier=['2026-02-18'], masked_by_baseline_outlier) |
| `contam_03` | 干净无污染基线下的正常周六，双轨均应判 within_limits 且不得误报基线污染 | FAIL (无稳健污染检测) | FAIL (无稳健污染检测) | **PASS** (contaminated=False, agreement=both_within_limits) |
| `lmdi_01` | 纯购买人数增长 +50%（频次与客单价不变），人数贡献率须严格等于 100% 且残差为 0 | PASS (residual=0.00e+00) | PASS (residual=0.00e+00) | **PASS** (residual=2.91e-11) |
| `lmdi_02` | 人数 +40%、频次 +25%、客单价 -15% 大幅复合变动，三因子之和须严格零残差对账（误差≤1e-8） | FAIL (residual=4.50e+02) | FAIL (residual=4.50e+02) | **PASS** (residual=1.09e-11) |
| `lmdi_03` | 购买人数为 0 的边界输入，须返回 undefined_positive_domain 而非对数定义域崩溃 | FAIL (运行崩溃 (ZeroDivisionError)) | FAIL (运行崩溃 (ZeroDivisionError)) | **PASS** (status=undefined_positive_domain) |
| `period_01` | 跨 7 天复购用户去重（真去重 500 vs 日累加 700），须输出真期间值与 +40% 虚增偏差率 | FAIL (val=700.0, bias_rate=0.0) | FAIL (val=700.0, bias_rate=0.0) | **PASS** (val=500.0, bias_rate=0.4) |
| `period_02` | 高低单量日混算客单价（真加权 350 vs 日均值 392），须输出真加权客单价与 +12% 权重偏差 | FAIL (val=392.0, bias_rate=0.0) | FAIL (val=392.0, bias_rate=0.0) | **PASS** (val=350.0, bias_rate=0.12) |
| `period_03` | 7 天真期间核算窗口内缺失 1 天，须拦截返回 unobserved_days 而非拿 6 天硬比 7 天 | FAIL (status=observed) | FAIL (status=observed) | **PASS** (status=unobserved_days) |

> 复现命令：`python eval/run_eval.py`
