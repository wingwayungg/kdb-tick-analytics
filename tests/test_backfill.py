from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("ibapi")
from tradequality.ib_backfill import pull_day, resolve


def test_ambiguous_symbol_is_named_in_the_error():
    match = SimpleNamespace(longName="x", contract=SimpleNamespace(
        symbol="XYZ", primaryExchange="NYSE", currency="USD", conId=1))
    ib = SimpleNamespace(details=[], reqContractDetails=None)
    ib.request = lambda *a: ib.details.extend([match, match])
    with pytest.raises(SystemExit, match="XYZ is ambiguous"):
        resolve(ib, SimpleNamespace(symbol="XYZ"))


def test_short_pages_do_not_end_the_pull():
    day = date(2026, 12, 23)
    open_s = int(datetime(2026, 12, 23, 12, 30, tzinfo=ZoneInfo("America/New_York")).timestamp())
    tape = [SimpleNamespace(time=open_s + s, n=i) for i, s in enumerate([0, 1, 1, 2, 3, 70])]
    costs = []

    def request(fn, req, contract, start, *args):
        t = datetime.strptime(start, "%Y%m%d-%H:%M:%S").replace(tzinfo=timezone.utc)
        ib.ticks = [x for x in tape if x.time >= t.timestamp()][:3]   # far below PAGE

    ib = SimpleNamespace(request=request, reqHistoricalTicks=None, err=None, pace=costs.append)
    rows = pull_day(ib, None, day, False, (12, 30), (12, 31), "BID_ASK")
    assert [x.n for x in rows] == [0, 1, 2, 3, 4]   # all in the window, none twice
    assert set(costs) == {2}                        # BID_ASK counts double
