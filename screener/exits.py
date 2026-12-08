"""Exit plans for buy calls.

Chosen from every buy call 2023-01 to 2026-12 (point-in-time data, entry at the
close of the call day, returns after ~0.9% round-trip costs), 17 exit rules
tested per call type:

  STRONG BUY (value dip, bear)   stop 3 ATR, target 6 ATR, max 60 sessions
                                 70% made money, avg +6.4%, win:loss 2.2, worst -17%
  BUY in a recovery (value dip)  stop 2 ATR, target 4 ATR, max 30 sessions
                                 49%, +1.6%, win:loss 1.7, worst -12%
  BUY, score-based (trend)       stop 3 ATR, no target, sell when the call turns
                                 EXIT, max 120 sessions: 39%, +1.8%, win:loss 2.0

Selling as soon as a call fell to REDUCE cut winners short for every type.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULT_PLANS = {
    "strong": {"label": "Strong buy: value dip", "stop_atr": 3.0, "target_atr": 6.0, "max_sessions": 60, "exit_on_call": None},
    "dip": {"label": "Buy: recovery value dip", "stop_atr": 2.0, "target_atr": 4.0, "max_sessions": 30, "exit_on_call": None},
    "trend": {"label": "Buy: trend", "stop_atr": 3.0, "target_atr": None, "max_sessions": 120, "exit_on_call": -2},
}


def plans(cfg: dict) -> dict:
    p = {k: dict(v) for k, v in DEFAULT_PLANS.items()}
    for k, v in ((cfg or {}).get("exit_plans") or {}).items():
        if k in p and isinstance(v, dict):
            p[k].update(v)
    return p


def plan_kind(code: float, regime: float, value_dip: bool | None = None) -> str | None:
    """Which exit plan applies to a buy call."""
    if code is None or code != code or code < 1:
        return None
    if code >= 2:
        return "strong"
    if value_dip or (value_dip is None and 0 < regime < 1):
        return "dip"
    return "trend"


def levels(entry: float, atr: float, plan: dict) -> tuple[float | None, float | None]:
    if not entry or atr != atr or atr is None:
        return None, None
    stop = entry - plan["stop_atr"] * atr
    tgt = entry + plan["target_atr"] * atr if plan.get("target_atr") else None
    return float(stop), (float(tgt) if tgt else None)


def follow(close: np.ndarray, code: np.ndarray | None, i0: int, entry: float, stop: float | None,
           target: float | None, plan: dict) -> dict:
    """Walk forward from the call day: which exit fired first, when, at what price."""
    n = len(close)
    last = min(i0 + int(plan["max_sessions"]), n - 1)
    for k in range(i0 + 1, last + 1):
        c = close[k]
        if c != c:
            continue
        if stop is not None and c <= stop:
            return {"state": "stop", "k": k, "price": float(c)}
        if target is not None and c >= target:
            return {"state": "target", "k": k, "price": float(c)}
        ex = plan.get("exit_on_call")
        if ex is not None and code is not None and code[k] == code[k] and code[k] <= ex:
            return {"state": "signal", "k": k, "price": float(c)}
    if i0 + int(plan["max_sessions"]) <= n - 1:
        seg = close[i0 + 1: last + 1]
        ok = np.where(seg == seg)[0]
        if len(ok):
            return {"state": "time", "k": i0 + 1 + int(ok[-1]), "price": float(seg[ok[-1]])}
    return {"state": "open", "k": None, "price": None}


def wide_plan(w: dict, regime: pd.Series, cfg: dict) -> dict[str, pd.DataFrame]:
    """Today's plan levels for every buy call (stop, target, sessions)."""
    P = plans(cfg)
    code, close, atr = w["stance_code"], w["close"], w["atr_14"]
    acc = w.get("accumulate")
    reg = regime.reindex(close.index)
    out = {k: pd.DataFrame(np.nan, index=close.index, columns=close.columns) for k in ("plan_stop", "plan_target", "plan_days")}
    kind = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    # today's call decides the plan for someone buying today; the plan of an
    # earlier buy is kept from its first day (export / call journal)
    strong = code >= 2
    dip = (code == 1) & ((acc > 0) if acc is not None else False)
    trend = (code == 1) & ~dip
    for t, (key, m) in enumerate((("strong", strong), ("dip", dip), ("trend", trend)), 1):
        p = P[key]
        out["plan_stop"] = out["plan_stop"].mask(m, close - p["stop_atr"] * atr)
        if p.get("target_atr"):
            out["plan_target"] = out["plan_target"].mask(m, close + p["target_atr"] * atr)
        out["plan_days"] = out["plan_days"].mask(m, float(p["max_sessions"]))
        kind = kind.mask(m, float(t))
    out["plan_type"] = kind          # 1 strong, 2 dip, 3 trend
    return out


PLAN_TYPES = {1: "strong", 2: "dip", 3: "trend"}
