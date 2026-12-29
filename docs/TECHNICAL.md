# Technical notes

Setup, API, definitions and design notes. The short overview is in the
[README](../README.md). Run all commands from the repository root.

Stores stock trade and quote ticks in KDB-X, replays them through a live
tickerplant pipeline, and measures how well orders were executed. Ticks are pulled
once from Interactive Brokers and saved in a date-partitioned database, so
everything else runs with IBKR closed. The Python package is `tradequality`.

**Status:** trade and quote storage, VWAP and slippage calculations, simulated
orders, charts, data checks, a small HTTP API and a live replay.

![Four charts of simulated orders on synthetic ticks](synthetic-charts.png)

*Synthetic ticks and simulated orders, to show what the tool produces. The prices
are made up and the wider spreads near the open and close are built in, so the
patterns are not findings about any market.*

**Notebooks**, readable on GitHub with their output, both on synthetic ticks:

- [live_market_replay.ipynb](../live_market_replay.ipynb): an hour of ticks replayed through a tickerplant
  into a real-time database, checked, then charted as one-minute candles
- [order_execution_quality.ipynb](../order_execution_quality.ipynb): VWAP and slippage
  defined, then calculated in q for one simulated order

## Setup

Needs Python 3.11+ (check `python3 --version`) and a KDB-X licence (the free
Community Edition works).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

Only the backfill needs `ibapi`, which comes with the IBKR TWS API download; its
tests are skipped without it. Tests that run q are skipped if no KDB-X licence
is found.

No IBKR account? This runs the whole analysis on made-up ticks and redraws the
image above:

```bash
python -m tradequality.charts --demo
```

Or run the notebooks. `live_market_replay.ipynb` also needs the q executable at `~/.kx/bin/q`:

```bash
pip install notebook
jupyter notebook
```

## Use

```bash
# Save trades, then quotes (TWS or IB Gateway open with the API enabled)
python -m tradequality.ib_backfill AAPL MSFT NVDA --date 2026-12-23 --start 12:29 --end 12:40
python -m tradequality.ib_backfill AAPL MSFT NVDA --date 2026-12-23 --start 12:29 --end 12:40 --quotes

# Check what was saved: time gaps, duplicate rows, crossed quotes
python -m tradequality.checks

# Run orders two ways, as one trade and as a TWAP
python -m tradequality.simulate 2026-12-23 12:30 AAPL:buy:150 MSFT:buy:60 NVDA:buy:40

# Chart them (saved in charts/, which is not in Git)
python -m tradequality.charts 2026-12-23 AAPL:buy:150 MSFT:buy:60 NVDA:buy:40 --times 12:30
```

The default port is 7496 (live TWS). Use `--port 7497` for paper trading. IBKR
returns 1,000 ticks per request and about 60 requests per 10 minutes, so pull
short windows for busy stocks. Quote requests count twice against that limit,
and updates that change only the quoted size are not downloaded.

A new pull replaces what is saved for that symbol between its first and last
tick; other times on the same day are kept.

To score your own orders and fills (pandas DataFrames in, one row per order out):

```python
from tradequality import tca

tca.open_db("db")
day, sym = "2026-12-18", "ANT"
tca.score(orders, fills, tca.trades(day, sym), tca.quotes(day, sym))
```

`orders` needs `orderid, sym, side, qty, arrival`; `fills` needs
`orderid, time, price, size`. Times without a timezone are read as UTC.

## HTTP API

```bash
python -m tradequality.api          # saved ticks in db/
python -m tradequality.api --demo   # synthetic ticks, no IBKR needed
python -m tradequality.api --synthetic   # made-up ticks for the orders in orders.json
```

It listens on http://127.0.0.1:8100, with the request and response schemas at
`/docs`.

| Request | Returns |
|---|---|
| `GET /executions?symbol=NVDA&day=2026-12-23` | The simulated orders in `orders.json`, each run as one trade and as a TWAP. Both filters are optional. `summary` totals them per strategy, weighted by value. |
| `POST /score` | Slippage and VWAP comparison for an order and fills you send |
| `GET /health` | The dates and symbols with saved ticks |

```bash
curl -s -X POST http://127.0.0.1:8100/score -H 'content-type: application/json' \
  -d '{"symbol":"NVDA","side":"buy","qty":40,"arrival":"2026-12-23T17:30:00Z",
       "fills":[{"time":"2026-12-23T17:30:05Z","price":136.60,"size":40}]}'
```

Times need a time zone. There is no authentication, so it only listens on this
machine. Results from real ticks should not be served publicly unless the data
licence allows it.

The hosted copy (`Dockerfile`, `fly.toml`) is private, with no public IP. It
serves made-up ticks only and runs the live replay below beside the API, so
`/positions` and `/bars` answer there too. Deploy it with the licence set once as
a Fly secret, `KDB_LICENSE_B64`:

```bash
fly deploy --ha=false --no-public-ips
```

## Live replay

A saved window is played back through a tickerplant into a real-time database,
so the live side runs at any hour with IBKR closed.

```
live.py ──> tp.q (log, publish) ──> rdb.q ──> GET /positions, GET /bars
```

```bash
python -m tradequality.live              # the saved ticks behind orders.json
python -m tradequality.live --synthetic  # made-up ticks, safe to show
python -m tradequality.api               # in a second terminal
```

`live.py` starts `tp.q` and `rdb.q` as q processes on this machine (ports 5010
and 5011; `--q` if q is not at `~/.kx/bin/q`). It plays from a minute before the
first order to ten minutes after, then starts again. The tickerplant logs each
message to `tplog/`, which is not in Git because it holds ticks.

`/positions` gives quantity, average cost, latest mid, market value and
unrealized P&L per symbol; `/bars?symbol=NVDA&n=10` gives one-minute bars. Both
answer 503 when no replay is running.

The positions are the SIMULATED TWAP fills, all loaded at the start of each
loop, so quantity and cost do not change. **Early in a loop the P&L therefore
counts shares that are not bought until later on the replay clock.** Only buys
are handled.

## How trades are measured

| Measure | Definition |
|---|---|
| Arrival price | Mid quote just before the order arrived, or the last trade if there are no quotes |
| Slippage (bps) | side × (average fill − arrival price) / arrival price × 10,000 |
| VWAP (bps) | The same, against market VWAP from arrival to last fill |

Side is +1 for a buy and −1 for a sell, so a positive number is always a cost.
Orders with one fill get no VWAP comparison, because the window is too short to
mean anything.

## Simulated orders

No real orders are placed. Each order is run as one immediate trade and as a
TWAP (equal slices, 10 one minute apart by default). Buys fill at the ask and
sells at the bid, using the last quote from before the slice's second. A slice
whose last quote is over 60 seconds old is not filled.

An immediate order therefore costs half the quoted spread. A TWAP also gains or
loses whatever the price does while it runs, so one window says little about
which is better.

## Data checks

`tradequality.checks` reports, and never deletes. A gap is more than 60 seconds
with no tick; the database does not record the pulled windows, so the time
between two windows shows as one too.

On the first windows saved there were no gaps and no crossed quotes, but 7% to
27% of trade rows repeat an earlier row exactly. With times stamped to the
second, two small trades at one price on one exchange look the same, and about
nine in ten repeats or more are trades of 100 shares or fewer. They are kept:
deleting real trades would understate volume and could move VWAP.

## Data issue: special-price trades distort VWAP

`python -m tradequality.report ANT 2026-12-18` makes this comparison. The first 15 minutes of ANT on 2026-12-18 have 99,604 trades.

| | VWAP |
|---|---|
| All trades | 138.4570 |
| Benchmark trades only | 138.5418 |

The 6 bps gap comes from 11% of the volume: derivatively priced, contingent and
average-price trades, whose prices were not set by the market at that moment.
One of them is a single 500,000-share trade at 136.30. The benchmark leaves these
out by sale-condition code (see `.tca.excl` in `tca.q`). They still count in
official volume, so this is a choice about the benchmark, not a data correction.

## Limits

- IBKR ticks are stamped to the second. The arrival price therefore only uses
  quotes and trades from earlier seconds, to avoid looking ahead.
- Market impact is not modelled, so simulated costs are lower than real ones.
  A fill at a quote with the bid equal to the ask pays no spread at all.

## Layout

```
tradequality/ib_backfill.py   pulls ticks from IBKR
tradequality/kdbstore.py      saves trade or quote ticks into the database
tradequality/tca.q            VWAP, slippage and simulated fills, in q
tradequality/tca.py           Python access to tca.q
tradequality/simulate.py      simulated immediate and TWAP orders
tradequality/charts.py        four charts in one image
tradequality/checks.py        gaps, duplicates and bad quotes
tradequality/synthetic.py     made-up ticks for the demo
tradequality/api.py           HTTP API for broker-agent
tradequality/live.py          replays a saved window into the tickerplant
tradequality/tp.q             tickerplant: logs and publishes each message
tradequality/rdb.q            real-time database: positions and bars
orders.json                   the simulated orders the API reports on
tradequality/report.py        VWAP comparison command
order_execution_quality.ipynb the analysis step by step, on synthetic ticks
live_market_replay.ipynb    the live replay step by step, on synthetic ticks
tests/reference.py            separate pandas version used to check the q code
db/<date>/trade/              sym (p#), time (UTC), price, size, exch, cond
db/<date>/quote/              sym (p#), time (UTC), bid, ask, bsize, asize
```
