"""生成演示数据库 data/retail.db（零售/访店业务）。"""

from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_FILE = PROJECT_ROOT / "data" / "retail.db"

REGIONS = {
    "华东": ["上海", "杭州", "南京", "苏州", "宁波"],
    "华北": ["北京", "天津", "济南", "青岛", "石家庄"],
    "华南": ["广州", "深圳", "东莞", "厦门", "南宁"],
    "西南": ["成都", "重庆", "昆明", "贵阳"],
    "华中": ["武汉", "长沙", "郑州", "合肥"],
    "东北": ["沈阳", "大连", "哈尔滨", "长春"],
}

VISIT_TYPES = ["例行巡店", "专项检查", "新店开业", "问题回访"]
VISITORS = ["张伟", "李娜", "王强", "陈静", "刘洋", "赵敏", "周涛", "孙悦"]

SCHEMA_SQL = """
CREATE TABLE regions (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE,   -- 大区名称
    manager TEXT NOT NULL           -- 大区负责人
);

CREATE TABLE stores (
    id         INTEGER PRIMARY KEY,
    store_code TEXT NOT NULL UNIQUE,  -- 门店编码
    name       TEXT NOT NULL,         -- 门店名称
    region_id  INTEGER NOT NULL REFERENCES regions(id),
    city       TEXT NOT NULL,         -- 所在城市
    manager    TEXT NOT NULL,         -- 店长
    opened_at  TEXT NOT NULL          -- 开店日期 YYYY-MM-DD
);

CREATE TABLE visits (
    id           INTEGER PRIMARY KEY,
    store_id     INTEGER NOT NULL REFERENCES stores(id),
    visitor      TEXT NOT NULL,      -- 访店人
    visit_date   TEXT NOT NULL,      -- 访店日期 YYYY-MM-DD
    visit_type   TEXT NOT NULL,      -- 访店类型：例行巡店/专项检查/新店开业/问题回访
    status       TEXT NOT NULL,      -- 状态：已完成/待跟进
    score        INTEGER,            -- 门店评分 0-100
    duration_min INTEGER,            -- 停留时长（分钟）
    issues_found INTEGER NOT NULL DEFAULT 0,  -- 发现问题数
    note         TEXT                -- 备注
);

CREATE TABLE sales_monthly (
    id       INTEGER PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    month    TEXT NOT NULL,      -- 月份 YYYY-MM
    revenue  REAL NOT NULL,      -- 营业额（元）
    orders   INTEGER NOT NULL,   -- 订单数
    UNIQUE (store_id, month)
);

CREATE VIEW v_visit_detail AS
SELECT
    v.id            AS visit_id,
    v.visit_date    AS visit_date,
    strftime('%Y-%m', v.visit_date) AS month,
    r.name          AS region,
    s.store_code    AS store_code,
    s.name          AS store_name,
    s.city          AS city,
    v.visitor       AS visitor,
    v.visit_type    AS visit_type,
    v.status        AS status,
    v.score         AS score,
    v.duration_min  AS duration_min,
    v.issues_found  AS issues_found
FROM visits v
JOIN stores s ON s.id = v.store_id
JOIN regions r ON r.id = s.region_id;

CREATE INDEX idx_visits_date ON visits(visit_date);
CREATE INDEX idx_visits_store ON visits(store_id);
CREATE INDEX idx_sales_month ON sales_monthly(month);
"""


def build(seed: int = 42, end_date: date = date(2026, 12, 29), months: int = 6) -> Path:
    rnd = random.Random(seed)
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    if DB_FILE.exists():
        DB_FILE.unlink()

    conn = sqlite3.connect(DB_FILE)
    try:
        conn.executescript(SCHEMA_SQL)

        region_ids: dict[str, int] = {}
        for rid, (region, _cities) in enumerate(REGIONS.items(), start=1):
            conn.execute(
                "INSERT INTO regions (id, name, manager) VALUES (?, ?, ?)",
                (rid, region, f"{region}大区总监{rnd.choice(['何斌', '马琳', '徐峰', '高洁'])}"),
            )
            region_ids[region] = rid

        store_ids: list[tuple[int, str, str]] = []
        sid = 0
        for region, cities in REGIONS.items():
            for city in cities:
                sid += 1
                store_name = f"{city}{rnd.choice(['中心', '万象', '旗舰', '滨江', '新城'])}店"
                opened = end_date - timedelta(days=rnd.randint(120, 1500))
                conn.execute(
                    "INSERT INTO stores (id, store_code, name, region_id, city, manager, opened_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        sid,
                        f"S{sid:04d}",
                        store_name,
                        region_ids[region],
                        city,
                        f"{rnd.choice('张李王陈刘赵周孙')}{rnd.choice(['磊', '敏', '强', '悦', '博', '婷'])}",
                        opened.isoformat(),
                    ),
                )
                store_ids.append((sid, store_name, region))

        start_month = _shift_month(end_date, -(months - 1))
        visit_rows: list[tuple] = []
        for offset in range(months):
            month_start = _shift_month(start_month, offset)
            month_key = month_start.strftime("%Y-%m")
            for store_id, _name, _region in store_ids:
                visit_times = rnd.randint(2, 5)
                for _ in range(visit_times):
                    day = rnd.randint(1, 27)
                    visit_day = date(month_start.year, month_start.month, day)
                    if visit_day > end_date:
                        continue
                    if rnd.random() < 0.12:
                        visit_type = "问题回访"
                    elif offset == months - 1 and day <= 10 and rnd.random() < 0.2:
                        visit_type = "新店开业"
                    else:
                        visit_type = rnd.choice(VISIT_TYPES[:2])
                    score = min(100, max(52, int(rnd.gauss(86, 8))))
                    visit_rows.append(
                        (
                            store_id,
                            rnd.choice(VISITORS),
                            visit_day.isoformat(),
                            visit_type,
                            "待跟进" if rnd.random() < 0.18 else "已完成",
                            score,
                            rnd.randint(35, 180),
                            max(0, int(rnd.gauss(2.4, 1.6))),
                            rnd.choice(
                                [
                                    "陈列需优化",
                                    "库存周转偏慢",
                                    "员工服务标准待培训",
                                    "促销物料缺失",
                                    "卫生问题已整改",
                                    "",
                                ]
                            ),
                        )
                    )
            _ = month_key

        conn.executemany(
            "INSERT INTO visits (store_id, visitor, visit_date, visit_type, status, score, "
            "duration_min, issues_found, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            visit_rows,
        )

        sales_rows: list[tuple] = []
        for offset in range(months):
            month_start = _shift_month(start_month, offset)
            month_key = month_start.strftime("%Y-%m")
            seasonal = 1.0 + (0.18 if month_start.month in (11, 12) else 0.0)
            for store_id, _name, region in store_ids:
                base = rnd.uniform(280_000, 950_000) * seasonal
                if region in ("华东", "华南"):
                    base *= 1.15
                sales_rows.append(
                    (
                        store_id,
                        month_key,
                        round(base, 2),
                        int(base / rnd.uniform(120, 260)),
                    )
                )

        conn.executemany(
            "INSERT INTO sales_monthly (store_id, month, revenue, orders) VALUES (?, ?, ?, ?)",
            sales_rows,
        )
        conn.commit()

        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("regions", "stores", "visits", "sales_monthly")
        }
    finally:
        conn.close()

    print(f"演示数据库已生成：{DB_FILE}")
    for table, total in counts.items():
        print(f"  - {table}: {total} 行")
    return DB_FILE


def _shift_month(day: date, offset: int) -> date:
    total = day.year * 12 + (day.month - 1) + offset
    return date(total // 12, total % 12 + 1, 1)


if __name__ == "__main__":
    target = build()
    sys.exit(0 if target.exists() else 1)
