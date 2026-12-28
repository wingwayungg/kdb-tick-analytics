"""HTTP API over the TCA calculations, for broker-agent to call.

    python -m tradequality.api            # saved ticks in db/
    python -m tradequality.api --demo     # synthetic ticks, safe to show

GET  /executions?symbol=NVDA&day=2026-12-23   how good the stored orders were
POST /score                                   score an order and fills you send
GET  /health                                  see /docs for the schemas

Every endpoint is `async def` on purpose: that runs it on the event loop's
thread, so q is only ever called from one thread, one request at a time.
"""
import argparse
import json
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field

from tradequality import simulate, synthetic, tca

ET = ZoneInfo("America/New_York")
ORDERS = Path(__file__).resolve().parent.parent / "orders.json"
SYMBOL = r"^[A-Za-z][A-Za-z.]{0,9}$"
DEFINITIONS = (
    "Positive slippage and cost are worse, negative are better. slippage_bps is against the "
    "arrival price (mid quote just before the order), vwap_bps against market VWAP from arrival "
    "to last fill (null for a single fill), cost is in dollars."
)


class Order(BaseModel):
    orderid: int
    symbol: str = Field(pattern=SYMBOL)
    side: Literal["buy", "sell"]
    qty: int = Field(gt=0)
    arrival: AwareDatetime


class Fill(BaseModel):
    time: AwareDatetime
    price: float = Field(gt=0, allow_inf_nan=False)
    size: int = Field(gt=0)


class ScoreRequest(BaseModel):
    symbol: str = Field(pattern=SYMBOL)
    side: Literal["buy", "sell"]
    qty: int = Field(gt=0)
    arrival: AwareDatetime
    fills: list[Fill] = Field(min_length=1, max_length=10_000)


class Result(BaseModel):
    strategy: str
    filled: int
    arrival_price: float | None
    avg_price: float | None
    slippage_bps: float | None
    vwap_bps: float | None
    cost: float | None


class Execution(Order):
    results: list[Result]
    note: str | None = None


class Executions(BaseModel):
    simulated: bool = True
    synthetic_ticks: bool
    definitions: str = DEFINITIONS
    orders: list[Execution]


class Score(Result):
    strategy: str = "as sent"
    arrival_price_source: str
    synthetic_ticks: bool
    definitions: str = DEFINITIONS


def demo_orders():
    """One made-up order per synthetic symbol, an hour after the open."""
    return [Order(orderid=i, symbol=sym, side=side, qty=qty, arrival=f"{synthetic.DAY}T15:30:00Z")
            for i, (sym, side, qty) in enumerate(
                zip(synthetic.SYMBOLS, ("buy", "sell", "buy"), (150, 60, 40)), 1)]


def load_orders(path=ORDERS):
    return [Order(**o) for o in json.loads(Path(path).read_text())]


def _new_york_day(time):
    return time.astimezone(ET).strftime("%Y-%m-%d")


def _number(x):
    """q nulls arrive as NaN, which JSON cannot carry."""
    return None if pd.isna(x) else round(float(x), 4)


def _result(row, strategy, filled):
    return dict(strategy=strategy, filled=int(filled), arrival_price=_number(row["arrpx"]),
                avg_price=_number(row["avgpx"]), slippage_bps=_number(row["slipbps"]),
                vwap_bps=_number(row["vwapbps"]), cost=_number(row["cost"]))


def create_app(db, orders, synthetic_ticks=False):
    """Open the database here, on the caller's thread, then build the app."""
    tca.open_db(db)
    saved = set(tca.symdays())
    app = FastAPI(title="Trade quality", description="Orders and fills are SIMULATED.")

    @app.get("/health")
    async def health():
        return {"status": "ok", "synthetic_ticks": synthetic_ticks,
                "saved": [{"day": day, "symbol": sym} for day, sym in sorted(saved)]}

    @app.get("/executions")
    async def executions(
        symbol: Annotated[str | None, Query(pattern=SYMBOL)] = None,
        day: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$",
                                         description="New York trading date")] = None,
    ) -> Executions:
        found = []
        for o in orders:
            sym, d = o.symbol.upper(), _new_york_day(o.arrival)
            if symbol and sym != symbol.upper() or day and d != day:
                continue
            results, note = [], None
            if (d, sym) in saved and len(tca.quotes(d, sym)) and len(tca.trades(d, sym)):
                run = simulate.run(d, pd.Timestamp(o.arrival), [(sym, o.side, o.qty)])
                results = [_result(r, r["strategy"], r["filled"]) for _, r in run.iterrows()]
                if any(r["filled"] < o.qty for r in results):
                    note = "Not fully filled: no quote within 60s of a slice."
            else:
                note = "No trades and quotes saved for this symbol and day."
            found.append(Execution(**o.model_dump(), results=results, note=note))
        return Executions(synthetic_ticks=synthetic_ticks, orders=found)

    @app.post("/score")
    async def score(req: ScoreRequest) -> Score:
        sym, d = req.symbol.upper(), _new_york_day(req.arrival)
        if (d, sym) not in saved or not len(t := tca.trades(d, sym)):
            raise HTTPException(404, f"No trades saved for {sym} on {d}")
        order = pd.DataFrame([{"orderid": 1, "sym": sym, "side": req.side,
                               "qty": req.qty, "arrival": req.arrival}])
        fills = pd.DataFrame([{"orderid": 1, **f.model_dump()} for f in req.fills])
        fills["time"] = pd.to_datetime(fills["time"], utc=True)
        row = tca.score(order, fills, t, tca.quotes(d, sym)).iloc[0]
        return Score(**_result(row, "as sent", row["filled"]),
                     arrival_price_source=str(row["arrsrc"]), synthetic_ticks=synthetic_ticks)

    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="db")
    ap.add_argument("--orders", default=ORDERS, help="JSON list of simulated orders")
    ap.add_argument("--demo", action="store_true", help="serve synthetic ticks and made-up orders")
    ap.add_argument("--port", type=int, default=8100)
    a = ap.parse_args()

    if a.demo:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "db"
            synthetic.make(db)
            app = create_app(db, demo_orders(), synthetic_ticks=True)
            uvicorn.run(app, host="127.0.0.1", port=a.port)
    else:
        orders = load_orders(a.orders)   # before create_app: q changes the directory
        uvicorn.run(create_app(a.db, orders), host="127.0.0.1", port=a.port)


if __name__ == "__main__":
    main()
