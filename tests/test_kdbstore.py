"""Saving, re-saving and adding a second symbol to the same day."""
from pathlib import Path

import pandas as pd
import pykx as kx
import pytest

from tradequality import tca
from tradequality.kdbstore import save_day

pytestmark = pytest.mark.skipif(not kx.licensed, reason="needs a KDB-X licence")


def ticks(price, n, exch):
    return pd.DataFrame({"time": pd.date_range("2026-12-18 14:30", periods=n, freq="s", tz="UTC"),
                         "price": price, "size": 10, "exch": exch, "cond": ["", "   I"] * (n // 2)})


def test_two_symbols_share_a_day(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)   # q moves the working directory; this restores it
    db = tmp_path / "db"
    assert save_day(db, "2026-12-18", "BBB", ticks(20.0, 4, "NYSE")) == 4
    assert save_day(db, "2026-12-18", "AAA", ticks(10.0, 6, "IEX")) == 6
    assert save_day(db, "2026-12-18", "AAA", ticks(11.0, 6, "ARCA")) == 6   # same window: replaces

    tca.open_db(db)
    a, b = tca.trades("2026-12-18", "AAA").pd(), tca.trades("2026-12-18", "BBB").pd()
    assert list(a["price"]) == [11.0] * 6 and set(a["exch"].astype(str)) == {"ARCA"}
    assert list(b["price"]) == [20.0] * 4 and set(b["exch"].astype(str)) == {"NYSE"}
    assert len(tca.quotes("2026-12-18", "AAA")) == 0


def test_relative_db_path_works_for_several_days(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert save_day("db", "2026-12-18", "AAA", ticks(10.0, 2, "IEX")) == 2
    assert save_day("db", "2026-12-21", "AAA", ticks(11.0, 4, "IEX")) == 4
    assert Path.cwd() == tmp_path.resolve()
    assert not (tmp_path / "db" / "db").exists()



def quote_ticks(bid, n, start="2026-12-18 14:30"):
    return pd.DataFrame({"time": pd.date_range(start, periods=n, freq="s", tz="UTC"),
                         "bid": bid, "ask": bid + 0.5, "bsize": 1, "asize": 2})


def test_time_windows_are_merged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "db"
    save_day(db, "2026-12-18", "AAA", ticks(10.0, 4, "IEX"))                     # 14:30:00-03
    later = ticks(12.0, 2, "IEX").assign(time=lambda x: x["time"] + pd.Timedelta("1h"))
    save_day(db, "2026-12-18", "AAA", later)                                     # 15:30:00-01
    overlap = ticks(11.0, 4, "IEX").assign(time=lambda x: x["time"] + pd.Timedelta("2s"))
    save_day(db, "2026-12-18", "AAA", overlap)                                   # 14:30:02-05

    tca.open_db(db)
    got = tca.trades("2026-12-18", "AAA").pd()
    assert list(got["price"]) == [10.0] * 2 + [11.0] * 4 + [12.0] * 2


def test_quotes_are_saved_and_other_dates_get_an_empty_table(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "db"
    save_day(db, "2026-12-18", "AAA", ticks(10.0, 4, "IEX"))
    save_day(db, "2026-12-21", "AAA", ticks(10.0, 4, "IEX"))
    # quotes for the earlier date only: the latest date must still get the table
    assert save_day(db, "2026-12-18", "AAA", quote_ticks(9.5, 3), "quote") == 3
    assert save_day(db, "2026-12-22", "BBB", quote_ticks(20.0, 2, "2026-12-22 14:30"), "quote") == 2

    tca.open_db(db)
    q = tca.quotes("2026-12-18", "AAA").pd()
    assert list(q["bid"]) == [9.5] * 3 and list(q["asize"]) == [2] * 3
    assert len(tca.quotes("2026-12-21", "AAA")) == 0
    assert len(tca.trades("2026-12-18", "AAA")) == 4    # quotes left the trades alone
    assert len(tca.trades("2026-12-22", "BBB")) == 0    # a quote-only date
    assert int(kx.q("{count select from quote}[]").py()) == 5
    assert int(kx.q("{count select from trade}[]").py()) == 8


def test_no_ticks_saves_nothing(tmp_path):
    assert save_day(tmp_path / "db", "2026-12-18", "AAA", quote_ticks(1.0, 0), "quote") == 0
    assert not (tmp_path / "db").exists()
