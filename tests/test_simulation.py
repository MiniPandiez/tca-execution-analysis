"""Checks on the synthetic day: the data is valid, SQL and pandas agree, and the
analysis recovers the costs that were planted (and finds none when none are planted)."""
import numpy as np
import pytest

from tca import db, metrics as m
from tca.simulate import OPEN_TS, SESSION_SECONDS, SimConfig, simulate


def run(cfg):
    t = simulate(cfg)
    con = db.connect()
    db.load(con, t)
    return t, db.fill_metrics(con), db.order_metrics(con)


@pytest.fixture(scope="module", params=[7, 11])
def day(request):
    return run(SimConfig(seed=request.param))


def test_orders_are_fully_filled_inside_their_window(day):
    t, _, _ = day
    f = t["fills"].merge(t["parent_orders"], on="order_id", suffixes=("", "_order"))
    assert (f["ts"] >= f["start_ts"]).all() and (f["ts"] <= f["end_ts"]).all()
    filled = t["fills"].groupby("order_id")["qty"].sum()
    assert (filled == t["parent_orders"].set_index("order_id")["qty"]).all()
    assert (t["fills"]["ts"] + 60 < OPEN_TS + SESSION_SECONDS).all()   # markouts stay in session


def test_sql_and_pandas_agree(day):
    t, fills, orders = day
    fp, op = m.fill_metrics_pandas(t), m.order_metrics_pandas(t)
    for col in ["eff_spread_bps", "markout_5s_bps", "markout_30s_bps", "markout_60s_bps"]:
        np.testing.assert_allclose(fills[col], fp[col], atol=1e-8)
    for col in ["pct_adv", "shortfall_bps", "vwap_slippage_bps", "participation"]:
        np.testing.assert_allclose(orders[col], op[col], atol=1e-6)


def test_spread_cost_by_fill_type(day):
    _, fills, _ = day
    s = m.summarize_fills(fills, ["liquidity"]).set_index("liquidity")["eff_spread_bps"]
    assert s["aggressive"] > 5 and s["passive"] < -1 and abs(s["midpoint"]) < 0.01


def test_finds_planted_adverse_selection(day):
    _, fills, _ = day
    p = fills[fills["liquidity"] == "passive"].groupby("venue")["markout_30s_bps"].mean()
    assert p["Venue A"] - p["Venue B"] > 3.0


def test_no_adverse_selection_when_none_is_planted():
    _, fills, _ = run(SimConfig(seed=7, toxic_candidates=1))
    p = fills[fills["liquidity"] == "passive"].groupby("venue")["markout_30s_bps"].mean()
    assert abs(p["Venue A"] - p["Venue B"]) < 1.5


def test_impact_grows_with_order_size(day):
    _, fills, orders = day
    cost = m.aggressive_by_size(fills, orders)["eff_spread_bps"].to_numpy()
    assert len(cost) == 4 and np.all(np.diff(cost) > 0)


def test_findings_mention_every_topic(day):
    _, fills, orders = day
    text = " ".join(m.findings(fills, orders))
    for word in ["Spread cost", "Adverse selection", "Size", "Strategy", "Clients"]:
        assert word in text
