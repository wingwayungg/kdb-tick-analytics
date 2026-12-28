"""Report time gaps, duplicate rows and bad quotes for every symbol-day saved.
It only reports: nothing is changed or deleted.

    python -m tradequality.checks

The database does not record which windows were pulled, so the time between two
windows also shows as a gap.
"""
import argparse
from zoneinfo import ZoneInfo

import pandas as pd

from tradequality import tca

ET = ZoneInfo("America/New_York")
SHOWN = 5   # gaps listed per table


def new_york(time):
    """A stored (UTC) time as New York time."""
    return pd.Timestamp(time).tz_localize("UTC").tz_convert(ET)


def report():
    """(lines of the summary table, notes). Call tca.open_db first."""
    head = (f"{'date':<11}{'sym':<7}{'table':<6}{'rows':>9}  {'from':<9}{'to':<9}{'gaps':>5}"
            f"{'longest':>9}{'dups':>8}{'crossed':>9}{'locked':>8}{'no price':>10}")
    lines, notes = [head], []
    for day, sym in tca.symdays():
        for name, load in (("trade", tca.trades), ("quote", tca.quotes)):
            t = load(day, sym)
            if len(t) == 0:
                notes.append(f"{sym} {day}: no {name}s saved")
                continue
            c = tca.check(t)
            quote = "".join(f"{c[k]:>{w},}" if name == "quote" else f"{'-':>{w}}"
                            for k, w in (("crossed", 9), ("locked", 8), ("badprice", 10)))
            longest = f"{c['maxgap'].total_seconds():.0f}s" if c["rows"] > 1 else "-"
            lines.append(f"{day:<11}{sym:<7}{name:<6}{c['rows']:>9,}  "
                         f"{new_york(c['start']):%H:%M:%S} {new_york(c['end']):%H:%M:%S} "
                         f"{c['gaps']:>5}{longest:>9}{c['dups'] / c['rows']:>8.1%}{quote}")
            found = tca.gaps(t)
            for g in found.head(SHOWN).itertuples():
                notes.append(f"{sym} {day} {name}s: nothing from {new_york(g.start):%H:%M:%S} "
                             f"to {new_york(g.end):%H:%M:%S}")
            if len(found) > SHOWN:
                notes.append(f"{sym} {day} {name}s: {len(found) - SHOWN} more gap(s)")
    return lines, notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="db")
    a = ap.parse_args()

    tca.open_db(a.db)
    lines, notes = report()
    print("Times are New York. A gap is over 60s with no tick. dups: share of rows identical "
          "to an earlier one.\n")
    print("\n".join(lines))
    if notes:
        print("\n" + "\n".join(notes))


if __name__ == "__main__":
    main()
