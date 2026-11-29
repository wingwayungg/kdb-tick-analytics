"""Show how much the excluded sale conditions move one day's VWAP.

    python -m tradequality.report ANT 2026-12-18 --db ../db
"""
import argparse

from tradequality import tca


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("day", help="New York trading date, YYYY-MM-DD")
    ap.add_argument("--db", default="db")
    a = ap.parse_args()

    tca.open_db(a.db)
    t = tca.trades(a.day, a.symbol)
    if len(t) == 0:
        raise SystemExit(f"No {a.symbol} trades saved for {a.day}")
    r = tca.compare(t)
    left_out = r["volume"] - r["cleanvolume"]
    print(f"{a.symbol} {a.day}: {len(t):,} trades, {r['volume']:,} shares")
    print(f"  VWAP, all trades      {r['raw']:.4f}")
    print(f"  VWAP, benchmark only  {r['clean']:.4f}")
    print(f"  Difference            {1e4 * (r['clean'] - r['raw']) / r['raw']:+.2f} bps")
    print(f"  Volume left out       {left_out:,} ({left_out / r['volume']:.1%})")


if __name__ == "__main__":
    main()
