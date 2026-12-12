"""Hand-checked examples: every number below can be worked out on paper."""
import numpy as np
import pandas as pd
import pytest

from tca import db, metrics as m


def tiny_tables():
    ts = np.arange(0, 200)
    bid = np.full(len(ts), 9.99)
    ask = np.full(len(ts), 10.01)
    bid[ts >= 40], ask[ts >= 40] = 10.04, 10.06          # mid moves from 10.00 to 10.05 at t=40
    quotes = pd.DataFrame({"symbol": "TEST", "ts": ts, "bid": bid, "ask": ask})
    tape = pd.DataFrame({"symbol": "TEST", "ts": [5, 10, 20, 150],
                         "price": [10.00, 10.02, 10.04, 11.00], "size": [100, 300, 100, 999]})
    orders = pd.DataFrame({
        "order_id": [1, 2], "client": ["C", "C"], "symbol": ["TEST", "TEST"], "side": [1, -1],
        "strategy": ["Aggressive", "Passive"], "start_ts": [5, 0], "end_ts": [20, 20], "qty": [400, 200],
    })
    fills = pd.DataFrame({
        "fill_id": [1, 2, 3, 4], "order_id": [1, 1, 2, 2], "ts": [6, 10, 3, 8],
        "venue": ["Venue A", "Venue A", "Venue B", "Midpoint M"],
        "liquidity": ["aggressive", "aggressive", "passive", "midpoint"],
        "price": [10.01, 10.03, 10.01, 10.00], "qty": [100, 300, 100, 100],
    })
    return {"quotes": quotes, "market_trades": tape, "parent_orders": orders, "fills": fills}


def sql_results(t):
    con = db.connect()
    db.load(con, t)
    return db.fill_metrics(con), db.order_metrics(con)


@pytest.fixture(params=["sql", "pandas"])
def results(request):
    t = tiny_tables()
    if request.param == "sql":
        return sql_results(t)
    return m.fill_metrics_pandas(t), m.order_metrics_pandas(t)


def test_effective_spread(results):
    fills, _ = results
    es = fills.set_index("fill_id")["eff_spread_bps"]
    assert es[1] == pytest.approx(20.0)                 # buy at the ask: paid the full spread
    assert es[2] == pytest.approx(60.0)                 # buy 2 cents above the ask
    assert es[3] == pytest.approx(-20.0)                # sell at the ask: earned the spread
    assert es[4] == pytest.approx(0.0)                  # midpoint fill


def test_markouts_use_the_mid_after_the_fill(results):
    fills, _ = results
    f = fills.set_index("fill_id")
    # fill 1: buy at 10.01 at t=6; mid at t=36 is still 10.00, at t=66 it is 10.05
    assert f.loc[1, "markout_30s_bps"] == pytest.approx((10.00 - 10.01) / 10.01 * 1e4)
    assert f.loc[1, "markout_60s_bps"] == pytest.approx((10.05 - 10.01) / 10.01 * 1e4)
    # fill 3: sell at 10.01 at t=3; the price rising to 10.05 is bad for a seller
    assert f.loc[3, "markout_60s_bps"] == pytest.approx(-(10.05 - 10.01) / 10.01 * 1e4)


def test_shortfall_and_vwap(results):
    _, orders = results
    o = orders.set_index("order_id")
    # buy: (100 x 10.01 + 300 x 10.03) / 400 = 10.025 against an arrival mid of 10.00
    assert o.loc[1, "shortfall_bps"] == pytest.approx(25.0)
    # interval VWAP over t = 5..20 inclusive: (100 x 10.00 + 300 x 10.02 + 100 x 10.04) / 500 = 10.02
    assert o.loc[1, "vwap_slippage_bps"] == pytest.approx((10.025 - 10.02) / 10.02 * 1e4)
    assert o.loc[1, "participation"] == pytest.approx(400 / 500)
    # sell: average 10.005 against arrival 10.00 -> received more, so a negative cost
    assert o.loc[2, "shortfall_bps"] == pytest.approx(-5.0)


def test_pct_adv_uses_the_days_volume(results):
    _, orders = results
    assert orders.set_index("order_id").loc[1, "pct_adv"] == pytest.approx(100 * 400 / 1499)


def test_database_rejects_bad_rows():
    t = tiny_tables()
    t["parent_orders"].loc[0, "side"] = 2
    with pytest.raises(Exception):
        db.load(db.connect(), t)


def test_welch_t_sign_and_size():
    a = pd.Series([1.0, 2.0, 3.0, 4.0])
    assert m.welch_t(a + 10, a) > 5
    assert m.welch_t(a, a) == pytest.approx(0.0)
