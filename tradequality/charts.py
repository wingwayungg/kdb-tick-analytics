"""Four charts of simulated orders in one image.

    python -m tradequality.charts 2026-12-23 AAPL:buy:150 MSFT:buy:60 --times 12:30
    python -m tradequality.charts --demo      # synthetic ticks, safe to publish

Each order is run at each time, as one trade and as a TWAP. Times are New York
time. The first order at the first time is the one drawn on the price chart.
Images of real data go to charts/, which is not in Git.
"""
import argparse
import tempfile
from contextlib import chdir
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from tradequality import synthetic, tca
from tradequality.simulate import order_arg, run

ET = ZoneInfo("America/New_York")
COLOR = {"immediate": "#257de0", "TWAP": "#f47230"}   # fixed across all charts
UP, DOWN = "#089981", "#f23645"
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
STYLE = {"font.size": 9, "text.color": INK, "axes.labelcolor": MUTED,
         "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": "#c2c2c2",
         "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
         "grid.color": GRID, "axes.axisbelow": True, "axes.titleweight": "bold"}


def arrival(day, hhmm):
    return pd.Timestamp(datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=ET))


def score_all(day, times, orders, slices, every):
    """One row per order, time and strategy."""
    return pd.concat([run(day, arrival(day, t), orders, slices, every).assign(time=t)
                      for t in times], ignore_index=True)


def local(times):
    """UTC times without a timezone, as New York times without one."""
    return pd.to_datetime(times).dt.tz_localize("UTC").dt.tz_convert(ET).dt.tz_localize(None)


def price_chart(ax, day, start, order, slices, every):
    sym, side, qty = order
    o = pd.DataFrame([{"orderid": 1, "sym": sym, "side": side, "qty": qty, "arrival": start}])
    t, qt = tca.trades(day, sym), tca.quotes(day, sym)
    fills = {name: tca.simulate(o, qt, n, every)
             for name, n in (("immediate", 1), ("TWAP", slices))}
    score = tca.score(o, fills["TWAP"], t, qt).iloc[0]

    first = start.tz_convert("UTC").tz_localize(None) - pd.Timedelta("1min")
    last = first + slices * pd.Timedelta(every) + pd.Timedelta("2min")
    trades, quotes = tca.clean(t).pd(), qt.pd()
    trades = trades[trades["time"].between(first, last)]
    quotes = quotes[quotes["time"].between(first, last)]
    ax.plot(local(trades["time"]), trades["price"], ".", ms=2, color="#b0b0b0", label="trades")
    ax.plot(local(quotes["time"]), (quotes["bid"] + quotes["ask"]) / 2, color=MUTED, lw=1,
            drawstyle="steps-post", label="mid quote")
    for name, size in (("TWAP", 55), ("immediate", 110)):
        f = fills[name]
        ax.scatter(local(f["time"]), f["price"], s=size, color=COLOR[name], edgecolor="white",
                   linewidth=1.5, zorder=3 if name == "TWAP" else 4,
                   marker="o" if name == "TWAP" else "D", label=f"{name} fill")
    for name, value, style in (("arrival", score["arrpx"], (0, (6, 4))),
                               ("VWAP", score["vwap"], (0, (2, 2)))):
        if not pd.isna(value):
            ax.axhline(value, color=INK, lw=1, ls=style, label=f"{name} {value:.2f}")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.set_title(f"Price and fills: {side} {qty} {sym}")
    ax.set_ylabel("Price ($)")
    ax.legend(fontsize=8, ncol=3, frameon=False, loc="upper center",
              bbox_to_anchor=(0.5, -0.07))


def candles(ax, vol, bars):
    """Hollow candles on `ax` and volume on `vol`, from the output of .tca.bars.

    Hollow: closed above its open; filled: at or below. Green: closed at or above the
    previous close; red: below. The first bar has none, so it uses its own open.
    """
    x = mdates.date2num(local(bars["time"]))
    width = 0.7 / (24 * 60)   # of a minute, in days
    before = bars["close"].shift().fillna(bars["open"])
    colors = np.where(bars["close"] >= before, UP, DOWN)
    low, high = bars[["open", "close"]].min(axis=1), bars[["open", "close"]].max(axis=1)
    # two wicks, so that no line crosses a hollow body
    ax.vlines(x, bars["low"], low, color=colors, lw=1)
    ax.vlines(x, high, bars["high"], color=colors, lw=1)
    ax.bar(x, high - low, width, bottom=low, edgecolor=colors, lw=1.2,
           color=np.where(bars["close"] > bars["open"], "none", colors))
    vol.bar(x, bars["volume"], width, color=colors, alpha=0.5)
    ax.set_ylabel("Price ($)")
    vol.set_ylabel("Volume")
    # autoscaling follows the bodies and can cut off the lowest wicks
    pad = 0.05 * (bars["high"].max() - bars["low"].min()) or 0.01
    ax.set_ylim(bars["low"].min() - pad, bars["high"].max() + pad)
    vol.xaxis.set_major_locator(mdates.AutoDateLocator())
    vol.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))


def histogram(ax, r):
    bins = np.histogram_bin_edges(r["slipbps"], bins=30)
    for name, c in COLOR.items():
        x = r.loc[r["strategy"] == name, "slipbps"]
        ax.hist(x, bins=bins, histtype="stepfilled", color=c, alpha=0.15)
        ax.hist(x, bins=bins, histtype="step", color=c, lw=2, label=name)
    ax.axvline(0, color=MUTED, lw=1)
    ax.set_title("Slippage against arrival price")
    ax.set_xlabel("bps (positive is a cost)")
    ax.set_ylabel("Orders")
    ax.legend(frameon=False)


def time_of_day(ax, r):
    mean = r.groupby(["time", "strategy"])["slipbps"].mean().unstack()
    for name, c in COLOR.items():
        ax.plot(mean.index, mean[name], "-o", color=c, lw=2, ms=6, mec="white", label=name)
    ax.axhline(0, color=MUTED, lw=1)
    ax.set_title("Average slippage by arrival time (New York)")
    ax.set_ylabel("bps")
    ax.set_xticks(range(len(mean)), mean.index, rotation=45 if len(mean) > 6 else 0, fontsize=8)
    ax.legend(frameon=False)


def by_stock(ax, r):
    g = r.groupby(["sym", "strategy"])["slipbps"]
    mean, sd = g.mean().unstack(), g.std().unstack()
    x = np.arange(len(mean))
    for name, offset in (("immediate", -0.17), ("TWAP", 0.17)):
        err = None if sd[name].isna().all() else sd[name]
        bars = ax.bar(x + offset, mean[name], 0.3, color=COLOR[name], label=name,
                      yerr=err, error_kw={"ecolor": INK, "elinewidth": 1, "capsize": 3})
        labels = ax.bar_label(bars, fmt="%+.2f", fontsize=8, padding=3, color=INK)
        for label in labels:   # beside the whisker, not on it
            label.set_position((12, 3))
    ax.axhline(0, color=MUTED, lw=1)
    ax.set_title("Immediate against TWAP: average slippage")
    ax.set_ylabel("bps (whisker: one standard deviation)" if sd.notna().any().any() else "bps")
    ax.set_xticks(x, mean.index)
    ax.legend(frameon=False)


def draw(day, times, orders, out, heading, slices=10, every="1min"):
    """Draw the image and return the scored rows. Call tca.open_db first and
    give `out` as an absolute path."""
    r = score_all(day, times, orders, slices, every)
    full = r[r["filled"] == r["qty"]]
    if len(full) == 0:
        raise SystemExit("No order was fully filled: are quotes saved for these times?")

    with plt.rc_context(STYLE):
        fig, axes = plt.subplots(2, 2, figsize=(12, 8.5), layout="constrained")
        price_chart(axes[0, 0], day, arrival(day, times[0]), orders[0], slices, every)
        histogram(axes[0, 1], full)
        time_of_day(axes[1, 0], full)
        by_stock(axes[1, 1], full)
        left_out = len(r) - len(full)
        note = f" {left_out} result(s) not fully filled are left out." if left_out else ""
        fig.suptitle(f"{heading}\n{len(full)} simulated results. Buys fill at the ask, sells at "
                     f"the bid; market impact is ignored.{note}", fontsize=11)
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, dpi=130)
        plt.close(fig)
    return r


def demo(out):
    """Charts from synthetic ticks: buys and sells every half hour."""
    times = [f"{m // 60:02}:{m % 60:02}" for m in range(9 * 60 + 45, 16 * 60, 30)]
    orders = [(sym, side, 100) for sym in synthetic.SYMBOLS for side in ("buy", "sell")]
    # q moves the process into the database, so come back before deleting it
    with tempfile.TemporaryDirectory() as db, chdir(Path.cwd()):
        synthetic.make(db)
        tca.open_db(db)
        draw(synthetic.DAY, times, orders, out,
             "SYNTHETIC ticks and SIMULATED orders: not market data, not a finding")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("day", nargs="?", help="New York trading date, YYYY-MM-DD")
    ap.add_argument("orders", nargs="*", type=order_arg, help="SYM:buy|sell:QTY")
    ap.add_argument("--times", default="12:30", help="arrival times, New York, comma-separated")
    ap.add_argument("--slices", type=int, default=10, help="number of TWAP slices")
    ap.add_argument("--db", default="db")
    ap.add_argument("--demo", action="store_true", help="use synthetic ticks")
    ap.add_argument("--out", help="image path")
    a = ap.parse_args()

    if a.demo:
        out = Path(a.out or "docs/synthetic-charts.png").resolve()
        demo(out)
    else:
        if not a.day or not a.orders:
            ap.error("give a day and at least one order, or use --demo")
        out = Path(a.out or f"charts/{a.day}.png").resolve()
        tca.open_db(a.db)
        draw(a.day, a.times.split(","), a.orders, out,
             f"SIMULATED orders on IBKR market data, {a.day}. Do not publish.", a.slices)
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
