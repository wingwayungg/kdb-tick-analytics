"""The HTTP API on a few hand-made ticks. Expected values are worked by hand."""
import pandas as pd
import pykx as kx
import pytest
from fastapi.testclient import TestClient

from tradequality.api import Order, create_app, load_orders, make_synthetic
from tradequality.kdbstore import save_day

pytestmark = pytest.mark.skipif(not kx.licensed, reason="needs a KDB-X licence")

ARRIVAL = "2026-12-18T17:30:00Z"   # 12:30 New York


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)   # q moves the working directory; this restores it
    db = tmp_path / "db"
    # one quote 5s before arrival (mid 100), then one every 30s for 10 minutes
    times = pd.date_range("2026-12-18 17:29:55", periods=21, freq="30s", tz="UTC")
    save_day(db, "2026-12-18", "AAA", pd.DataFrame(
        {"time": times, "bid": 99.9, "ask": 100.1, "bsize": 1, "asize": 1}), "quote")
    save_day(db, "2026-12-18", "AAA", pd.DataFrame(
        {"time": times, "price": 100.0, "size": 100, "exch": "X", "cond": ""}))
    orders = [Order(orderid=1, symbol="AAA", side="buy", qty=100, arrival=ARRIVAL),
              Order(orderid=2, symbol="BBB", side="sell", qty=10, arrival=ARRIVAL)]
    return TestClient(create_app(db, orders))


def test_executions_by_symbol(client):
    body = client.get("/executions", params={"symbol": "aaa", "day": "2026-12-18"}).json()
    assert body["simulated"] is True and body["synthetic_ticks"] is False
    (order,) = body["orders"]
    immediate, twap = order["results"]
    # buys at the ask 100.1 against a mid of 100: 10 bps, 0.1 * 100 shares = $10
    assert immediate == {"strategy": "immediate", "filled": 100, "arrival_price": 100.0,
                         "avg_price": 100.1, "slippage_bps": 10.0, "vwap_bps": None, "cost": 10.0}
    # the ten slices fill at the same ask; market VWAP is 100
    assert twap["strategy"] == "TWAP" and twap["filled"] == 100
    assert twap["vwap_bps"] == 10.0
    one, many = body["summary"]
    assert one == {"strategy": "immediate", "orders": 1, "filled": 100, "cost": 10.0,
                   "slippage_bps": 10.0, "vwap_orders": 0, "vwap_bps": None}
    assert many["strategy"] == "TWAP" and many["vwap_orders"] == 1 and many["vwap_bps"] == 10.0


def test_executions_without_ticks_says_so(client):
    orders = client.get("/executions").json()["orders"]
    assert [o["symbol"] for o in orders] == ["AAA", "BBB"]
    assert orders[1]["results"] == [] and "No trades" in orders[1]["note"]
    assert client.get("/executions", params={"day": "2026-12-19"}).json()["orders"] == []
    assert client.get("/executions", params={"symbol": "BBB"}).json()["summary"] == []


def test_score_sent_fills(client):
    r = client.post("/score", json={
        "symbol": "AAA", "side": "sell", "qty": 100, "arrival": ARRIVAL,
        # 12:30:00-05:00 style offsets must work: this is 17:30:10 UTC
        "fills": [{"time": "2026-12-18T12:30:10-05:00", "price": 99.9, "size": 100}]})
    assert r.status_code == 200
    body = r.json()
    assert body["slippage_bps"] == 10.0 and body["cost"] == 10.0
    assert body["arrival_price_source"] == "mid" and body["vwap_bps"] is None


def test_score_rejects_bad_input(client):
    ok = {"symbol": "AAA", "side": "buy", "qty": 1, "arrival": ARRIVAL,
          "fills": [{"time": ARRIVAL, "price": 100, "size": 1}]}
    assert client.post("/score", json={**ok, "symbol": "BBB"}).status_code == 404
    assert client.post("/score", json={**ok, "side": "short"}).status_code == 422
    assert client.post("/score", json={**ok, "fills": []}).status_code == 422
    assert client.post("/score", json={**ok, "arrival": "2026-12-18T17:30:00"}).status_code == 422
    assert client.get("/health").json()["saved"] == [{"day": "2026-12-18", "symbol": "AAA"}]


def test_synthetic_ticks_cover_the_orders(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    orders = load_orders()
    make_synthetic(tmp_path / "db", orders)
    body = TestClient(create_app(tmp_path / "db", orders, synthetic_ticks=True)).get("/executions").json()
    assert body["synthetic_ticks"] is True
    assert [r["filled"] for o in body["orders"] for r in o["results"]] == [150, 150, 60, 60, 40, 40]


def test_committed_orders_file_is_valid():
    assert [o.symbol for o in load_orders()] == ["AAPL", "MSFT", "NVDA"]
