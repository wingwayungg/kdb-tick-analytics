"""Chart style, New York times and the candle chart, for the notebooks."""
from datetime import datetime
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import numpy as np
import pandas as pd

ET = ZoneInfo("America/New_York")
UP, DOWN = "#089981", "#f23645"
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
STYLE = {"font.size": 9, "text.color": INK, "axes.labelcolor": MUTED,
         "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": "#c2c2c2",
         "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
         "grid.color": GRID, "axes.axisbelow": True, "axes.titleweight": "bold"}


def arrival(day, hhmm):
    return pd.Timestamp(datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=ET))


def local(times):
    """UTC times without a timezone, as New York times without one."""
    return pd.to_datetime(times).dt.tz_localize("UTC").dt.tz_convert(ET).dt.tz_localize(None)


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
