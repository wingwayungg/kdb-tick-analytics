"""Run each order two ways on saved quotes: one immediate trade, and a TWAP.
The orders and fills are simulated; only the market data is real.

    python -m tradequality.simulate 2026-12-23 12:30 AAPL:buy:150 NVDA:sell:40

The time is New York time. The fill rules are in .tca.sim (tca.q).
"""
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from tradequality import tca

ET = ZoneInfo("America/New_York")


def order_arg(s):
    sym, side, qty = s.split(":")
    if side not in ("buy", "sell") or int(qty) <= 0:
        raise ValueError(s)
    return sym.upper(), side, int(qty)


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("day", help="New York trading date, YYYY-MM-DD")
    ap.add_argument("time", help="order arrival, New York time, HH:MM")
    ap.add_argument("orders", nargs="+", type=order_arg, help="SYM:buy|sell:QTY")
    ap.add_argument("--slices", type=int, default=10, help="number of TWAP slices")
    ap.add_argument("--minutes", type=float, default=1, help="minutes between slices")
    ap.add_argument("--db", default="db")
    a = ap.parse_args()

    local = datetime.fromisoformat(f"{a.day}T{a.time}").replace(tzinfo=ET)
    tca.open_db(a.db)
    r = run(a.day, pd.Timestamp(local), a.orders, a.slices, pd.Timedelta(minutes=a.minutes))

    print(f"SIMULATED orders, {a.day} {a.time} New York. TWAP: {a.slices} slices, "
          f"{a.minutes:g} min apart.")
    print(r.drop(columns="vwap").to_string(index=False, na_rep="-", formatters={
        "arrpx": "{:.3f}".format, "avgpx": "{:.3f}".format, "slipbps": "{:+.2f}".format,
        "vwapbps": "{:+.2f}".format, "cost": "{:+.2f}".format}))
    print("Positive slippage and cost are worse than the arrival price; vwapbps is against "
          "market VWAP.\nBuys fill at the ask, sells at the bid. Market impact is ignored, "
          "so real costs would be higher.")
    short = r[r["filled"] < r["qty"]]
    if len(short):
        print(f"WARNING: {len(short)} result(s) not fully filled: no quote within 60s of a slice.")


if __name__ == "__main__":
    main()
