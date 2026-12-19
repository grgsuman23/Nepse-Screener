"""Broker activity from the daily floorsheet (display only, not in the score).

NEPSE's floorsheet names the buying and selling broker of every trade, not the
client, so one broker's buying can be one institution or many small investors.
Collection started in Dec 2026; whether broker flow predicts returns on NEPSE is
to be tested once a few months of data exist."""
from __future__ import annotations

import numpy as np
import pandas as pd

WINDOWS = (1, 5, 20)


def summarize(fs: pd.DataFrame, names: dict, top: int = 3) -> dict[str, dict]:
    """symbol -> {"days": n, "w1"/"w5"/"w20": {...}} for the latest 1, 5 and 20 sessions."""
    if fs is None or fs.empty:
        return {}
    days = sorted(fs["date"].unique())
    out: dict[str, dict] = {}
    for k in WINDOWS:
        if len(days) < k:
            continue
        sub = fs[fs["date"].isin(days[-k:])]
        g = sub.groupby(["symbol", "broker"])[["buy_qty", "sell_qty", "buy_amt", "sell_amt"]].sum()
        g["net"] = g["buy_qty"] - g["sell_qty"]
        g["net_amt"] = g["buy_amt"] - g["sell_amt"]
        vol = g.groupby(level=0)["buy_qty"].sum()
        for sym, gg in g.groupby(level=0):
            v = float(vol.get(sym, 0))
            if v <= 0:
                continue
            gg = gg.droplevel(0)
            pos = gg[gg["net"] > 0].sort_values("net", ascending=False)
            neg = gg[gg["net"] < 0].sort_values("net")
            def rows(df):
                return [{"broker": b, "name": names.get(str(b), ""), "net": int(r["net"]),
                         "pct": round(float(r["net"]) / v, 4), "amt": int(r["net_amt"])} for b, r in df.head(top).iterrows()]
            top5_buy = gg["buy_qty"].nlargest(5).sum() / v
            top5_sell = gg["sell_qty"].nlargest(5).sum() / max(float(gg["sell_qty"].sum()), 1)
            rec = {"volume": int(v), "brokers": int(len(gg)),
                   # net shares taken by the five biggest net buyers, as a share of volume
                   "accumulation": round(float(pos["net"].head(5).sum()) / v, 4),
                   "distribution": round(float(-neg["net"].head(5).sum()) / v, 4),
                   "buy_conc": round(float(top5_buy), 4), "sell_conc": round(float(top5_sell), 4),
                   "buyers": rows(pos), "sellers": rows(neg)}
            out.setdefault(sym, {"days": len(days)})[f"w{k}"] = rec
    return out


def market_brokers(fs: pd.DataFrame, names: dict, k: int = 5, top: int = 10) -> dict:
    """Biggest net buying and selling brokers across the market, last k sessions (rupees)."""
    if fs is None or fs.empty:
        return {}
    days = sorted(fs["date"].unique())[-k:]
    sub = fs[fs["date"].isin(days)]
    g = sub.groupby("broker")[["buy_amt", "sell_amt"]].sum()
    g["net"] = g["buy_amt"] - g["sell_amt"]
    g["turnover"] = g["buy_amt"] + g["sell_amt"]
    f = lambda df: [{"broker": b, "name": names.get(str(b), ""), "net": int(r["net"]), "turnover": int(r["turnover"])}  # noqa: E731
                    for b, r in df.iterrows()]
    return {"sessions": len(days), "from": days[0], "to": days[-1],
            "buyers": f(g.sort_values("net", ascending=False).head(top)),
            "sellers": f(g.sort_values("net").head(top))}
