"""Save ticks into a date-partitioned KDB-X database (no IB needed)."""
from pathlib import Path

import pandas as pd
import pykx as kx

# Column types of each table, after sym and time.
_COLS = {
    "trade": {"price": "float64", "size": "int64", "exch": str, "cond": str},
    "quote": {"bid": "float64", "ask": "float64", "bsize": "int64", "asize": "int64"},
}

# Reads the day already on disk, drops this sym's rows inside the new rows' time
# span, adds the new rows and rewrites the partition parted by sym. Kept rows are
# turned back into plain symbols first, so new symbols can be joined to them.
# Then every date gets an empty copy of any table it lacks, or queries across
# dates fail. It reads with get rather than \l, which would change directory.
_Q_SAVE = r"""
{[db;d;tbl;new]
  h:hsym `$db;
  if[count key f:` sv h,`sym; sym::get f];
  old:0#new;
  if[count key p:.Q.par[h;d;tbl];
    old:get ` sv p,`;
    old:old til count old;  / copy off disk before changing it
    old:@[old;exec c from meta old where t="s";value each];
    old:select from old where not (sym in distinct new`sym) &
      time within (min new`time;max new`time)];
  tbl set `sym`time xasc old,new;
  .Q.dpft[h;d;`sym;tbl];

  empty:`trade`quote!(
    ([]sym:`symbol$();time:`timestamp$();price:`float$();size:`long$();
      exch:`symbol$();cond:`symbol$());
    ([]sym:`symbol$();time:`timestamp$();bid:`float$();ask:`float$();
      bsize:`long$();asize:`long$()));
  dates:"D"$string key h;
  {[h;empty;d]
    {[h;d;n;e]
      if[not count key .Q.par[h;d;n]; n set e; .Q.dpft[h;d;`sym;n]]
      }[h;d]'[key empty;value empty]
    }[h;empty] each dates where not null dates;
  count new}
"""


def save_day(db, day, sym, df, table="trade"):
    """Write ticks for one symbol into table `table` of partition `day`.

    df columns: time (UTC datetime) plus price, size, exch, cond for trades, or
    bid, ask, bsize, asize for quotes.

    Saved rows of this sym between the first and last new time are replaced;
    rows outside that span are kept. So df must hold every tick in its span, as
    one pulled window does.
    """
    if len(df) == 0:
        return 0
    db = Path(db).resolve()
    db.mkdir(parents=True, exist_ok=True)

    new = pd.DataFrame({
        "sym": sym,
        "time": pd.to_datetime(df["time"]).dt.tz_localize(None).astype("datetime64[ns]"),
        **{c: df[c].astype(kind) for c, kind in _COLS[table].items()},
    })
    # string columns arrive in q as symbols already
    n = kx.q(_Q_SAVE)(kx.CharVector(str(db)), kx.DateAtom(pd.Timestamp(day).date()),
                      kx.SymbolAtom(table), kx.toq(new))
    return int(n)
