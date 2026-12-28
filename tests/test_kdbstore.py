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
    assert save_day(db, "2026-12-18", "AAA", ticks(11.0, 2, "ARCA")) == 2   # replaces, not adds

    tca.open_db(db)
    a, b = tca.trades("2026-12-18", "AAA").pd(), tca.trades("2026-12-18", "BBB").pd()
    assert list(a["price"]) == [11.0] * 2 and set(a["exch"].astype(str)) == {"ARCA"}
    assert list(b["price"]) == [20.0] * 4 and set(b["exch"].astype(str)) == {"NYSE"}
    assert len(tca.quotes("2026-12-18", "AAA")) == 0


def test_relative_db_path_works_for_several_days(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert save_day("db", "2026-12-18", "AAA", ticks(10.0, 2, "IEX")) == 2
    assert save_day("db", "2026-12-21", "AAA", ticks(11.0, 4, "IEX")) == 4
    assert Path.cwd() == tmp_path.resolve()
    assert not (tmp_path / "db" / "db").exists()

