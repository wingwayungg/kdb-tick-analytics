"""One-off batch backfill of historical ticks from IB TWS / Gateway into the
date-partitioned KDB-X database in ./db. Open TWS, run this, close TWS.

    python -m tradequality.ib_backfill ANT --days 1 --start 09:30 --end 10:00
    python -m tradequality.ib_backfill AAPL MSFT --quotes --date 2026-12-23 --start 12:29 --end 12:40
"""
import argparse
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
from ibapi.client import EClient
from ibapi.contract import Contract
from ibapi.wrapper import EWrapper

from tradequality.kdbstore import save_day

ET = ZoneInfo("America/New_York")
PAGE = 1000  # IB returns at most 1000 ticks per request


class IB(EWrapper, EClient):
    def __init__(self):
        EClient.__init__(self, self)
        self.ready = threading.Event()
        self.done = threading.Event()
        self.ticks = []
        self.details = []
        self.err = None
        self.sent = deque()  # request timestamps, for pacing

    def nextValidId(self, orderId):
        self.ready.set()

    def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=""):
        if errorCode in (2104, 2106, 2107, 2108, 2158, 2119):  # data-farm status
            return
        print(f"  IB [{errorCode}] {errorString}")
        if reqId >= 0:
            self.err = (errorCode, errorString)
            self.done.set()

    def contractDetails(self, reqId, d):
        self.details.append(d)

    def contractDetailsEnd(self, reqId):
        self.done.set()

    def historicalTicksLast(self, reqId, ticks, done):
        self.ticks.extend(ticks)
        if done:
            self.done.set()

    def historicalTicksBidAsk(self, reqId, ticks, done):
        self.ticks.extend(ticks)
        if done:
            self.done.set()

    def request(self, fn, *args):
        self.done.clear()
        self.err = None
        fn(*args)
        if not self.done.wait(60):
            raise TimeoutError("no reply from IB in 60s")

    def pace(self, cost=1):
        """Stay under IB's ~60 historical requests / 10 min limit."""
        now = time.time()
        while self.sent and now - self.sent[0] > 600:
            self.sent.popleft()
        over = len(self.sent) + cost - 55
        if over > 0:
            wait = 600 - (now - self.sent[over - 1]) + 1
            print(f"  pacing: sleeping {wait:.0f}s")
            time.sleep(wait)
        time.sleep(0.4)
        self.sent.extend([time.time()] * cost)


def stock(symbol, exchange, currency, primary):
    c = Contract()
    c.symbol, c.secType, c.exchange, c.currency = symbol, "STK", exchange, currency
    if primary:
        c.primaryExchange = primary
    return c


def resolve(ib, c):
    ib.details.clear()
    ib.request(ib.reqContractDetails, 1, c)
    if not ib.details:
        raise SystemExit(f"IB found no contract for {c.symbol} ({ib.err})")
    if len(ib.details) > 1:
        for d in ib.details:
            print(f"  candidate: {d.contract.symbol} {d.contract.primaryExchange} "
                  f"{d.contract.currency} conId={d.contract.conId} {d.longName}")
        raise SystemExit(f"{c.symbol} is ambiguous: re-run with --primary-exch / --currency")
    d = ib.details[0]
    print(f"Resolved {c.symbol}: {d.longName} ({d.contract.primaryExchange}, "
          f"{d.contract.currency}, conId {d.contract.conId})")
    return d.contract


def utc_stamp(dt):
    return dt.astimezone(timezone.utc).strftime("%Y%m%d-%H:%M:%S")


def hm(s):
    h, m = s.split(":")
    return int(h), int(m)


def pull_day(ib, contract, day, extended, start_hm=None, end_hm=None, what="TRADES"):
    """TRADES or BID_ASK ticks for one ET trading day (or a sub-window), paged
    1000 at a time. For BID_ASK, updates that change only the size are left out."""
    open_t, close_t = ((4, 0), (20, 0)) if extended else ((9, 30), (16, 0))
    open_t, close_t = start_hm or open_t, end_hm or close_t
    start = datetime(day.year, day.month, day.day, *open_t, tzinfo=ET)
    end = datetime(day.year, day.month, day.day, *close_t, tzinfo=ET)
    end_s = int(end.timestamp())
    rows, req = [], 100
    cursor = int(start.timestamp())
    seen_at_cursor = 0  # ticks already kept whose time == cursor
    while cursor < end_s:
        ib.pace(2 if what == "BID_ASK" else 1)  # IB counts BID_ASK twice
        ib.ticks = []
        req += 1
        ib.request(ib.reqHistoricalTicks, req, contract,
                   utc_stamp(datetime.fromtimestamp(cursor, timezone.utc)), "",
                   PAGE, what, 0 if extended else 1, True, [])
        if ib.err:
            raise RuntimeError(f"{day}: IB error {ib.err}")
        page = [t for t in ib.ticks if t.time < end_s]
        # the page re-starts inside the second we stopped at: skip what we kept
        skip = seen_at_cursor
        fresh = []
        for t in page:
            if skip and t.time == cursor:
                skip -= 1
                continue
            fresh.append(t)
        rows += fresh
        # Stop once nothing is left or IB has passed the end. A short page alone
        # is not the end: IB can return fewer ticks than asked for.
        if not page or len(page) < len(ib.ticks):
            break
        last = page[-1].time
        if last == cursor and not fresh:
            if len(ib.ticks) >= PAGE:
                print(f"  warning: >{PAGE} ticks in one second at {last}; skipping ahead 1s")
            cursor, seen_at_cursor = last + 1, 0
            continue
        seen_at_cursor = sum(1 for t in rows if t.time == last)
        cursor = last
    return rows


def to_frame(rows):
    return pd.DataFrame({
        "time": pd.to_datetime([t.time for t in rows], unit="s", utc=True),
        "price": [t.price for t in rows],
        "size": [int(t.size) for t in rows],
        "exch": [t.exchange for t in rows],
        "cond": [t.specialConditions for t in rows],
    })


def to_quote_frame(rows):
    return pd.DataFrame({
        "time": pd.to_datetime([t.time for t in rows], unit="s", utc=True),
        "bid": [t.priceBid for t in rows],
        "ask": [t.priceAsk for t in rows],
        "bsize": [int(t.sizeBid) for t in rows],
        "asize": [int(t.sizeAsk) for t in rows],
    })


def weekdays_back(n, today):
    out, d = [], today - timedelta(days=1)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbols", nargs="*", default=["ANT"])
    ap.add_argument("--days", type=int, default=5, help="weekdays back from yesterday")
    ap.add_argument("--date", type=date.fromisoformat, help="one trading date YYYY-MM-DD, instead of --days")
    ap.add_argument("--quotes", action="store_true", help="pull bid/ask quotes instead of trades")
    ap.add_argument("--port", type=int, default=7496, help="7496 TWS live (default), 7497 TWS paper, 4001/4002 Gateway live/paper")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--client-id", type=int, default=17)
    ap.add_argument("--exchange", default="SMART")
    ap.add_argument("--primary-exch", default="")
    ap.add_argument("--currency", default="USD")
    ap.add_argument("--extended", action="store_true", help="include 04:00-20:00 ET, not just RTH")
    ap.add_argument("--start", help="window start, ET HH:MM (default: session open)")
    ap.add_argument("--end", help="window end, ET HH:MM (default: session close)")
    ap.add_argument("--db", default="db")
    a = ap.parse_args()

    ib = IB()
    ib.connect(a.host, a.port, a.client_id)
    threading.Thread(target=ib.run, daemon=True).start()
    if not ib.ready.wait(10):
        raise SystemExit(f"Could not connect to TWS/Gateway on {a.host}:{a.port}. "
                         "Is it open with API enabled?")
    what, table, frame = (("BID_ASK", "quote", to_quote_frame) if a.quotes
                          else ("TRADES", "trade", to_frame))
    try:
        # one connection for every symbol, so they share the pacing count
        for symbol in a.symbols:
            contract = resolve(ib, stock(symbol, a.exchange, a.currency, a.primary_exch))
            for day in [a.date] if a.date else weekdays_back(a.days, date.today()):
                print(f"{symbol} {day}: pulling {table}s...")
                rows = pull_day(ib, contract, day, a.extended,
                                hm(a.start) if a.start else None, hm(a.end) if a.end else None,
                                what)
                if not rows:
                    print("  no ticks (holiday?), skipped")
                    continue
                n = save_day(a.db, day, symbol, frame(rows), table)
                print(f"  saved {n} {table}s")
    finally:
        ib.disconnect()


if __name__ == "__main__":
    main()
