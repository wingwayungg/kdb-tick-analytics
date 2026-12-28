"""Hand-worked data checks, run against both the q code and the pandas reference."""
import numpy as np
import pandas as pd
import pykx as kx
import pytest

import reference
from tradequality import checks, tca
from tradequality.kdbstore import save_day

needs_q = pytest.mark.skipif(not kx.licensed, reason="needs a KDB-X licence")
DAY = pd.Timestamp("2026-12-18 14:30:00")


def at(sec):
    return DAY + pd.Timedelta(seconds=sec)


def trades(rows):
    df = pd.DataFrame(rows, columns=["sec", "price", "size"])
    return df.assign(sym="ANT", time=df["sec"].map(at), cond="")[["sym", "time", "price", "size", "cond"]]


def quotes(rows):
    df = pd.DataFrame(rows, columns=["sec", "bid", "ask"])
    return df.assign(sym="ANT", time=df["sec"].map(at), bsize=1, asize=1)[
        ["sym", "time", "bid", "ask", "bsize", "asize"]]


@pytest.fixture(params=["pandas", pytest.param("q", marks=needs_q)])
def impl(request):
    return tca if request.param == "q" else reference


def test_gaps_and_duplicates(impl):
    # 60s is not a gap, 61s is; three identical rows are two duplicates
    t = trades([(0, 10.0, 1), (0, 10.0, 1), (0, 10.0, 1), (0, 10.0, 2), (60, 10.0, 1), (121, 10.0, 1)])
    c = impl.check(t)
    assert (c["rows"], c["dups"], c["gaps"]) == (6, 2, 1)
    assert c["maxgap"] == pd.Timedelta("61s")
    assert c["start"] == at(0) and c["end"] == at(121)
    g = impl.gaps(t)
    assert list(g["start"]) == [at(60)] and list(g["end"]) == [at(121)]


def test_bad_quotes_are_counted(impl):
    # normal, crossed, locked, no bid, no ask
    c = impl.check(quotes([(0, 9.9, 10.1), (1, 10.2, 10.1), (2, 10.0, 10.0),
                           (3, 0.0, 10.1), (4, 9.9, -1.0)]))
    assert (c["crossed"], c["locked"], c["badprice"], c["dups"]) == (1, 1, 2, 0)


def test_one_tick_has_no_gap(impl):
    c = impl.check(trades([(0, 10.0, 1)]))
    assert c["gaps"] == 0 and pd.isna(c["maxgap"]) and len(impl.gaps(trades([(0, 10.0, 1)]))) == 0


@needs_q
def test_q_matches_reference_on_random_data():
    rng = np.random.default_rng(5)
    secs = np.sort(rng.integers(0, 20000, 400))
    q = quotes(list(zip(secs, rng.choice([0.0, 10.0, 10.1], 400), rng.choice([10.0, 10.1], 400))))
    q = pd.concat([q, q.iloc[::7]])   # some certain duplicates
    got, want = tca.check(q), reference.check(q)
    assert want["gaps"] > 0 and want["dups"] > 0
    assert got == want
    pd.testing.assert_frame_equal(tca.gaps(q), reference.gaps(q), check_dtype=False)


@needs_q
def test_report_covers_every_symbol_day(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "db"
    cols = ["time", "price", "size"]
    save_day(db, "2026-12-18", "AAA", trades([(0, 10.0, 1), (90, 10.0, 1)])[cols].assign(exch="X", cond=""))
    save_day(db, "2026-12-21", "BBB", quotes([(0, 9.9, 10.1)]), "quote")
    tca.open_db(db)
    assert tca.symdays() == [("2026-12-18", "AAA"), ("2026-12-21", "BBB")]
    lines, notes = checks.report()
    assert len(lines) == 3   # heading, AAA trades, BBB quotes
    assert "AAA 2026-12-18: no quotes saved" in notes and "BBB 2026-12-21: no trades saved" in notes
    assert "AAA 2026-12-18 trades: nothing from 09:30:00 to 09:31:30" in notes
