"""Plain pandas version of .tca.score, written separately so the tests can
check the q code against it. Slow on purpose: one order at a time."""
import numpy as np
import pandas as pd

EXCLUDED = set("47VWBCNRHPMQ")


def is_clean(cond):
    return not (set(cond) & EXCLUDED)


def compare(t):
    c = t[t["cond"].map(is_clean)]
    vwap = lambda x: (x["price"] * x["size"]).sum() / x["size"].sum()
    return {"raw": vwap(t), "clean": vwap(c),
            "volume": int(t["size"].sum()), "cleanvolume": int(c["size"].sum())}


def gaps(t):
    s = t["time"].sort_values().reset_index(drop=True)
    long = s.diff() > pd.Timedelta("60s")
    return pd.DataFrame({"start": s.shift()[long].to_list(), "end": s[long].to_list()})


def check(t):
    s = t["time"].sort_values()
    out = {"rows": len(t), "start": s.min(), "end": s.max(), "gaps": len(gaps(t)),
           "maxgap": s.diff().max(), "dups": int(t.duplicated().sum())}
    if "bid" in t:
        ok = (t["bid"] > 0) & (t["ask"] > 0)
        out.update(crossed=int((ok & (t["bid"] > t["ask"])).sum()),
                   locked=int((ok & (t["bid"] == t["ask"])).sum()),
                   badprice=int((~ok).sum()))
    return out


def simulate(orders, qt, slices=1, every="1min"):
    qt = qt[(qt["bid"] > 0) & (qt["ask"] >= qt["bid"])]
    qt = qt.sort_values(["sym", "time"], kind="stable")
    out = []
    for o in orders.itertuples():
        if o.side not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        base, extra = divmod(o.qty, slices)
        for k in range(slices):
            size = base + (1 if k < extra else 0)
            when = o.arrival + k * pd.Timedelta(every)
            second = when.floor("s")
            before = qt[(qt["sym"] == o.sym) & (qt["time"] < second)]
            if not size or not len(before) or second - before["time"].iloc[-1] > pd.Timedelta("60s"):
                continue
            price = before["ask" if o.side == "buy" else "bid"].iloc[-1]
            out.append({"orderid": o.orderid, "time": when, "price": price, "size": size})
    return pd.DataFrame(out, columns=["orderid", "time", "price", "size"])


def summary(results):
    out = []
    for strategy, g in results.groupby("strategy"):
        a = g[g["cost"].notna()]
        v = g[g["vwapbps"].notna()]
        value = (a["filled"] * a["arrpx"]).sum()
        weight = v["filled"] * v["vwap"]
        out.append({
            "strategy": strategy, "orders": len(a), "filled": int(a["filled"].sum()),
            "cost": a["cost"].sum() if len(a) else np.nan,
            "slipbps": 1e4 * a["cost"].sum() / value if len(a) else np.nan,
            "vwaporders": len(v),
            "vwapbps": (v["vwapbps"] * weight).sum() / weight.sum() if len(v) else np.nan,
        })
    return pd.DataFrame(out)


def score(orders, fills, t, qt=None):
    t = t[t["cond"].map(is_clean)].sort_values(["sym", "time"], kind="stable")
    if qt is not None:
        qt = qt[(qt["bid"] > 0) & (qt["ask"] >= qt["bid"])]
        qt = qt.sort_values(["sym", "time"], kind="stable")
    out = []
    for o in orders.itertuples():
        if o.side not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        sign = 1 if o.side == "buy" else -1
        f = fills[fills["orderid"] == o.orderid]
        avgpx = (f["price"] * f["size"]).sum() / f["size"].sum() if len(f) else np.nan
        start = o.arrival.floor("s")

        arrpx, src = np.nan, "none"
        before = t[(t["sym"] == o.sym) & (t["time"] < start)]
        if len(before):
            arrpx, src = before["price"].iloc[-1], "last_trade"
        if qt is not None:
            q = qt[(qt["sym"] == o.sym) & (qt["time"] < start)]
            if len(q):
                arrpx, src = (q["bid"].iloc[-1] + q["ask"].iloc[-1]) / 2, "mid"

        vwap = np.nan
        if len(f) > 1:
            w = t[(t["sym"] == o.sym) & t["time"].between(start, f["time"].max())]
            if len(w):
                vwap = (w["price"] * w["size"]).sum() / w["size"].sum()
        out.append({
            "orderid": o.orderid, "avgpx": avgpx, "arrpx": arrpx, "arrsrc": src, "vwap": vwap,
            "slipbps": 1e4 * sign * (avgpx - arrpx) / arrpx,
            "vwapbps": 1e4 * sign * (avgpx - vwap) / vwap,
            "cost": sign * f["size"].sum() * (avgpx - arrpx),
        })
    return pd.DataFrame(out)
