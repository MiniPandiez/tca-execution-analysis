"""SQLite storage and the SQL that computes fill-level and order-level TCA numbers.

Sign convention used everywhere: side is +1 for a buy and -1 for a sell, and a
positive cost in basis points (bps) means the client paid more than the benchmark.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE quotes (
    symbol TEXT NOT NULL, ts INTEGER NOT NULL, bid REAL NOT NULL, ask REAL NOT NULL,
    PRIMARY KEY (symbol, ts)
) WITHOUT ROWID;
CREATE TABLE market_trades (
    symbol TEXT NOT NULL, ts INTEGER NOT NULL, price REAL NOT NULL, size INTEGER NOT NULL
);
CREATE INDEX market_trades_symbol_ts ON market_trades (symbol, ts);
CREATE TABLE parent_orders (
    order_id INTEGER PRIMARY KEY, client TEXT NOT NULL, symbol TEXT NOT NULL,
    side INTEGER NOT NULL CHECK (side IN (-1, 1)), strategy TEXT NOT NULL,
    start_ts INTEGER NOT NULL, end_ts INTEGER NOT NULL, qty INTEGER NOT NULL CHECK (qty > 0)
);
CREATE TABLE fills (
    fill_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES parent_orders (order_id),
    ts INTEGER NOT NULL, venue TEXT NOT NULL,
    liquidity TEXT NOT NULL CHECK (liquidity IN ('aggressive', 'passive', 'midpoint')),
    price REAL NOT NULL, qty INTEGER NOT NULL CHECK (qty > 0)
);
CREATE INDEX fills_order ON fills (order_id);
"""

# One row per fill: the quote at the fill, the spread paid, and markouts after it.
FILL_METRICS_SQL = """
SELECT f.fill_id, f.order_id, o.client, o.symbol, o.side, o.strategy,
       f.ts, f.venue, f.liquidity, f.price, f.qty,
       (q.bid + q.ask) / 2.0                                                AS mid,
       2.0 * o.side * (f.price - (q.bid + q.ask) / 2.0)
           / ((q.bid + q.ask) / 2.0) * 1e4                                  AS eff_spread_bps,
       o.side * ((q5.bid + q5.ask) / 2.0 - f.price) / f.price * 1e4         AS markout_5s_bps,
       o.side * ((q30.bid + q30.ask) / 2.0 - f.price) / f.price * 1e4       AS markout_30s_bps,
       o.side * ((q60.bid + q60.ask) / 2.0 - f.price) / f.price * 1e4       AS markout_60s_bps
FROM fills f
JOIN parent_orders o ON o.order_id = f.order_id
JOIN quotes q   ON q.symbol   = o.symbol AND q.ts   = f.ts
JOIN quotes q5  ON q5.symbol  = o.symbol AND q5.ts  = f.ts + 5
JOIN quotes q30 ON q30.symbol = o.symbol AND q30.ts = f.ts + 30
JOIN quotes q60 ON q60.symbol = o.symbol AND q60.ts = f.ts + 60
ORDER BY f.fill_id
"""

# One row per parent order: average fill price against arrival and interval VWAP.
ORDER_METRICS_SQL = """
WITH fill_agg AS (
    SELECT order_id, SUM(price * qty) / SUM(qty) AS avg_price, SUM(qty) AS filled_qty
    FROM fills GROUP BY order_id
),
interval_tape AS (
    SELECT o.order_id,
           SUM(t.price * t.size) / SUM(t.size) AS interval_vwap,
           SUM(t.size)                         AS market_volume
    FROM parent_orders o
    JOIN market_trades t ON t.symbol = o.symbol AND t.ts BETWEEN o.start_ts AND o.end_ts
    GROUP BY o.order_id
),
day_volume AS (
    SELECT symbol, SUM(size) AS day_volume FROM market_trades GROUP BY symbol
)
SELECT o.order_id, o.client, o.symbol, o.side, o.strategy, o.start_ts, o.end_ts, o.qty,
       100.0 * o.qty / d.day_volume                                          AS pct_adv,
       (a.bid + a.ask) / 2.0                                                 AS arrival_mid,
       fa.avg_price, fa.filled_qty, it.interval_vwap, it.market_volume,
       1.0 * fa.filled_qty / it.market_volume                                AS participation,
       o.side * (fa.avg_price - (a.bid + a.ask) / 2.0)
           / ((a.bid + a.ask) / 2.0) * 1e4                                   AS shortfall_bps,
       o.side * (fa.avg_price - it.interval_vwap) / it.interval_vwap * 1e4   AS vwap_slippage_bps
FROM parent_orders o
JOIN fill_agg fa      ON fa.order_id = o.order_id
JOIN interval_tape it ON it.order_id = o.order_id
JOIN day_volume d     ON d.symbol    = o.symbol
JOIN quotes a         ON a.symbol    = o.symbol AND a.ts = o.start_ts
ORDER BY o.order_id
"""


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA foreign_keys = ON")
    return con


def load(con: sqlite3.Connection, tables: dict[str, pd.DataFrame]) -> None:
    con.executescript(SCHEMA)
    for name in ("quotes", "market_trades", "parent_orders", "fills"):
        tables[name].to_sql(name, con, if_exists="append", index=False)
    con.commit()


def fill_metrics(con: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query(FILL_METRICS_SQL, con)


def order_metrics(con: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query(ORDER_METRICS_SQL, con)
