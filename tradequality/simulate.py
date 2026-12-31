"""Run each order two ways on saved quotes: one immediate trade, and a TWAP.
The orders and fills are simulated. The fill rules are in .tca.sim (tca.q).
"""
import pandas as pd

from tradequality import tca


def run(day, arrival, orders, slices=10, every="1min"):
    """One row per order and strategy. orders: (sym, side, qty) tuples.
    Call tca.open_db first."""
    rows = []
    for orderid, (sym, side, qty) in enumerate(orders, 1):
        o = pd.DataFrame([{"orderid": orderid, "sym": sym, "side": side,
                           "qty": qty, "arrival": arrival}])
        t, qt = tca.trades(day, sym), tca.quotes(day, sym)
        if len(t) == 0 or len(qt) == 0:
            raise SystemExit(f"{sym} {day}: needs both trades and quotes saved")
        for strategy, n in (("immediate", 1), ("TWAP", slices)):
            fills = tca.simulate(o, qt, n, every)
            r = tca.score(o, fills, t, qt).iloc[0]
            rows.append({"sym": sym, "side": side, "qty": qty, "strategy": strategy,
                         "filled": int(fills["size"].sum()),
                         **{c: r[c] for c in ("arrpx", "avgpx", "vwap", "slipbps", "vwapbps", "cost")}})
    return pd.DataFrame(rows)
