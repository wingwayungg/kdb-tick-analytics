"""The synthetic day is sound, and the charts come out of it."""
import pandas as pd
import pykx as kx
import pytest

pytest.importorskip("matplotlib")
from matplotlib.colors import to_hex
import matplotlib.dates as mdates
import matplotlib.pyplot as plt

from tradequality import charts, synthetic, tca

pytestmark = pytest.mark.skipif(not kx.licensed, reason="needs a KDB-X licence")


def test_charts_from_synthetic_ticks(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    synthetic.make(tmp_path / "db", {"DEMOA": (50.0, 0.02)})
    tca.open_db(tmp_path / "db")
    q = tca.quotes(synthetic.DAY, "DEMOA").pd()
    assert len(q) == synthetic.SECONDS and (q["ask"] > q["bid"]).all()

    out = tmp_path / "out" / "c.png"
    # 17:00 is after the synthetic day ends, so nothing can fill there
    r = charts.draw(synthetic.DAY, ["12:00", "17:00"], [("DEMOA", "buy", 100)], out, "test")
    assert out.stat().st_size > 10_000
    assert list(r["filled"]) == [100, 100, 0, 0]
    assert (r.loc[r["filled"] > 0, "slipbps"].notna()).all()


def test_candles_fill_and_colour():
    # closes 11, 10.5, 10.8, 10.2: hollow means close above open, green means
    # close at or above the previous close, so all four pairings appear
    bars = pd.DataFrame({
        "time": pd.date_range("2026-01-05 14:30", periods=4, freq="min"),
        "open": [10.0, 10.2, 11.0, 10.6], "high": [12.0] * 4, "low": [9.0] * 4,
        "close": [11.0, 10.5, 10.8, 10.2], "volume": [5, 6, 7, 8]})
    fig, (ax, vol) = plt.subplots(2)
    charts.candles(ax, vol, bars)
    hollow = [p.get_facecolor()[3] == 0 for p in ax.patches]
    colour = [to_hex(p.get_edgecolor()) for p in ax.patches]
    assert hollow == [True, True, False, False]
    assert colour == [charts.UP, charts.DOWN, charts.UP, charts.DOWN]
    assert [p.get_y() for p in ax.patches] == [10.0, 10.2, 10.8, 10.2]
    assert ax.get_ylim()[0] < 9 and ax.get_ylim()[1] > 12   # no wick is cut off
    assert [p.get_height() for p in vol.patches] == [5, 6, 7, 8]
    assert mdates.num2date(ax.patches[0].get_x() + 0.35 / 1440).strftime("%H:%M") == "09:30"
    plt.close(fig)
