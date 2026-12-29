"""Positions, bars and the tickerplant-to-API path. Expected values are worked by hand."""
import contextlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pandas as pd
import pykx as kx
import pytest

from tradequality import live, tca
from tradequality.kdbstore import save_day

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not kx.licensed, reason="needs a KDB-X licence")


def at(*times):
    return pd.to_datetime([f"2026-12-18 {t}" for t in times]).astype("datetime64[ns]")


def trade_ticks():
    return pd.DataFrame({
        "sym": ["AAA"] * 6 + ["BBB"],
        "time": at("14:30:05", "14:30:20", "14:30:40", "14:30:59", "14:31:10", "14:31:20",
                   "14:30:30"),
        "price": [10.0, 12.0, 9.0, 11.0, 13.0, 50.0, 70.0],
        "size": [1, 2, 3, 4, 5, 6, 7],
        "exch": "X",
        "cond": ["", "", "", "", "", "4", ""],   # "4" is left out of the benchmark
    }).astype({"sym": object, "exch": object, "cond": object})


def quote_ticks():
    # the last two AAA quotes are unusable (no bid, crossed), so the mid stays 105
    return pd.DataFrame({
        "sym": ["AAA"] * 4, "time": at("14:30:00", "14:30:01", "14:30:02", "14:30:03"),
        "bid": [100.5, 104.5, 0.0, 120.0], "ask": [101.5, 105.5, 90.0, 110.0],
        "bsize": 1, "asize": 1,
    }).astype({"sym": object})


def fill_rows():
    return pd.DataFrame({
        "sym": ["AAA", "AAA", "BBB"], "time": at("14:30:00", "14:30:30", "14:30:00"),
        "side": "buy", "price": [100.0, 104.0, 50.0], "size": [10, 30, 5],
    }).astype({"sym": object, "side": object})


def test_positions():
    r = tca._q(".tca.positions")(kx.toq(fill_rows()), kx.toq(quote_ticks())).pd()
    a, b = r.to_dict("records")
    # 10 at 100 and 30 at 104 average 103; marked at 105
    assert (a["qty"], a["avgcost"], a["price"]) == (40, 103.0, 105.0)
    assert (a["mktval"], a["pnl"]) == (4200.0, 80.0)
    assert a["pnlpct"] == pytest.approx(200 / 103)
    assert b["qty"] == 5 and pd.isna(b["price"]) and pd.isna(b["pnl"])   # no quote yet


def test_bars():
    r = tca._q(".tca.bars")(kx.toq(trade_ticks()), kx.SymbolAtom("AAA")).pd()
    assert list(r["time"]) == list(at("14:30", "14:31"))
    assert r[["open", "high", "low", "close", "volume"]].values.tolist() == [
        [10, 12, 9, 11, 10], [13, 13, 13, 13, 5]]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API in its own process, as it runs for real: PyKX sockets need the main
    thread, which TestClient would not give it."""
    monkeypatch.chdir(tmp_path)   # q moves the working directory; this restores it
    db = tmp_path / "db"
    save_day(db, "2026-12-18", "AAA", trade_ticks()[:6].drop(columns="sym").assign(
        time=lambda x: x["time"].dt.tz_localize("UTC")))
    (tmp_path / "orders.json").write_text("[]")
    port, rdb_port = free_port(), free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", "tradequality.api", "--db", str(db),
         "--orders", str(tmp_path / "orders.json"), "--port", str(port),
         "--rdb-port", str(rdb_port)],
        env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.DEVNULL)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as api:
        try:
            for _ in range(100):
                with contextlib.suppress(httpx.ConnectError):
                    api.get("/health")
                    break
                time.sleep(0.1)
            yield api, rdb_port
        finally:
            server.terminate()
            server.wait()


def test_no_replay_is_503_and_the_rest_still_works(client):
    api, _ = client
    assert api.get("/positions").status_code == 503
    assert api.get("/bars", params={"symbol": "AAA"}).status_code == 503
    assert api.get("/health").status_code == 200


@pytest.mark.skipif(not live.Q.exists(), reason="needs a q executable")
def test_replay_reaches_the_api(client, tmp_path):
    api, rdb_port = client
    tp_port = free_port()
    ticks = {"trade": trade_ticks().sort_values("time"), "quote": quote_ticks()}
    with live.servers(tp_port=tp_port, rdb_port=rdb_port, logdir=tmp_path / "log"), \
            kx.SyncQConnection(host="127.0.0.1", port=tp_port) as tp:
        seen = []
        for _ in range(2):   # a second loop must not add to the first
            live.replay(tp, ticks, fill_rows(), *at("14:30:00", "14:32:00"), speed=1000,
                        watch=seen.append)
        assert len(seen) == 240 and seen[-1] == at("14:31:59")[0]
        tp("::")   # returns once the tickerplant has handled everything sent before
        body = api.get("/positions").json()
        assert body["simulated"] is True and body["synthetic_ticks"] is False
        assert body["stale"] is False and body["as_of"] == "2026-12-18T14:31:59Z"
        a, b = body["positions"]
        assert a == {"symbol": "AAA", "quantity": 40, "avg_cost": 103.0, "price": 105.0,
                     "market_value": 4200.0, "unrealized_pnl": 80.0,
                     "unrealized_pnl_pct": 1.9417}
        assert b["price"] is None
        bars = api.get("/bars", params={"symbol": "aaa", "n": 1}).json()["bars"]
        assert bars == [{"time": "2026-12-18T14:31:00Z", "open": 13.0, "high": 13.0,
                         "low": 13.0, "close": 13.0, "volume": 5}]
        # the log holds one loop: the fills and each second that had ticks
        assert int(kx.q("{count get hsym x}", kx.SymbolAtom(str(tmp_path / "log" / "tp.log"))).py()) == 12
