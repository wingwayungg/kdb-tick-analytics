"""Python access to the q functions in tca.q (runs q in-process through PyKX)."""
from pathlib import Path

import pandas as pd
import pykx as kx

_TCA_Q = Path(__file__).with_name("tca.q").resolve()
_SYMBOL_COLS = {"sym", "side", "cond", "exch", "strategy"}
_TIME_COLS = {"time", "arrival"}
_loaded = False


def _q(name):
    global _loaded
    if not _loaded:
        kx.q('{system "l ",x}', kx.CharVector(str(_TCA_Q)))
        _loaded = True
    return kx.q(name)


def _table(df, cols):
    """Pick the needed columns and give them the types tca.q expects."""
    out = {}
    for c in cols:
        s = df[c]
        if c in _TIME_COLS:
            s = pd.to_datetime(s)
            if s.dt.tz is not None:
                s = s.dt.tz_convert("UTC").dt.tz_localize(None)
            s = s.astype("datetime64[ns]")
        elif c in _SYMBOL_COLS:
            s = s.astype(object)
        elif c in ("price", "bid", "ask", "arrpx", "cost", "vwap", "vwapbps"):
            s = s.astype("float64")
        else:
            s = s.astype("int64")
        out[c] = s.to_numpy()
    return kx.toq(pd.DataFrame(out))


def open_db(db):
    """Load the partitioned database. Note: q changes the working directory to it."""
    db = Path(db).expanduser().resolve()
    if not (db / "sym").exists():
        raise FileNotFoundError(f"No KDB-X database at {db}")
    kx.q('{system "l ",x}', kx.CharVector(str(db)))


def trades(day, sym):
    """One symbol-day of trades, as a q table. Call open_db first."""
    return _q(".tca.trades")(kx.DateAtom(pd.Timestamp(day).date()), kx.SymbolAtom(sym))


def quotes(day, sym):
    """One symbol-day of quotes; an empty table if none have been saved."""
    return _q(".tca.quotes")(kx.DateAtom(pd.Timestamp(day).date()), kx.SymbolAtom(sym))


def clean(t):
    """The trades that count towards the benchmark (excluded conditions removed)."""
    return _q(".tca.clean")(t)


def _ticks(t):
    if isinstance(t, pd.DataFrame):
        t = _table(t, ["sym", "time", "bid", "ask", "bsize", "asize"] if "bid" in t
                   else ["sym", "time", "price", "size", "cond"])
    return t


def check(t):
    """Data checks for one symbol-day of trades or quotes, as a dict; see .tca.check."""
    return _q(".tca.check")(_ticks(t)).pd().iloc[0].to_dict()


def gaps(t):
    """Start and end (UTC) of every gap in the ticks."""
    return _q(".tca.gaplist")(_ticks(t)).pd()


def symdays():
    """(date, sym) for everything in the open database."""
    r = _q(".tca.symdays")("::").pd()
    return list(zip(pd.to_datetime(r["date"]).dt.strftime("%Y-%m-%d"), r["sym"].astype(str)))


def compare(t):
    """VWAP and volume with and without the excluded sale conditions."""
    if isinstance(t, pd.DataFrame):
        t = _table(t, ["sym", "time", "price", "size", "cond"])
    return _q(".tca.compare")(t).py()


def simulate(orders, qt, slices=1, every="1min"):
    """Simulated fills (orderid, time, price, size); see .tca.sim in tca.q.

    slices=1 is one immediate trade; more slices is a TWAP.
    """
    if isinstance(qt, pd.DataFrame):
        qt = _table(qt, ["sym", "time", "bid", "ask"])
    o = _table(orders, ["orderid", "sym", "side", "qty", "arrival"])
    return _q(".tca.sim")(o, qt, kx.LongAtom(slices), kx.TimespanAtom(pd.Timedelta(every).to_pytimedelta())).pd()


def score(orders, fills, t, qt=None):
    """Slippage and VWAP comparison per order. See tca.q for the definitions.

    Times may be timezone-aware; times without a timezone are taken as UTC.
    """
    if isinstance(t, pd.DataFrame):
        t = _table(t, ["sym", "time", "price", "size", "cond"])
    if qt is None:
        qt = _q(".tca.noquotes")
    elif isinstance(qt, pd.DataFrame):
        qt = _table(qt, ["sym", "time", "bid", "ask"])
    o = _table(orders, ["orderid", "sym", "side", "qty", "arrival"])
    f = _table(fills, ["orderid", "time", "price", "size"])
    return _q(".tca.score")(o, f, t, qt).pd()


def summary(results):
    """Value-weighted totals per strategy over many orders; see .tca.summary."""
    r = _table(results, ["strategy", "filled", "arrpx", "cost", "vwap", "vwapbps"])
    return _q(".tca.summary")(r).pd()
