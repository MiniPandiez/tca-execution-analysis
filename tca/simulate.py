"""Synthetic market and execution data for one trading day.

Everything here is made up. The point is to have data where the true costs are
known in advance, so the analysis can be checked: if the TCA code is right, it
must find the effects planted below.

Planted effects:
  1. Spread cost: aggressive fills pay the far side of the quote, passive fills
     earn the near side, midpoint fills pay nothing.
  2. Market impact: aggressive fills pay an extra cost that grows with the
     square root of the order's size relative to the day's volume.
  3. Adverse selection: passive fills on "Venue B" tend to happen just before
     the price moves against the order (you get filled because someone better
     informed is trading through you).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

SESSION_SECONDS = 23_400          # 09:30 to 16:00
OPEN_TS = 9 * 3600 + 30 * 60      # seconds after midnight
MARKOUT_HORIZONS = (5, 30, 60)    # seconds after each fill
LAST_FILL_GAP = max(MARKOUT_HORIZONS) + 1

VENUES = ("Venue A", "Venue B", "Midpoint M")
STRATEGIES = ("Aggressive", "Balanced", "Passive")
CLIENTS = ("Client 1", "Client 2", "Client 3")

# share of child fills by liquidity type, for each strategy
LIQUIDITY_MIX = {
    "Aggressive": {"aggressive": 0.80, "passive": 0.15, "midpoint": 0.05},
    "Balanced":   {"aggressive": 0.40, "passive": 0.40, "midpoint": 0.20},
    "Passive":    {"aggressive": 0.10, "passive": 0.60, "midpoint": 0.30},
}
# target share of market volume each strategy trades
PARTICIPATION = {"Aggressive": 0.25, "Balanced": 0.10, "Passive": 0.05}


@dataclass(frozen=True)
class SimConfig:
    seed: int = 7
    n_orders: int = 400
    daily_vol: float = 0.015         # 1.5% daily volatility of the mid price
    impact_coef: float = 0.6         # impact = coef * daily_vol * sqrt(qty / ADV)
    toxic_venue: str = "Venue B"
    toxic_candidates: int = 5        # higher = stronger adverse selection
    toxic_horizon: int = 30


SYMBOLS = pd.DataFrame(
    {
        "symbol": ["ALPH", "BRVO", "CHRL", "DLTA", "ECHO", "FXTR"],
        "start_price": [24.10, 57.80, 88.25, 132.40, 15.65, 41.30],
        "half_spread": [0.005, 0.010, 0.015, 0.025, 0.005, 0.010],
        "daily_volume": [2_400_000, 1_100_000, 800_000, 450_000, 3_000_000, 1_500_000],
    }
)


def _intraday_shape(n: int) -> np.ndarray:
    """U-shaped volume profile: busy at the open and close, quiet at lunch."""
    x = np.linspace(-1.0, 1.0, n)
    w = 1.0 + 2.0 * x**2
    return w / w.sum()


def simulate_market(cfg: SimConfig, rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One quote per second per symbol, and one aggregated print per second."""
    quotes, trades = [], []
    shape = _intraday_shape(SESSION_SECONDS)
    ts = OPEN_TS + np.arange(SESSION_SECONDS)
    sigma_s = cfg.daily_vol / np.sqrt(SESSION_SECONDS)
    for row in SYMBOLS.itertuples(index=False):
        log_mid = np.log(row.start_price) + np.cumsum(rng.normal(0.0, sigma_s, SESSION_SECONDS))
        mid = np.round(np.exp(log_mid), 3)
        quotes.append(pd.DataFrame({
            "symbol": row.symbol, "ts": ts,
            "bid": np.round(mid - row.half_spread, 4),
            "ask": np.round(mid + row.half_spread, 4),
        }))
        size = rng.poisson(row.daily_volume * shape)
        side = rng.choice([-1.0, 0.0, 1.0], size=SESSION_SECONDS, p=[0.45, 0.10, 0.45])
        keep = size > 0
        trades.append(pd.DataFrame({
            "symbol": row.symbol, "ts": ts[keep],
            "price": np.round(mid[keep] + side[keep] * row.half_spread, 4),
            "size": size[keep],
        }))
    return pd.concat(quotes, ignore_index=True), pd.concat(trades, ignore_index=True)


def simulate_orders(cfg: SimConfig, quotes: pd.DataFrame, trades: pd.DataFrame,
                    rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Parent orders from three clients, each worked as many child fills."""
    mids = {s: ((g["bid"] + g["ask"]) / 2).to_numpy() for s, g in quotes.groupby("symbol", sort=False)}
    vol = {s: np.bincount(g["ts"] - OPEN_TS, weights=g["size"], minlength=SESSION_SECONDS)
           for s, g in trades.groupby("symbol", sort=False)}
    meta = SYMBOLS.set_index("symbol")

    orders, fills = [], []
    fill_id = 0
    for order_id in range(1, cfg.n_orders + 1):
        sym = rng.choice(SYMBOLS["symbol"])
        side = int(rng.choice([1, -1]))
        strategy = str(rng.choice(STRATEGIES))
        client = str(rng.choice(CLIENTS))
        adv = int(meta.loc[sym, "daily_volume"])
        pct_adv = float(np.exp(rng.uniform(np.log(0.001), np.log(0.05))))
        qty = max(100, int(round(adv * pct_adv / 100.0)) * 100)

        # how long the order takes at its target participation rate
        cum = np.cumsum(vol[sym])
        latest_start = SESSION_SECONDS - LAST_FILL_GAP - 600
        start = int(rng.integers(0, latest_start))
        need = cum[start] + qty / PARTICIPATION[strategy]
        end = int(min(np.searchsorted(cum, need), SESSION_SECONDS - LAST_FILL_GAP))
        end = max(end, start + 30)

        mid = mids[sym]
        half = float(meta.loc[sym, "half_spread"])
        impact = cfg.impact_coef * cfg.daily_vol * np.sqrt(qty / adv)

        n_children = int(min(qty // 100, max(4, qty // 500)))
        sizes = np.diff(np.round(np.linspace(0, qty // 100, n_children + 1))).astype(int) * 100
        sizes = sizes[sizes > 0]
        mix = LIQUIDITY_MIX[strategy]
        liq = rng.choice(list(mix), size=len(sizes), p=list(mix.values()))
        for q, kind in zip(sizes, liq):
            if kind == "midpoint":
                venue = "Midpoint M"
            else:
                venue = str(rng.choice(["Venue A", "Venue B"]))
            if kind == "passive" and venue == cfg.toxic_venue:
                cand = rng.integers(start, end + 1, size=cfg.toxic_candidates)
                h = cfg.toxic_horizon
                move = side * (mid[cand + h] - mid[cand])
                t = int(cand[np.argmin(move)])          # filled just before an adverse move
            else:
                t = int(rng.integers(start, end + 1))
            m = mid[t]
            if kind == "aggressive":
                price = m + side * (half + m * impact)
            elif kind == "passive":
                price = m - side * half
            else:
                price = m
            fill_id += 1
            fills.append((fill_id, order_id, OPEN_TS + t, venue, kind, round(float(price), 4), int(q)))

        orders.append((order_id, client, sym, side, strategy, OPEN_TS + start, OPEN_TS + end,
                       int(sizes.sum())))

    orders_df = pd.DataFrame(orders, columns=["order_id", "client", "symbol", "side", "strategy",
                                              "start_ts", "end_ts", "qty"])
    fills_df = pd.DataFrame(fills, columns=["fill_id", "order_id", "ts", "venue", "liquidity",
                                            "price", "qty"])
    return orders_df, fills_df


def simulate(cfg: SimConfig = SimConfig()) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(cfg.seed)
    quotes, trades = simulate_market(cfg, rng)
    orders, fills = simulate_orders(cfg, quotes, trades, rng)
    return {"quotes": quotes, "market_trades": trades, "parent_orders": orders, "fills": fills}
