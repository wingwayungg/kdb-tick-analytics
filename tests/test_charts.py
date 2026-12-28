"""The synthetic day is sound, and the charts come out of it."""
import pykx as kx
import pytest

pytest.importorskip("matplotlib")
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
