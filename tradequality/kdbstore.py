"""Save trade ticks into a date-partitioned KDB-X database (no IB needed)."""
from contextlib import chdir
from pathlib import Path

import pandas as pd
import pykx as kx

# Loads the db, keeps other syms already saved for the date, replaces this
# sym's rows, and writes the partition parted by sym. Kept rows are turned back
# into plain symbols first, so new symbols can be joined to them.
_Q_SAVE = r"""
{[db;d;new]
  system "l ",db;
  old:$[count key .Q.par[hsym `$db;d;`trade];
        update sym:value sym,exch:value exch,cond:value cond from
          delete date from select from trade where date=d, not sym in exec distinct sym from new;
        0#new];
  trade::`sym`time xasc old,new;
  .Q.dpft[hsym `$db;d;`sym;`trade];
  count new}
"""


def save_day(db, day, sym, df):
    """Write one trading day of ticks for one symbol into partition `day`.

    df columns: time (UTC datetime), price, size, exch, cond.
    Re-running the same sym/day replaces that sym's rows.
    """
    db = Path(db).resolve()
    db.mkdir(parents=True, exist_ok=True)

    new = pd.DataFrame({
        "sym": sym,
        "time": pd.to_datetime(df["time"]).dt.tz_localize(None).astype("datetime64[ns]"),
        "price": df["price"].astype("float64"),
        "size": df["size"].astype("int64"),
        "exch": df["exch"].astype(str),
        "cond": df["cond"].astype(str),
    })
    # string columns arrive in q as symbols already
    # "l db" in q moves the whole process into the db; move back afterwards, or the
    # next relative path ("db" again) resolves inside it
    with chdir(Path.cwd()):
        n = kx.q(_Q_SAVE)(kx.CharVector(str(db)), kx.DateAtom(pd.Timestamp(day).date()), kx.toq(new))
    return int(n)
