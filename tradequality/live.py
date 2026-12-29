"""Replay a saved window through a tickerplant into an RDB, over and over.

    python -m tradequality.live              # the saved ticks behind orders.json
    python -m tradequality.live --synthetic  # made-up ticks, safe to show

Starts tp.q and rdb.q as q processes on this machine and stops them on exit.
The positions are the SIMULATED TWAP fills of orders.json. All of them are loaded
at the start of each loop, so early in a loop the P&L counts shares that are not
bought until later on the replay clock.
"""
import argparse
import contextlib
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pandas as pd
import pykx as kx

from tradequality import tca
from tradequality.api import ORDERS, load_orders, make_synthetic, new_york_day

HERE = Path(__file__).resolve().parent
TPLOG = HERE.parent / "tplog"
Q = Path.home() / ".kx" / "bin" / "q"


def _listening(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _wait(port, process):
    for _ in range(100):
        if process.poll() is not None:
            break
        if _listening(port):
            return
        time.sleep(0.1)
    raise SystemExit(f"q did not start on port {port}")


@contextlib.contextmanager
def servers(q=Q, tp_port=5010, rdb_port=5011, logdir=TPLOG):
    """Run the tickerplant and the RDB while the block runs."""
    for port in (tp_port, rdb_port):
        if _listening(port):
            raise SystemExit(f"Port {port} is in use. Is a replay already running?")
    # importing pykx points these at its own q, which a separate q must not use
    env = {k: v for k, v in os.environ.items() if k not in ("QHOME", "QINIT")}
    processes = []
    try:
        for script, arg, port in (("tp.q", Path(logdir).resolve(), tp_port),
                                  ("rdb.q", tp_port, rdb_port)):
            # stdin is a pipe so that q never reads from the terminal
            processes.append(subprocess.Popen(
                [str(q), str(HERE / script), str(arg), "-q", "-p", f"127.0.0.1:{port}"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=env))
            _wait(port, processes[-1])
        yield
    finally:
        for p in reversed(processes):
            p.terminate()
            p.wait()


def _symbols(df, cols):
    """pandas strings as the objects that PyKX turns into q symbols."""
    return df.astype({c: object for c in cols})


def load(orders):
    """(ticks, fills, start, end) for the orders' day. Call tca.open_db first.

    The window runs from a minute before the first arrival to ten minutes after
    the last. ticks is {"trade": ..., "quote": ...}; times are UTC without a zone.
    """
    if any(o.side != "buy" for o in orders):
        raise SystemExit("The live side handles buys only")
    days = {new_york_day(o.arrival) for o in orders}
    if len(days) != 1:
        raise SystemExit("The orders must all be on one day")
    day = days.pop()
    arrivals = [pd.Timestamp(o.arrival).tz_convert("UTC").tz_localize(None) for o in orders]
    start = min(arrivals).floor("s") - pd.Timedelta("1min")
    end = max(arrivals).floor("s") + pd.Timedelta("10min")

    ticks, fills, seen = {"trade": [], "quote": []}, [], set()
    for o in orders:
        sym = o.symbol.upper()
        t, qt = tca.trades(day, sym), tca.quotes(day, sym)
        if len(t) == 0 or len(qt) == 0:
            raise SystemExit(f"{sym} {day}: needs both trades and quotes saved")
        order = pd.DataFrame([{"orderid": o.orderid, "sym": sym, "side": o.side,
                               "qty": o.qty, "arrival": o.arrival}])
        f = tca.simulate(order, qt, 10, "1min")
        if f["size"].sum() != o.qty:
            raise SystemExit(f"{sym}: not fully filled from the saved quotes")
        fills.append(f.assign(sym=sym, side=o.side))
        if sym not in seen:
            seen.add(sym)
            for name, table in (("trade", t), ("quote", qt)):
                ticks[name].append(table.pd().drop(columns="date"))

    for name, frames in ticks.items():
        df = pd.concat(frames, ignore_index=True)
        df = df[(df["time"] >= start) & (df["time"] < end)].sort_values("time", kind="stable")
        ticks[name] = _symbols(df, ["sym"] + (["exch", "cond"] if name == "trade" else []))
    fills = _symbols(pd.concat(fills, ignore_index=True), ["sym", "side"])
    return ticks, fills[["sym", "time", "side", "price", "size"]], start, end


def replay(tp, ticks, fills, start, end, synthetic=False, speed=1.0, watch=None):
    """One loop: clear, publish the fills, then the ticks second by second.

    tp is an open connection to the tickerplant; speed 60 plays a minute a second.
    watch, if given, is called with each second once its ticks are published.
    """
    tp("reset", kx.BooleanAtom(synthetic))
    tp("upd", kx.SymbolAtom("fill"), kx.toq(fills.reset_index(drop=True)))
    # a row index other than 0, 1, 2... would make PyKX send a keyed table
    seconds = {name: {s: g.reset_index(drop=True) for s, g in df.groupby(df["time"].dt.floor("s"))}
               for name, df in ticks.items()}
    due = time.monotonic()
    for second in pd.date_range(start, end, freq="s", inclusive="left"):
        for name, groups in seconds.items():
            if second in groups:
                tp("upd", kx.SymbolAtom(name), kx.toq(groups[second]))
        tp("beat", kx.TimestampAtom(second.to_pydatetime()))
        if watch:
            watch(second)
        due += 1 / speed
        time.sleep(max(0, due - time.monotonic()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="db")
    ap.add_argument("--orders", default=ORDERS, help="JSON list of simulated orders")
    ap.add_argument("--synthetic", action="store_true", help="replay made-up ticks")
    ap.add_argument("--speed", type=float, default=1, help="replay seconds per second")
    ap.add_argument("--q", default=Q, help="the q executable")
    ap.add_argument("--tp-port", type=int, default=5010)
    ap.add_argument("--rdb-port", type=int, default=5011)
    a = ap.parse_args()
    if a.speed <= 0:
        ap.error("--speed must be positive")

    orders = load_orders(a.orders)
    q, db = Path(a.q).expanduser().resolve(), Path(a.db).expanduser().resolve()
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        # q moves into the database it loads; chdir brings this process back
        if a.synthetic:
            db = Path(tmp).resolve() / "db"
            make_synthetic(db, orders)
        tca.open_db(db)
        ticks, fills, start, end = load(orders)

    # without this, being killed would skip the cleanup and leave q running
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit())

    with servers(q, a.tp_port, a.rdb_port), \
            kx.SyncQConnection(host="127.0.0.1", port=a.tp_port) as tp:
        print(f"Replaying {start} to {end} UTC at {a.speed:g}x with SIMULATED fills. "
              "Ctrl-C stops.")
        with contextlib.suppress(KeyboardInterrupt):
            while True:
                replay(tp, ticks, fills, start, end, a.synthetic, a.speed)


if __name__ == "__main__":
    main()
