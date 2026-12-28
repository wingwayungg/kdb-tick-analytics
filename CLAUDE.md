# CLAUDE.md

Guidance for Claude Code in this repository. README.md has the setup, the
definitions and the data finding; this file has what the code does not say.
Private notes, if there are any, are in `CLAUDE.local.md` (not in Git).

## Commands

```bash
source .venv/bin/activate
pytest                                                    # q tests are skipped without a KDB-X licence
python -m tradequality.report ANT 2026-12-18              # expect 138.4570 (all) and 138.5418 (benchmark)
python -m tradequality.ib_backfill ANT --days 1 --start 09:30 --end 10:00   # needs TWS open
```

A run with skipped tests has not checked the q code. Look for "22 passed".

## How it fits together

- `ib_backfill.py` knows IBKR and nothing about KDB. `kdbstore.py` knows KDB and
  nothing about IBKR. They meet at a DataFrame: `time, price, size, exch, cond`.
- `tca.q` holds all the calculations. `tca.py` only converts types and calls it.
- `tests/reference.py` is a separate pandas version of `.tca.score`. When a
  definition changes, change both and work out the expected test values by hand.
  Do not copy values from the output of either version.

## Things that catch people out

- `save_day` replaces the whole symbol-day. Pulling 10:00-10:30 after 09:30-10:00
  for the same symbol and date deletes the first window.
- Loading a database in q (`\l db`) changes the working directory of the Python
  process too. Resolve paths before calling `tca.open_db`.
- Times are UTC, but the partition date is the New York trading date.
- IBKR ticks are stamped to the second. Arrival prices use only data from earlier
  seconds. Keep that rule for simulated fills, or they will look ahead.
- `.tca.excl` leaves out trades by sale-condition code. The same letter can mean
  different things on NYSE-listed and Nasdaq-listed stocks, so check the exchange
  code tables before adding one.
- `ibapi` comes from the TWS API download. The PyPI version is too old.
- KDB-X Community Edition limits: 16 GB RAM, 4 secondary threads and 16
  connections per process, on one machine.

## Data rules

- Never commit `db/`, tick data or a `.lic` file.
- A public demo uses synthetic ticks, clearly labelled, unless the data licence
  is confirmed to allow display. Twelve Data's free plan does not allow it.
- Label simulated orders as simulated wherever their results appear.

## Next steps

Build these in order. Each one should work and be tested before the next.

1. **Quotes.** Pull `BID_ASK` ticks (`historicalTicksBidAsk`) from about a minute
   before each order's arrival to its last fill. Save them as a `quote` table with
   `sym, time, bid, ask, bsize, asize`; `.tca.quotes` already reads it if present.
   `save_day` only writes `trade`, so give it a table name, and let it merge time
   windows instead of replacing the day. Dates without quotes need an empty
   `quote` table (`.Q.chk`), or queries across dates will fail.
2. **Simulated orders.** Run the same order two ways: one immediate trade, and
   equal slices over time (TWAP). Buys fill at the ask and sells at the bid.
   Market impact is ignored; say so next to the results.
3. **Charts.** Price with fills and VWAP; slippage histogram; cost by time of day;
   immediate against TWAP. Put one image in the README.
4. **Data checks.** Report time gaps, exact duplicates and crossed quotes per
   symbol-day. Identical rows are common in one-second data and are often real
   trades, so report them and do not delete them.
5. **API.** A small FastAPI service over `tca.score`. PyKX runs q inside the
   process, so check its threading rules before using sync endpoints.
6. **Live side.** Replay a saved day through a tickerplant into an RDB, so it runs
   at any hour without IBKR. Show real-time P&L by position, with one-minute bars
   (`xbar`) for the selected position.
7. **Operations.** Recover the RDB from the tickerplant log after a crash; save to
   the HDB at end of day and compare row counts; write up one incident on a page
   (what broke, root cause, prevention).
8. **broker-agent.** Add one tool to github.com/wingwayungg/broker-agent that calls
   the API, such as "How good was my NVDA execution?". Its mock broker has one
   hard-coded fill and does not store orders, so orders and fills live here.
