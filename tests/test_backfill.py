from types import SimpleNamespace

import pytest

pytest.importorskip("ibapi")
from tradequality.ib_backfill import resolve


def test_ambiguous_symbol_is_named_in_the_error():
    match = SimpleNamespace(longName="x", contract=SimpleNamespace(
        symbol="XYZ", primaryExchange="NYSE", currency="USD", conId=1))
    ib = SimpleNamespace(details=[], reqContractDetails=None)
    ib.request = lambda *a: ib.details.extend([match, match])
    with pytest.raises(SystemExit, match="XYZ is ambiguous"):
        resolve(ib, SimpleNamespace(symbol="XYZ"))
