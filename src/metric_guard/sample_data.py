"""Deterministic synthetic retail benchmark database builder.

Generates a lightweight SQLite database (`data/demo_retail.db`) and matching daily CSV
(`data/demo_retail_daily.csv`) with 5 clearly documented benchmark scenarios:
1. Natural weekday seasonality (weekends ~+42%, Fridays ~+18%) to test false-positive resistance
2. 2026-05-16 (Sat): Flash-sale surge (+~68% GMV, volume & user-driven on App + Electronics/Beauty)
3. 2026-06-03 (Wed): High-ticket VIP launch (+~56% GMV, AOV-driven with near-normal order count)
4. 2026-06-11 (Thu): MiniProgram channel outage drop (-~24% GMV, >95% concentrated in MiniProgram)
5. 2026-06-18 (Thu): Missing/unobserved ETL pipeline delay day (no rows; must NOT be imputed as 0)
6. 2026-06-20 (Sat): Masked drop (-~25% GMV) hidden from parametric 2-sigma by the 2026-05-16 promo
   outlier inside its 8-week Saturday baseline, caught by Robust Median+MAD contamination guard!
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path
import random
import sqlite3
from typing import Any

START_DATE = date(2026, 1, 1)
END_DATE = date(2026, 6, 30)
MISSING_DATE = date(2026, 6, 18)

WEEKDAY_VOLUME_MULTIPLIER = {
    0: 0.94,  # Mon
    1: 0.97,  # Tue
    2: 1.00,  # Wed
    3: 1.02,  # Thu
    4: 1.18,  # Fri
    5: 1.44,  # Sat
    6: 1.39,  # Sun
}

CATEGORIES: list[tuple[str, float, float, float]] = [
    ("Electronics", 0.22, 620.0, 95.0),
    ("Beauty", 0.24, 240.0, 38.0),
    ("Apparel", 0.22, 280.0, 45.0),
    ("Grocery", 0.20, 125.0, 20.0),
    ("Home", 0.12, 340.0, 55.0),
]

CHANNELS: list[tuple[str, float]] = [
    ("App", 0.44),
    ("MiniProgram", 0.30),
    ("Web", 0.15),
    ("OfflineStore", 0.11),
]

CUSTOMER_TIERS: list[tuple[str, float, float]] = [
    ("VIP", 0.24, 1.28),
    ("Regular", 0.50, 1.00),
    ("New", 0.20, 0.85),
    ("UNKNOWN", 0.06, 0.95),
]

BENCHMARK_CAMPAIGNS = [
    (
        "CAMP-2026-03",
        "春季会员日满减",
        "promotion",
        "2026-03-14",
        "2026-03-15",
        "ALL",
        42,
        "常规小幅促销，用于对照非极端促销期。",
    ),
    (
        "CAMP-2026-05",
        "516 超级品牌闪购日",
        "promotion",
        "2026-05-16",
        "2026-05-16",
        "App",
        168,
        "App 端 Electronics 与 Beauty 限时满减券，订单量与购买人数同步拉升（待人工确认增量）。",
    ),
    (
        "CAMP-2026-06A",
        "旗舰数码新品 VIP 首发",
        "product_launch",
        "2026-06-03",
        "2026-06-03",
        "App",
        31,
        "高客单价旗舰数码面向 VIP 提前发售，订单数接近常态但客单价大幅抬升。",
    ),
    (
        "INC-2026-06B",
        "小程序支付回调异常告警",
        "incident",
        "2026-06-11",
        "2026-06-11",
        "MiniProgram",
        0,
        "10:15-16:40 期间 MiniProgram 渠道支付回调超时率上升，需结合研发日志确认影响范围。",
    ),
    (
        "ETL-2026-06C",
        "订单宽表 T+1 同步延迟",
        "data_pipeline",
        "2026-06-18",
        "2026-06-18",
        "ALL",
        0,
        "2026-06-18 日分区尚未完成入库，该日属于未观测缺失日，禁止补零判异常。",
    ),
    (
        "INC-2026-06D",
        "华南仓履约延迟致周末下单下滑",
        "incident",
        "2026-06-20",
        "2026-06-20",
        "App",
        0,
        "因 5/16 大促极端值仍在 8 周周六基线内撑大标准差，传统 2σ 易发生掩蔽漏报，需稳健 MAD 识别。",
    ),
]


def _weighted_choice(rng: random.Random, items: list[tuple[str, float]]) -> str:
    total = sum(w for _, w in items)
    pick = rng.random() * total
    acc = 0.0
    for label, weight in items:
        acc += weight
        if pick <= acc:
            return label
    return items[-1][0]


def build_demo_dataset(output_dir: str | Path, seed: int = 202604) -> dict[str, Any]:
    """Build deterministic SQLite database and daily CSV in `output_dir`."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    db_path = out / "demo_retail.db"
    csv_path = out / "demo_retail_daily.csv"

    if db_path.exists():
        db_path.unlink()

    rng = random.Random(seed)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE orders (
                order_id TEXT PRIMARY KEY,
                order_date TEXT NOT NULL,
                customer_id TEXT NOT NULL,
                customer_tier TEXT NOT NULL,
                category TEXT NOT NULL,
                channel TEXT NOT NULL,
                amount REAL NOT NULL
            );
            CREATE INDEX idx_orders_date ON orders(order_date);
            CREATE INDEX idx_orders_dim_channel ON orders(order_date, channel);
            CREATE INDEX idx_orders_dim_category ON orders(order_date, category);
            CREATE INDEX idx_orders_dim_tier ON orders(order_date, customer_tier);

            CREATE TABLE campaigns (
                campaign_id TEXT PRIMARY KEY,
                campaign_name TEXT NOT NULL,
                event_type TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                target_channel TEXT NOT NULL,
                voucher_redemptions INTEGER NOT NULL,
                notes TEXT NOT NULL
            );
            """
        )

        conn.executemany(
            """
            INSERT INTO campaigns (
                campaign_id, campaign_name, event_type, start_date, end_date,
                target_channel, voucher_redemptions, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            BENCHMARK_CAMPAIGNS,
        )

        order_rows: list[tuple[Any, ...]] = []
        daily_summary_rows: list[dict[str, Any]] = []
        order_seq = 1

        cur = START_DATE
        day_index = 0
        while cur <= END_DATE:
            iso_d = cur.isoformat()
            if cur == MISSING_DATE:
                cur += timedelta(days=1)
                day_index += 1
                continue

            trend = 1.0 + 0.08 * (day_index / 180.0)
            weekday_mult = WEEKDAY_VOLUME_MULTIPLIER[cur.weekday()]
            daily_noise = rng.gauss(1.0, 0.032)
            base_orders = max(35, int(round(92 * trend * weekday_mult * daily_noise)))

            channel_weights = list(CHANNELS)
            cat_weights = [(c[0], c[1]) for c in CATEGORIES]
            tier_weights = [(t[0], t[1]) for t in CUSTOMER_TIERS]
            special_vip_electronics_boost = False
            repeat_pool_scale = 1.0

            if iso_d == "2026-05-16":
                # Scenario 1: Flash-sale surge (higher users + slightly higher repeat frequency)
                base_orders = int(round(base_orders * 1.50))
                repeat_pool_scale = 0.72
                channel_weights = [
                    ("App", 0.62),
                    ("MiniProgram", 0.20),
                    ("Web", 0.10),
                    ("OfflineStore", 0.08),
                ]
                cat_weights = [
                    ("Electronics", 0.30),
                    ("Beauty", 0.30),
                    ("Apparel", 0.18),
                    ("Grocery", 0.13),
                    ("Home", 0.09),
                ]
            elif iso_d == "2026-06-03":
                # Scenario 2: AOV-driven surge (VIP high-ticket launch; orders nearly normal)
                base_orders = int(round(92 * trend * weekday_mult * 1.02))
                special_vip_electronics_boost = True
                cat_weights = [
                    ("Electronics", 0.38),
                    ("Beauty", 0.18),
                    ("Apparel", 0.17),
                    ("Grocery", 0.15),
                    ("Home", 0.12),
                ]
                tier_weights = [
                    ("VIP", 0.36),
                    ("Regular", 0.42),
                    ("New", 0.16),
                    ("UNKNOWN", 0.06),
                ]
            elif iso_d == "2026-06-11":
                # Scenario 3: Localized MiniProgram channel outage
                base_orders = int(round(base_orders * 0.76))
                channel_weights = [
                    ("App", 0.58),
                    ("MiniProgram", 0.08),
                    ("Web", 0.20),
                    ("OfflineStore", 0.14),
                ]
            elif iso_d == "2026-06-20":
                # Scenario 5: Real -26% Saturday drop masked from parametric 2-sigma by 2026-05-16
                base_orders = int(round(92 * trend * weekday_mult * 0.74))
                channel_weights = [
                    ("App", 0.30),
                    ("MiniProgram", 0.38),
                    ("Web", 0.19),
                    ("OfflineStore", 0.13),
                ]

            cat_price_map = {c[0]: (c[2], c[3]) for c in CATEGORIES}
            tier_mult_map = {t[0]: t[2] for t in CUSTOMER_TIERS}

            day_gmv = 0.0
            day_customers: set[str] = set()
            vip_max = max(30, int(140 * repeat_pool_scale))
            reg_max = max(80, int(480 * repeat_pool_scale))
            new_max = max(120, int(750 * repeat_pool_scale))
            unk_max = max(40, int(260 * repeat_pool_scale))

            for _ in range(base_orders):
                order_id = f"ORD-{iso_d.replace('-', '')}-{order_seq:06d}"
                order_seq += 1

                tier = _weighted_choice(rng, tier_weights)
                category = _weighted_choice(rng, cat_weights)
                channel = _weighted_choice(rng, channel_weights)

                if tier == "VIP":
                    cust_id = f"CUST-V-{rng.randint(1, vip_max):04d}"
                elif tier == "Regular":
                    cust_id = f"CUST-R-{rng.randint(1, reg_max):04d}"
                elif tier == "New":
                    cust_id = f"CUST-N-{rng.randint(1, new_max):04d}"
                else:
                    cust_id = f"CUST-U-{rng.randint(1, unk_max):04d}"

                mean_p, std_p = cat_price_map[category]
                price = max(25.0, rng.gauss(mean_p, std_p) * tier_mult_map[tier])
                if special_vip_electronics_boost and category == "Electronics" and tier == "VIP":
                    price *= 2.15
                elif special_vip_electronics_boost and category == "Electronics":
                    price *= 1.45

                amount = round(price, 2)
                day_gmv += amount
                day_customers.add(cust_id)
                order_rows.append((order_id, iso_d, cust_id, tier, category, channel, amount))

            daily_summary_rows.append(
                {
                    "date": iso_d,
                    "gmv": round(day_gmv, 2),
                    "orders": base_orders,
                    "active_customers": len(day_customers),
                    "aov": round(day_gmv / base_orders, 2),
                }
            )

            cur += timedelta(days=1)
            day_index += 1

        conn.executemany(
            """
            INSERT INTO orders (
                order_id, order_date, customer_id, customer_tier, category, channel, amount
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            order_rows,
        )
        conn.commit()
    finally:
        conn.close()

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "gmv", "orders", "active_customers", "aov"])
        writer.writeheader()
        writer.writerows(daily_summary_rows)

    return {
        "db_path": str(db_path),
        "csv_path": str(csv_path),
        "total_orders": len(order_rows),
        "observed_days": len(daily_summary_rows),
        "missing_date": MISSING_DATE.isoformat(),
        "db_size_bytes": db_path.stat().st_size,
    }
