"""Hand-worked cases, run against both the q code and the pandas reference.
The q runs are skipped if no KDB-X licence is found."""
import numpy as np
import pandas as pd
import pykx as kx
import pytest

import reference
from tradequality import tca

needs_q = pytest.mark.skipif(not kx.licensed, reason="needs a KDB-X licence")
DAY = pd.Timestamp("2026-12-18 14:30:00")


def at(sec):
    return DAY + pd.Timedelta(seconds=sec)


def trades(rows):
    df = pd.DataFrame(rows, columns=["sec", "price", "size", "cond"])
    return df.assign(sym="ANT", time=df["sec"].map(at))


def quotes(rows):
    df = pd.DataFrame(rows, columns=["sec", "bid", "ask"])
    return df.assign(sym="ANT", time=df["sec"].map(at))


def order(side, sec, qty=100, sym="ANT"):
    return pd.DataFrame([{"orderid": 1, "sym": sym, "side": side, "qty": qty, "arrival": at(sec)}])


def fills(rows):
    df = pd.DataFrame(rows, columns=["sec", "price", "size"])
    return df.assign(orderid=1, time=df["sec"].map(at))


TAPE = trades([
    (0, 99.0, 100, ""),
    (10, 100.0, 100, "   I"),
    (11, 50.0, 100000, " 4 W"),   # average-price print: must not count
    (12, 102.0, 300, " F  "),
    (20, 200.0, 100, ""),         # after the last fill
])


@pytest.fixture(params=["pandas", pytest.param("q", marks=needs_q)])
def impl(request):
    return tca if request.param == "q" else reference


def test_compare_drops_excluded_conditions(impl):
    r = impl.compare(TAPE)
    assert r["volume"] == 100600 and r["cleanvolume"] == 600
    assert r["clean"] == pytest.approx((9900 + 10000 + 30600 + 20000) / 600)


def test_buy_cost_is_positive(impl):
    # arrival mid 100; fills average 100.75; VWAP 10s-12s = (100*100+102*300)/400 = 101.5
    r = impl.score(order("buy", 10), fills([(10, 100.0, 50), (12, 101.5, 50)]),
                   TAPE, quotes([(5, 99.9, 100.1)])).iloc[0]
    assert r["arrsrc"] == "mid"
    assert r["arrpx"] == pytest.approx(100.0)
    assert r["slipbps"] == pytest.approx(75.0)
    assert r["cost"] == pytest.approx(75.0)
    assert r["vwap"] == pytest.approx(101.5)
    assert r["vwapbps"] == pytest.approx(1e4 * (100.75 - 101.5) / 101.5)


def test_sell_sign_is_flipped(impl):
    r = impl.score(order("sell", 10), fills([(10, 99.5, 100)]),
                   TAPE, quotes([(5, 99.9, 100.1)])).iloc[0]
    assert r["slipbps"] == pytest.approx(50.0)


def test_single_fill_has_no_vwap(impl):
    r = impl.score(order("buy", 10), fills([(12, 101.0, 100)]), TAPE).iloc[0]
    assert np.isnan(r["vwap"]) and np.isnan(r["vwapbps"])


def test_no_quotes_uses_last_clean_trade(impl):
    r = impl.score(order("buy", 12), fills([(12, 101.0, 100)]), TAPE).iloc[0]
    assert r["arrsrc"] == "last_trade"
    assert r["arrpx"] == pytest.approx(100.0)   # not the 50.0 average-price print


def test_quote_in_arrival_second_is_not_used(impl):
    r = impl.score(order("buy", 10.5), fills([(12, 101.0, 100)]), TAPE,
                   quotes([(5, 99.9, 100.1), (10, 109.9, 110.1)])).iloc[0]
    assert r["arrpx"] == pytest.approx(100.0)


def test_crossed_and_empty_quotes_are_ignored(impl):
    r = impl.score(order("buy", 10), fills([(12, 101.0, 100)]), TAPE,
                   quotes([(5, 99.9, 100.1), (6, 101.0, 100.0), (7, 0.0, 100.0)])).iloc[0]
    assert r["arrpx"] == pytest.approx(100.0)


def test_other_symbols_do_not_leak_in(impl):
    r = impl.score(order("buy", 10, sym="XYZ"), fills([(10, 5.0, 50), (12, 5.0, 50)]), TAPE).iloc[0]
    assert r["arrsrc"] == "none"
    assert np.isnan(r["slipbps"]) and np.isnan(r["vwap"])


def test_bad_side_is_rejected(impl):
    with pytest.raises(Exception, match="side must be buy or sell"):
        impl.score(order("BUY", 10), fills([(10, 100.0, 100)]), TAPE)


@needs_q
def test_q_matches_reference_on_random_data():
    rng = np.random.default_rng(7)
    n, syms = 5000, np.array(["AAA", "BBB", "CCC"])
    secs = lambda k, hi=3600: np.sort(rng.integers(0, hi, k))
    t = pd.DataFrame({"sym": rng.choice(syms, n), "time": [at(int(s)) for s in secs(n)],
                      "price": 100 + rng.normal(0, 1, n).round(2), "size": rng.integers(1, 500, n),
                      "cond": rng.choice(["", "   I", " F  ", " 4 W", " 7 V"], n)})
    mid = 100 + rng.normal(0, 1, n).round(2)
    q = pd.DataFrame({"sym": rng.choice(syms, n), "time": [at(int(s)) for s in secs(n)],
                      "bid": mid - 0.01, "ask": mid + rng.choice([0.01, -0.05], n)})
    o = pd.DataFrame({"orderid": range(1, 41), "sym": rng.choice(syms, 40),
                      "side": rng.choice(["buy", "sell"], 40), "qty": 100,
                      "arrival": [at(float(s)) for s in rng.uniform(0, 3000, 40)]})
    f = pd.DataFrame([{"orderid": r.orderid, "time": r.arrival + pd.Timedelta(seconds=30 * k),
                       "price": 100 + rng.normal(), "size": int(rng.integers(1, 50))}
                      for r in o.itertuples() for k in range(rng.integers(0, 5))])
    got, want = tca.score(o, f, t, q), reference.score(o, f, t, q)
    assert list(got["arrsrc"].astype(str)) == list(want["arrsrc"])
    filled = want["avgpx"].notna()
    for c in ["avgpx", "arrpx", "vwap", "slipbps", "vwapbps", "cost"]:
        np.testing.assert_allclose(got.loc[filled, c].astype(float), want.loc[filled, c], rtol=1e-9, err_msg=c)


# one quote five seconds before each slice; the second stamped at 10 must not be used
BOOK = quotes([(5, 99.9, 100.1), (10, 109.9, 110.1), (65, 100.9, 101.1), (125, 101.9, 102.1)])


def test_twap_slices_fill_at_the_far_side(impl):
    f = impl.simulate(order("buy", 10, qty=10), BOOK, slices=3, every="60s")
    assert list(f["time"]) == [at(10), at(70), at(130)]
    assert list(f["price"]) == pytest.approx([100.1, 101.1, 102.1])   # ask
    assert list(f["size"]) == [4, 3, 3]
    f = impl.simulate(order("sell", 10, qty=10), BOOK, slices=3, every="60s")
    assert list(f["price"]) == pytest.approx([99.9, 100.9, 101.9])    # bid


def test_immediate_order_pays_half_the_spread(impl):
    o = order("buy", 10)
    f = impl.simulate(o, BOOK)
    r = impl.score(o, f, TAPE, BOOK).iloc[0]
    assert len(f) == 1 and r["arrpx"] == pytest.approx(100.0)
    assert r["slipbps"] == pytest.approx(10.0)   # ask 100.1 against mid 100


def test_fewer_shares_than_slices(impl):
    f = impl.simulate(order("buy", 10, qty=2), BOOK, slices=3, every="60s")
    assert list(f["size"]) == [1, 1]


def test_no_fill_from_a_stale_or_missing_quote(impl):
    assert len(impl.simulate(order("buy", 185), BOOK)) == 1   # quote 60s old
    assert len(impl.simulate(order("buy", 186), BOOK)) == 0   # 61s old
    assert len(impl.simulate(order("buy", 5), BOOK)) == 0     # nothing before it
    assert len(impl.simulate(order("buy", 10, sym="XYZ"), BOOK)) == 0


def test_simulation_rejects_a_bad_side(impl):
    with pytest.raises(Exception, match="side must be buy or sell"):
        impl.simulate(order("BUY", 10), BOOK)


@needs_q
def test_q_simulation_matches_reference_on_random_data():
    rng = np.random.default_rng(11)
    n, syms = 300, np.array(["AAA", "BBB", "CCC"])   # sparse, so some quotes are stale
    mid = 100 + rng.normal(0, 1, n).round(2)
    q = pd.DataFrame({"sym": rng.choice(syms, n),
                      "time": [at(int(s)) for s in np.sort(rng.integers(0, 7200, n))],
                      "bid": mid - 0.01, "ask": mid + rng.choice([0.01, -0.05], n)})
    o = pd.DataFrame({"orderid": range(1, 31), "sym": rng.choice(syms, 30),
                      "side": rng.choice(["buy", "sell"], 30), "qty": rng.integers(1, 40, 30),
                      "arrival": [at(float(s)) for s in rng.uniform(0, 6000, 30)]})
    got = tca.simulate(o, q, slices=8, every="45s")
    want = reference.simulate(o, q, slices=8, every="45s")
    assert 0 < len(want) < 8 * 30
    assert list(got["orderid"]) == list(want["orderid"])
    assert list(got["size"]) == list(want["size"])
    np.testing.assert_allclose(got["price"], want["price"], rtol=1e-12)
    assert (abs(got["time"] - want["time"].reset_index(drop=True)) < pd.Timedelta("1us")).all()


def test_summary_weights_by_value(impl):
    nan = np.nan
    r = pd.DataFrame(
        [("immediate", 100, 100.0, 10.0, nan, nan),
         ("immediate", 300, 200.0, -30.0, nan, nan),
         ("immediate", 0, 50.0, nan, nan, nan),     # not filled: left out
         ("TWAP", 100, 100.0, 20.0, 100.0, 10.0),
         ("TWAP", 300, 200.0, 30.0, 200.0, -2.0),
         ("none", 0, 50.0, nan, nan, nan)],
        columns=["strategy", "filled", "arrpx", "cost", "vwap", "vwapbps"])
    s = impl.summary(r).set_index("strategy")
    # values at arrival are 10,000 and 60,000
    imm, twap, none = s.loc["immediate"], s.loc["TWAP"], s.loc["none"]
    assert imm["orders"] == 2 and imm["filled"] == 400 and imm["cost"] == pytest.approx(-20.0)
    assert imm["slipbps"] == pytest.approx(-20 / 7)   # a plain mean would give +2.5
    assert imm["vwaporders"] == 0 and np.isnan(imm["vwapbps"])
    assert twap["cost"] == pytest.approx(50.0) and twap["slipbps"] == pytest.approx(50 / 7)
    assert twap["vwaporders"] == 2 and twap["vwapbps"] == pytest.approx(-2 / 7)
    assert none["orders"] == 0 and np.isnan(none["cost"]) and np.isnan(none["slipbps"])
