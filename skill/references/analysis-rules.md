# 统计计算规则与防误判边界

## 1. 双轨同星期基线：参数法 2σ 与稳健法 Median+MAD

- **历史窗口**：日级指标默认选取目标日之前最近 `8` 个相同星期，至少需要 `6` 个有效观测。
- **防穿越约束**：基线严格满足 `d < target_date`，绝不把目标日或未来日期纳入均值、中位数或离散度计算。
- **参数法（Parametric）**：样本标准差 $s = \sqrt{\frac{1}{n-1}\sum_{i=1}^n (x_i - \mu)^2}$（`ddof=1`），上下界 $[\mu - k\cdot s, \mu + k\cdot s]$（默认 $k=2$）。
- **稳健法（Robust Median + MAD）**：针对历史基线中混入单次大促或故障极端值引发的“掩蔽效应（Masking Effect）”，同步计算中位数 $m = \text{median}(X)$、绝对中位差 $\text{MAD} = \text{median}(|x_i - m|)$ 及正态一致性尺度 $\sigma_{\text{MAD}} = 1.4826 \times \text{MAD}$，默认判定界限 $[m - 3\sigma_{\text{MAD}}, m + 3\sigma_{\text{MAD}}]$。
- **基线污染审计**：按 Iglewicz & Hoaglin (1993) 标准检查历史基线各观测值 $|(x_i - m) / \sigma_{\text{MAD}}| > 3.5$；若检测到历史污染点并导致参数法漏报（`masked_by_baseline_outlier`），输出污染日期与方差膨胀倍数 $s / \sigma_{\text{MAD}}$。
- **零边界保护**：$s = 0$ 或 $\sigma_{\text{MAD}} = 0$ 时不除零、`z_score = null`；$\mu = 0$ 时 `change_rate = null`。

## 2. 缺失日与非加总指标真期间核算

- **缺失不补零**：未出现或 `available: false` 的日期标为 `unobserved`；周/月窗口含任意缺失日返回 `unobserved_days`。
- **非加总指标保护与真期间核算**：
  - 仅凭日级聚合序列时，`distinct_count`（人数）和 `ratio`（客单价/转化率）禁止日累加或简单平均，返回 `requires_period_distinct_or_components`。
  - 当具备底层只读 SQL 权限时，回源执行精确 `COUNT(DISTINCT customer_id)` 与加权 `SUM(amount)/COUNT(DISTINCT order_id)`，并量化输出“朴素日聚合相对真期间值的高估/权重偏差率”。

## 3. 人货场维度贡献与严格对账

- 对可加总指标的每个支持维度，在**同一组基线日期**上计算 $\Delta_g = x_{g,\text{target}} - \bar{x}_{g,\text{baseline}}$。
- 每一天所有分组值之和必须与整体指标值对账（误差 $\le 10^{-8}$），严禁 `INNER JOIN` 静默丢弃 `UNKNOWN` 或一对多放大。

## 4. 无残差因素分解：对称二因子与 LMDI-I 三因子

1. **对称二因子分解**（$S = N \times A$）：
   $$\Delta S = (N_1 - N_0)\cdot \frac{A_1 + A_0}{2} + (A_1 - A_0)\cdot \frac{N_1 + N_0}{2}$$
2. **LMDI-I 三因子精确无残差分解**（$S = U \times F \times A$，其中 $U$ 为购买人数、$F=N/U$ 为人均下单频次、$A=S/N$ 为客单价）：
   $$\Delta S = L(S_1, S_0)\ln\frac{U_1}{U_0} + L(S_1, S_0)\ln\frac{F_1}{F_0} + L(S_1, S_0)\ln\frac{A_1}{A_0}, \quad L(S_1, S_0) = \frac{S_1 - S_0}{\ln S_1 - \ln S_0}$$
   当 $S_1 = S_0$ 时取极限 $L(S_1, S_0) = S_0$；要求正定义域（$U, N, S > 0$），否则返回 `undefined_positive_domain`。三项贡献之和严格等于 $\Delta S$，无交叉项残差，且满足因子顺序不变性。
