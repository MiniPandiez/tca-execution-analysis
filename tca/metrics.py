"""Pandas versions of the TCA numbers, group summaries, and plain-language findings.

The pandas functions repeat the SQL calculations in a different way. The tests
check that both give the same answer, which catches mistakes in either one.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SIZE_BUCKETS = [0.0, 0.5, 1.0, 2.0, 100.0]
SIZE_LABELS = ["< 0.5% ADV", "0.5-1% ADV", "1-2% ADV", "2-5% ADV"]


# ---------- reference calculations (no SQL) ----------

def _mid_lookup(quotes: pd.DataFrame) -> pd.Series:
    return ((quotes["bid"] + quotes["ask"]) / 2).set_axis(pd.MultiIndex.from_frame(quotes[["symbol", "ts"]]))


def fill_metrics_pandas(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    mid = _mid_lookup(t["quotes"])
    f = t["fills"].merge(t["parent_orders"][["order_id", "symbol", "side"]], on="order_id")
    at = lambda lag: mid.reindex(pd.MultiIndex.from_arrays([f["symbol"], f["ts"] + lag])).to_numpy()
    m0 = at(0)
    out = f[["fill_id", "order_id", "venue", "liquidity", "price", "qty"]].copy()
    out["mid"] = m0
    out["eff_spread_bps"] = 2 * f["side"] * (f["price"] - m0) / m0 * 1e4
    for h in (5, 30, 60):
        out[f"markout_{h}s_bps"] = f["side"] * (at(h) - f["price"]) / f["price"] * 1e4
    return out.sort_values("fill_id").reset_index(drop=True)


def order_metrics_pandas(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    o, f, tape = t["parent_orders"], t["fills"], t["market_trades"]
    mid = _mid_lookup(t["quotes"])
    g = f.assign(notional=f["price"] * f["qty"]).groupby("order_id")[["notional", "qty"]].sum()
    avg_price = (g["notional"] / g["qty"]).reindex(o["order_id"]).to_numpy()
    day_vol = tape.groupby("symbol")["size"].sum()
    vwap, mvol = [], []
    for sym, grp in o.groupby("symbol", sort=False):
        tp = tape[tape["symbol"] == sym]
        ts, px, sz = tp["ts"].to_numpy(), tp["price"].to_numpy(), tp["size"].to_numpy()
        cum_n = np.concatenate([[0.0], np.cumsum(px * sz)])
        cum_v = np.concatenate([[0], np.cumsum(sz)])
        lo = np.searchsorted(ts, grp["start_ts"].to_numpy(), side="left")
        hi = np.searchsorted(ts, grp["end_ts"].to_numpy(), side="right")
        v = cum_v[hi] - cum_v[lo]
        vwap.append(pd.Series((cum_n[hi] - cum_n[lo]) / v, index=grp.index))
        mvol.append(pd.Series(v, index=grp.index))
    interval_vwap = pd.concat(vwap).reindex(o.index).to_numpy()
    market_volume = pd.concat(mvol).reindex(o.index).to_numpy()
    arrival = mid.reindex(pd.MultiIndex.from_frame(o[["symbol", "start_ts"]])).to_numpy()
    out = o[["order_id", "side", "qty"]].copy()
    out["pct_adv"] = 100.0 * o["qty"].to_numpy() / day_vol.reindex(o["symbol"]).to_numpy()
    out["arrival_mid"] = arrival
    out["avg_price"] = avg_price
    out["interval_vwap"] = interval_vwap
    out["participation"] = g["qty"].reindex(o["order_id"]).to_numpy() / market_volume
    out["shortfall_bps"] = o["side"] * (avg_price - arrival) / arrival * 1e4
    out["vwap_slippage_bps"] = o["side"] * (avg_price - interval_vwap) / interval_vwap * 1e4
    return out


# ---------- summaries ----------

def _weighted(df: pd.DataFrame, cols: list[str], weight: str) -> pd.Series:
    w = df[weight]
    return pd.Series({c: float(np.average(df[c], weights=w)) for c in cols})


def summarize_fills(fills: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Share-weighted averages of spread and markouts for each group."""
    cols = ["eff_spread_bps", "markout_5s_bps", "markout_30s_bps", "markout_60s_bps"]
    rows = []
    for key, g in fills.groupby(by, sort=True):
        key = key if isinstance(key, tuple) else (key,)
        r = dict(zip(by, key))
        r.update({"fills": len(g), "shares": int(g["qty"].sum())})
        r.update(_weighted(g, cols, "qty").round(2).to_dict())
        rows.append(r)
    return pd.DataFrame(rows)


def add_size_bucket(orders: pd.DataFrame) -> pd.DataFrame:
    out = orders.copy()
    out["size_bucket"] = pd.cut(out["pct_adv"], SIZE_BUCKETS, labels=SIZE_LABELS, right=False)
    return out


def summarize_orders(orders: pd.DataFrame, by: str) -> pd.DataFrame:
    """Notional-weighted shortfall and VWAP slippage, with a standard error for the shortfall."""
    o = orders.assign(notional=orders["avg_price"] * orders["qty"])
    rows = []
    for key, g in o.groupby(by, sort=True, observed=True):
        se = g["shortfall_bps"].std(ddof=1) / np.sqrt(len(g)) if len(g) > 1 else np.nan
        rows.append({
            by: key, "orders": len(g), "notional_cad": int(round(float(g["notional"].sum()))),
            "shortfall_bps": round(float(np.average(g["shortfall_bps"], weights=g["notional"])), 2),
            "shortfall_se_bps": round(float(se), 2),
            "vwap_slippage_bps": round(float(np.average(g["vwap_slippage_bps"], weights=g["notional"])), 2),
            "median_participation": round(float(g["participation"].median()), 3),
        })
    return pd.DataFrame(rows)


def welch_t(a: pd.Series, b: pd.Series) -> float:
    """Welch's t statistic for the difference in means of two samples."""
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    return float((a.mean() - b.mean()) / np.sqrt(va + vb))


# ---------- findings ----------

def findings(fills: pd.DataFrame, orders: pd.DataFrame) -> list[str]:
    out = []
    by_liq = summarize_fills(fills, ["liquidity"]).set_index("liquidity")
    out.append(
        "Spread cost by fill type: aggressive fills paid {a:+.1f} bps, passive fills earned {p:+.1f} bps "
        "and midpoint fills cost {m:+.1f} bps (effective spread, share-weighted).".format(
            a=by_liq.loc["aggressive", "eff_spread_bps"], p=by_liq.loc["passive", "eff_spread_bps"],
            m=by_liq.loc["midpoint", "eff_spread_bps"]))

    # Fills from the same order are not independent, so test on one average per order and venue.
    passive = fills[fills["liquidity"] == "passive"]
    per_order = passive.groupby(["venue", "order_id"])["markout_30s_bps"].mean()
    a, b = per_order.loc["Venue A"], per_order.loc["Venue B"]
    t = welch_t(b, a)
    out.append(
        f"Adverse selection: 30-second markouts on passive fills averaged {b.mean():+.1f} bps on Venue B "
        f"versus {a.mean():+.1f} bps on Venue A (Welch t = {t:.1f} across {len(b)} and {len(a)} orders). "
        "Passive fills on Venue B tend to happen just before the price moves against the client, "
        "which cancels much of the spread they appear to save.")

    agg = aggressive_by_size(fills, orders)
    small, large = agg.iloc[0], agg.iloc[-1]
    out.append(
        f"Size: aggressive fills cost {small['eff_spread_bps']:+.1f} bps for orders under 0.5% of daily "
        f"volume and {large['eff_spread_bps']:+.1f} bps for orders of 2-5%, so market impact grows with "
        "order size. Shortfall per order is noisier, because prices also drift while an order works.")

    strat = summarize_orders(orders, "strategy").set_index("strategy")
    out.append(
        "Strategy: shortfall was {ag:+.1f} bps for Aggressive, {ba:+.1f} bps for Balanced and "
        "{pa:+.1f} bps for Passive orders; against interval VWAP the gap was {vag:+.1f}, {vba:+.1f} "
        "and {vpa:+.1f} bps.".format(
            ag=strat.loc["Aggressive", "shortfall_bps"], ba=strat.loc["Balanced", "shortfall_bps"],
            pa=strat.loc["Passive", "shortfall_bps"], vag=strat.loc["Aggressive", "vwap_slippage_bps"],
            vba=strat.loc["Balanced", "vwap_slippage_bps"], vpa=strat.loc["Passive", "vwap_slippage_bps"]))

    by_client = summarize_orders(orders, "client").set_index("client")
    share = orders.assign(aggr=orders["strategy"] == "Aggressive").groupby("client")["aggr"].mean()
    worst = by_client["shortfall_bps"].idxmax()
    out.append(
        f"Clients: {worst} had the highest shortfall ({by_client.loc[worst, 'shortfall_bps']:+.1f} bps, "
        f"standard error {by_client.loc[worst, 'shortfall_se_bps']:.1f}). {share[worst]:.0%} of its orders "
        f"used the Aggressive strategy, versus {share.drop(worst).mean():.0%} for the other clients, which "
        "explains only part of the gap; order timing and symbol mix are the next things to check.")
    return out


def aggressive_by_size(fills: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    """Effective spread of aggressive fills, grouped by the parent order's size bucket."""
    sized = add_size_bucket(orders)[["order_id", "size_bucket"]]
    f = fills[fills["liquidity"] == "aggressive"].merge(sized, on="order_id")
    rows = []
    for key, g in f.groupby("size_bucket", sort=True, observed=True):
        rows.append({"size_bucket": str(key), "fills": len(g),
                     "eff_spread_bps": round(float(np.average(g["eff_spread_bps"], weights=g["qty"])), 2)})
    return pd.DataFrame(rows)


def recommendations() -> list[str]:
    return [
        "Send passive child orders to Venue A or the midpoint book rather than Venue B, "
        "then re-run this review to confirm that 30-second markouts improve.",
        "For orders above 2% of daily volume, use a lower participation rate or a longer schedule, "
        "since the impact cost of crossing the spread grows with order size.",
        "Report results against both arrival price and interval VWAP: a strategy can beat VWAP "
        "while still costing more than the price when the order arrived.",
    ]
