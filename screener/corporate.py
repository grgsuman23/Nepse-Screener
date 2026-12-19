"""Dividend, AGM and book-close calendar from NEPSE notices."""
from __future__ import annotations

import numpy as np
import pandas as pd


def by_symbol(notices: pd.DataFrame, today: pd.Timestamp, close: dict | None = None,
              face_value: float = 100.0) -> dict[str, dict]:
    """symbol -> {"next": upcoming book close, "history": dividend declarations}."""
    if notices is None or notices.empty:
        return {}
    n = notices.copy()
    for c in ("announced", "book_close", "agm_date"):
        n[c] = pd.to_datetime(n[c], errors="coerce")
    out: dict[str, dict] = {}
    for sym, g in n.groupby("symbol"):
        rec: dict = {}
        # the last price date is a trading day already settled, so only later book closes count
        up = g[(g["book_close"] > today.normalize())].sort_values("book_close")
        if len(up):
            r = up.iloc[0]
            cash, bonus = _num(r["cash_pct"]), _num(r["bonus_pct"])
            # fill cash / bonus from the matching dividend declaration when the AGM notice omits them
            if cash is None and bonus is None:
                d = g[(g["kind"] == "dividend") & (g["announced"] <= r["book_close"])].sort_values("announced")
                if len(d) and (r["book_close"] - d["announced"].iloc[-1]).days < 200:
                    cash, bonus = _num(d["cash_pct"].iloc[-1]), _num(d["bonus_pct"].iloc[-1])
            px = (close or {}).get(sym)
            cash_rs = cash * face_value / 100 if cash else None
            rec["next"] = {"book_close": r["book_close"].strftime("%Y-%m-%d"),
                           "agm_date": r["agm_date"].strftime("%Y-%m-%d") if pd.notna(r["agm_date"]) else None,
                           "announced": r["announced"].strftime("%Y-%m-%d"),
                           "days": int((r["book_close"] - today.normalize()).days),
                           "cash_pct": cash, "bonus_pct": bonus, "cash_rs": cash_rs,
                           "cash_yield": (cash_rs / px) if cash_rs and px else None,
                           "bonus_adj": (1 - 1 / (1 + bonus / 100)) if bonus else None,
                           "fiscal_year": r["fiscal_year"] if isinstance(r["fiscal_year"], str) else None}
        d = g[g["kind"] == "dividend"].sort_values("announced", ascending=False)
        d = d.drop_duplicates("fiscal_year") if d["fiscal_year"].notna().any() else d
        hist = [{"announced": r["announced"].strftime("%Y-%m-%d"),
                 "fiscal_year": r["fiscal_year"] if isinstance(r["fiscal_year"], str) else None,
                 "cash_pct": _num(r["cash_pct"]), "bonus_pct": _num(r["bonus_pct"])} for _, r in d.head(6).iterrows()]
        if hist:
            rec["history"] = hist
        bc = g.dropna(subset=["book_close"]).sort_values("book_close", ascending=False)
        bc = bc[bc["book_close"] <= today.normalize()]
        if len(bc):
            rec["last_book_close"] = bc["book_close"].iloc[0].strftime("%Y-%m-%d")
        if rec:
            out[sym] = rec
    return out


def calendar(corp: dict[str, dict], days: int = 45) -> list[dict]:
    rows = [{"symbol": s, **v["next"]} for s, v in corp.items() if v.get("next") and v["next"]["days"] <= days]
    return sorted(rows, key=lambda r: (r["book_close"], r["symbol"]))


def _num(v):
    try:
        f = float(v)
        return None if np.isnan(f) else round(f, 4)
    except (TypeError, ValueError):
        return None
