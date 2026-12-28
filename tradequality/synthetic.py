"""Made-up trade and quote ticks for one day, for a demo that can be published.

Nothing here comes from a market. The symbols are fake, prices are a random
walk, and spreads are set wider near the open and close, so any time-of-day
pattern in the results is put there by this file.
"""
import numpy as np
import pandas as pd

from tradequality.kdbstore import save_day

DAY = "2026-01-05"
# symbol: (starting price, usual spread in dollars)
SYMBOLS = {"DEMOA": (50.0, 0.02), "DEMOB": (120.0, 0.04), "DEMOC": (300.0, 0.12)}
SECONDS = int(6.5 * 3600)


def ticks(price, spread, rng, day=DAY):
    """(trades, quotes) for one session, one of each per second."""
    open_time = pd.Timestamp(f"{day} 09:30", tz="America/New_York").tz_convert("UTC")
    time = pd.date_range(open_time, periods=SECONDS, freq="s")
    x = np.linspace(0, 1, SECONDS)
    wide = 1 + 3 * np.exp(-x / 0.05) + np.exp(-(1 - x) / 0.05)
    mid = price * np.exp(np.cumsum(rng.normal(0, 0.00004, SECONDS) * np.sqrt(wide)))
    half = np.maximum(1, np.round(spread * wide * 50)) / 100   # whole cents
    bid = np.round(mid - half, 2)
    ask = np.round(bid + 2 * half, 2)
    quotes = pd.DataFrame({"time": time, "bid": bid, "ask": ask,
                           "bsize": rng.integers(1, 20, SECONDS),
                           "asize": rng.integers(1, 20, SECONDS)})
    trades = pd.DataFrame({"time": time, "price": np.where(rng.random(SECONDS) < 0.5, bid, ask),
                           "size": rng.integers(1, 500, SECONDS), "exch": "DEMO", "cond": ""})
    return trades, quotes


def make(db, symbols=SYMBOLS, seed=1, day=DAY):
    """Write one synthetic day into the database at `db`."""
    rng = np.random.default_rng(seed)
    for sym, (price, spread) in symbols.items():
        trades, quotes = ticks(price, spread, rng, day)
        save_day(db, day, sym, trades)
        save_day(db, day, sym, quotes, "quote")
