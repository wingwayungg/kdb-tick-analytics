# CLAUDE.md

Guidance for Claude Code in this repository. docs/TECHNICAL.md has the setup,
the definitions and the data finding; this file has what the code does not say.
README.md is a one-screen overview for recruiters: keep it in plain English, and put
technical detail in docs/TECHNICAL.md.
Private notes, if there are any, are in `CLAUDE.local.md` (not in Git).

## Commands

```bash
source .venv/bin/activate
pytest                                                    # q tests are skipped without a KDB-X licence
python -m tradequality.report ANT 2026-12-18              # expect 138.4570 (all) and 138.5418 (benchmark)
python -m tradequality.live                               # replay into tp.q and rdb.q
python -m tradequality.ib_backfill ANT --days 1 --start 09:30 --end 10:00   # needs TWS open
```

A run with skipped tests has not checked the q code. Look for "59 passed".

## How it fits together

- `ib_backfill.py` knows IBKR and nothing about KDB. `kdbstore.py` knows KDB and
  nothing about IBKR. They meet at a DataFrame: `time, price, size, exch, cond`.
- `tca.q` holds all the calculations. `tca.py` only converts types and calls it.
- Live side: `live.py` publishes to `tp.q`, which feeds `rdb.q`; the API reads the
  RDB. They are separate q processes, not the q inside PyKX.
- `tests/reference.py` is a separate pandas version of `.tca.score`. When a
  definition changes, change both and work out the expected test values by hand.
  Do not copy values from the output of either version.

## Things that catch people out

- `save_day` replaces a symbol's rows between the first and last new time and
  keeps the rest, so what it is given must be complete within that span. It does
  not remove duplicates, because identical ticks can be real.
- Every date needs both `trade` and `quote`, even if empty, or queries across
  dates fail. `save_day` fills them in; `.Q.chk` would copy only the latest date.
- Loading a database in q (`\l db`) changes the working directory of the Python
  process too. Resolve paths before calling `tca.open_db`.
- Times are UTC, but the partition date is the New York trading date.
- IBKR ticks are stamped to the second. Arrival prices use only data from earlier
  seconds. Keep that rule for simulated fills, or they will look ahead.
- `.tca.excl` leaves out trades by sale-condition code. The same letter can mean
  different things on NYSE-listed and Nasdaq-listed stocks, so check the exchange
  code tables before adding one.
- PyKX opens sockets on the main thread only, so the live endpoints work under
  uvicorn but not under `TestClient`; their tests start a real API process.
- Send q a DataFrame with a plain 0, 1, 2 index, or it arrives as a keyed table.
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

1. **Quotes.** Done (`ib_backfill --quotes`). Pulled for the orders in
   `orders.json`, from before arrival to the last fill; do the same for new ones.
2. **Simulated orders.** Done (`python -m tradequality.simulate`, `.tca.sim`).
3. **Charts.** Done (`python -m tradequality.charts`). The image in
   docs/TECHNICAL.md is made with `--demo` from synthetic ticks; redraw it if the
   charts change.
4. **Data checks.** Done (`python -m tradequality.checks`, `.tca.check`). Paged
   downloads add no duplicates: a one-request pull of MSFT 2026-12-23 12:35-12:36,
   across a page boundary, matched `db` row for row (543 rows, 78 repeats).
5. **API.** Done (`python -m tradequality.api`). Endpoints are `async def` so
   q is only called from one thread; keep them that way.
6. **broker-agent.** Done (`get_execution_quality` in
   github.com/wingwayungg/broker-agent, only when `TRADE_QUALITY_URL` is set).
   Its mock broker has hard-coded fills and does not store orders, so orders live
   in `orders.json` here, and the API simulates their fills. The mock fills copy
   the TWAP average prices, so update them if `orders.json` changes.
7. **Live side.** Done (`python -m tradequality.live`). Replay a saved day through a tickerplant into an RDB, so it runs
   at any hour without IBKR. Show real-time P&L by position, with one-minute bars
   (`xbar`) for the selected position. Seen through broker-agent's "Show my
   positions"; bars are API only. All fills load at the start of a loop.
   `live_market_replay.ipynb` shows it on synthetic ticks;
   rerun it if the live code changes, and save its candle chart as `docs/live-candles.png` for the README.
8. **Operations.** Recover the RDB from the tickerplant log after a crash; save to
   the HDB at end of day and compare row counts; write up one incident on a page
   (what broke, root cause, prevention).
