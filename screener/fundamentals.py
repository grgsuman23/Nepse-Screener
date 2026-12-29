"""Fundamental ratios, point-in-time joins and sector-relative valuation."""
from __future__ import annotations

import numpy as np
import pandas as pd

BASE_FIELDS = ["eps", "bvps", "div_pct", "bonus_pct", "shares_outstanding", "roe_reported", "npl", "car"]


def choose_mode(snapshots: pd.DataFrame, last_date: pd.Timestamp, mode: str, reports: pd.DataFrame | None = None) -> str:
    if mode != "auto":
        return mode
    if reports is not None and len(reports) and reports["symbol"].nunique() >= 50:
        return "reports"
    if snapshots is None or snapshots.empty:
        return "current_backfill"
    first = snapshots["snap_date"].min()
    return "point_in_time" if (last_date - first).days >= 365 else "current_backfill"


def _prep(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if "roe" in df:
        df["roe_reported"] = pd.to_numeric(df["roe"], errors="coerce")
        # sites publish ROE in % ; store as fraction
        df.loc[df["roe_reported"].abs() > 1.5, "roe_reported"] = df["roe_reported"] / 100
    for c in BASE_FIELDS:
        if c not in df:
            df[c] = np.nan
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def wide_base_fields(
    symbols: list[str], dates: pd.DatetimeIndex, latest: pd.DataFrame, snapshots: pd.DataFrame, mode: str,
    reports: pd.DataFrame | None = None, hydro: set | None = None, basis: str = "seasonal",
) -> dict[str, pd.DataFrame]:
    """Return {field: wide DataFrame(dates x symbols)} of raw fundamentals."""
    out = {f: pd.DataFrame(np.nan, index=dates, columns=symbols) for f in BASE_FIELDS}
    if mode == "reports":
        # EPS / net worth from NEPSE filings (point in time); everything else only
        # from the dates the screener actually recorded it (weekly snapshots).
        sn = snapshots_wide(symbols, dates, snapshots)
        rp = reports_wide(symbols, dates, reports, hydro=hydro, basis=basis)
        for f in BASE_FIELDS:
            out[f] = sn[f]
        out["eps"] = rp["eps"].fillna(sn["eps"])
        out["bvps"] = rp["bvps"].fillna(sn["bvps"])
        out["roe_reported"] = out["roe_reported"] * np.nan   # ROE = EPS / net worth, consistently
        return out
    if mode == "point_in_time" and snapshots is not None and len(snapshots):
        snaps = _prep(snapshots)
        for f in BASE_FIELDS:
            piv = snaps.pivot_table(index="snap_date", columns="symbol", values=f, aggfunc="last")
            piv = piv.reindex(columns=symbols)
            out[f] = piv.reindex(piv.index.union(dates)).sort_index().ffill().reindex(dates)
    elif latest is not None and len(latest):
        lat = _prep(latest).drop_duplicates("symbol").set_index("symbol")
        for f in BASE_FIELDS:
            vals = lat[f].reindex(symbols)
            out[f] = pd.DataFrame(np.tile(vals.to_numpy(), (len(dates), 1)), index=dates, columns=symbols)
    return out


# Share of a hydropower company's full-year profit earned by the end of Q1, Q2, Q3
# (median of NEPSE filings): Q1 is the monsoon, so "Q1 x 4" overstates it ~2.5 times.
HYDRO_SHARE = {1: 0.62, 2: 0.83, 3: 0.88}


def trailing_eps(cur, known: dict, hydro: bool = False) -> float:
    """Earnings per share of the last four quarters, from the filings known so far.

    `cur` is the latest filing (its EPS is annualised: YTD x 4 / quarter) and
    `known` maps (fiscal year, quarter) to the latest filing for that period.
    TTM = this year so far + last full year - the same quarters of last year,
    with last year's EPS restated for shares issued since. Without last year's
    filings, hydropower is scaled by its seasonal share; others stay annualised."""
    q, y = int(cur.quarter), cur.fy_start.year
    if q >= 4 or not cur.eps == cur.eps:
        return cur.eps

    def so_far(x):
        # losses are often filed as the year-to-date figure, not annualised
        sh = x.paid_up / 100 if x.paid_up == x.paid_up and x.paid_up > 0 else None
        if x.eps < 0 and sh and x.profit == x.profit and x.profit < 0 and abs(x.eps / (x.profit / sh) - 1) < 0.25:
            return x.eps
        return x.eps * q / 4
    ytd = so_far(cur)
    full, same = known.get((y - 1, 5)) or known.get((y - 1, 4)), known.get((y - 1, q))
    if full is not None and same is not None and full.eps == full.eps and same.eps == same.eps:
        def restate(x):
            r = x.paid_up / cur.paid_up if cur.paid_up and cur.paid_up > 0 and x.paid_up == x.paid_up else 1.0
            return x.eps * (r if 0.3 <= r <= 1 else 1.0)
        k = restate(same) / same.eps if same.eps else 1.0
        return ytd + restate(full) - so_far(same) * k
    return ytd / HYDRO_SHARE[q] if hydro and cur.eps > 0 else cur.eps


def reports_wide(symbols: list[str], dates: pd.DatetimeIndex, reports: pd.DataFrame,
                 max_age_days: int = 450, hydro: set | None = None, basis: str = "seasonal") -> dict[str, pd.DataFrame]:
    """Point-in-time EPS and net worth per share from NEPSE filings.

    On each date a company's figures are those of its most recent fiscal period
    among the reports filed *before* that date (a filing counts from the next
    session). A later-filed report for an older period (e.g. the audited annual
    report arriving after the next Q1) does not replace newer figures, but a
    revised filing for the same period does. Figures older than `max_age_days`
    are dropped."""
    out = {f: pd.DataFrame(np.nan, index=dates, columns=symbols) for f in ("eps", "bvps")}
    if reports is None or reports.empty:
        return out
    r = reports.copy()
    r["submitted"] = pd.to_datetime(r["submitted"], errors="coerce")
    r["fy_start"] = pd.to_datetime(r["fy_start"], errors="coerce")
    for c in ("paid_up", "profit"):
        if c not in r:
            r[c] = np.nan
    for c in ("eps", "bvps", "quarter", "paid_up", "profit"):
        r[c] = pd.to_numeric(r[c], errors="coerce")
    r = r.dropna(subset=["submitted", "fy_start", "quarter"])
    r = r[(r["eps"].abs() < 2000) | r["eps"].isna()]
    r.loc[(r["bvps"] <= 0) | (r["bvps"] > 10000), "bvps"] = np.nan
    r["period"] = r["fy_start"].dt.year * 10 + r["quarter"]
    col = {s_: j for j, s_ in enumerate(symbols)}
    E = out["eps"].to_numpy(copy=True)
    B = out["bvps"].to_numpy(copy=True)
    for sym, g in r.groupby("symbol"):
        j = col.get(sym)
        if j is None:
            continue
        g = g.sort_values(["submitted", "period"])
        best, events, known = None, [], {}
        for row in g.itertuples(index=False):
            if row.eps == row.eps:
                known[(row.fy_start.year, int(row.quarter))] = row
            if best is None or row.period >= best.period:
                best = row
            hyd = sym in (hydro or ())
            if basis == "ttm" or (basis == "ttm_hydro" and hyd):
                e = trailing_eps(best, known, hyd)
            elif basis == "seasonal" and hyd:      # hydropower: year to date / its usual share of the year
                e = trailing_eps(best, {}, True)
            else:
                e = best.eps
            events.append((row.submitted, e, best.bvps))
        for k, (sub, eps, bv) in enumerate(events):
            i0 = dates.searchsorted(sub, side="right")           # usable from the next session
            i1 = dates.searchsorted(events[k + 1][0], side="right") if k + 1 < len(events) else len(dates)
            i_age = dates.searchsorted(sub + pd.Timedelta(days=max_age_days), side="right")
            i1 = min(i1, i_age)
            if i0 < i1:
                E[i0:i1, j] = eps
                B[i0:i1, j] = bv
    out["eps"] = pd.DataFrame(E, index=dates, columns=symbols)
    out["bvps"] = pd.DataFrame(B, index=dates, columns=symbols)
    return out


def profit_growth_wide(symbols: list[str], dates: pd.DatetimeIndex, reports: pd.DataFrame,
                       max_age_days: int = 200) -> pd.DataFrame:
    """Profit so far this fiscal year against the same quarters of last year (0.2 = +20%),
    point in time. Comparing like quarters removes any season."""
    E = np.full((len(dates), len(symbols)), np.nan)
    col = {s_: j for j, s_ in enumerate(symbols)}
    if reports is None or reports.empty:
        return pd.DataFrame(E, index=dates, columns=symbols)
    r = reports.copy()
    for c in ("submitted", "fy_start"):
        r[c] = pd.to_datetime(r[c], errors="coerce")
    r = r.dropna(subset=["submitted", "fy_start", "quarter", "profit"]).sort_values("submitted")
    for sym, g in r.groupby("symbol"):
        j = col.get(sym)
        if j is None:
            continue
        known, best = {}, -1
        for x in g.itertuples(index=False):
            y, q = x.fy_start.year, int(x.quarter)
            known[(y, q)] = x.profit
            period, prev = y * 10 + q, known.get((y - 1, q))
            if period < best or not prev:
                continue
            best = period
            i0 = dates.searchsorted(x.submitted, side="right")
            i1 = dates.searchsorted(x.submitted + pd.Timedelta(days=max_age_days), side="right")
            E[i0:, j] = np.nan
            E[i0:i1, j] = np.clip((x.profit - prev) / abs(prev), -2, 3)
    return pd.DataFrame(E, index=dates, columns=symbols)


def snapshots_wide(symbols: list[str], dates: pd.DatetimeIndex, snapshots: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Fields as recorded by the weekly snapshots, carried forward; NaN before the first snapshot."""
    out = {f: pd.DataFrame(np.nan, index=dates, columns=symbols) for f in BASE_FIELDS}
    if snapshots is None or snapshots.empty:
        return out
    snaps = _prep(snapshots)
    for f in BASE_FIELDS:
        piv = snaps.pivot_table(index="snap_date", columns="symbol", values=f, aggfunc="last").reindex(columns=symbols)
        out[f] = piv.reindex(piv.index.union(dates)).sort_index().ffill().reindex(dates)
    return out


def derive(close: pd.DataFrame, base: dict[str, pd.DataFrame], face_value: float = 100) -> dict[str, pd.DataFrame]:
    eps, bvps = base["eps"], base["bvps"]
    f = {}
    f["eps"], f["bvps"] = eps, bvps
    f["pe"] = (close / eps).where(eps > 0)
    f["pbv"] = (close / bvps).where(bvps > 0)
    roe = (eps / bvps).where(bvps > 0)
    f["roe"] = base["roe_reported"].fillna(roe) if "roe_reported" in base else roe
    f["earnings_yield"] = eps / close
    f["div_yield"] = (base["div_pct"] / 100 * face_value) / close
    f["bonus_pct"] = base["bonus_pct"]
    g = np.sqrt((22.5 * eps * bvps).where((eps > 0) & (bvps > 0)))
    f["graham"] = g
    f["graham_discount"] = g / close - 1
    f["mcap"] = close * base["shares_outstanding"]
    f["npl"], f["car"] = base["npl"], base["car"]
    return f


def sector_relative(fields: dict[str, pd.DataFrame], sectors: dict[str, str]) -> dict[str, pd.DataFrame]:
    """Sector medians and within-sector percentiles (per date)."""
    cols = fields["pe"].columns
    out = {k: pd.DataFrame(np.nan, index=fields["pe"].index, columns=cols) for k in
           ("pe_vs_sector", "pbv_vs_sector", "sector_pe_median", "sector_pbv_median",
            "pe_pct_sector", "pbv_pct_sector", "dy_pct_sector", "graham_pct_sector", "roe_pct_sector")}
    by_sector: dict[str, list[str]] = {}
    for s in cols:
        by_sector.setdefault(sectors.get(s) or "Others", []).append(s)
    for sec, syms in by_sector.items():
        pe, pbv = fields["pe"][syms], fields["pbv"][syms]
        pe_med = pe.median(axis=1)
        pbv_med = pbv.median(axis=1)
        out["sector_pe_median"][syms] = np.repeat(pe_med.to_numpy()[:, None], len(syms), axis=1)
        out["sector_pbv_median"][syms] = np.repeat(pbv_med.to_numpy()[:, None], len(syms), axis=1)
        out["pe_vs_sector"][syms] = pe.div(pe_med, axis=0)
        out["pbv_vs_sector"][syms] = pbv.div(pbv_med, axis=0)
        # lower P/E & P/B = better -> rank descending
        out["pe_pct_sector"][syms] = (-pe).rank(axis=1, pct=True)
        out["pbv_pct_sector"][syms] = (-pbv).rank(axis=1, pct=True)
        out["dy_pct_sector"][syms] = fields["div_yield"][syms].rank(axis=1, pct=True)
        out["graham_pct_sector"][syms] = fields["graham_discount"][syms].rank(axis=1, pct=True)
        roe = fields["roe"][syms].where(fields["eps"][syms] > 0)
        out["roe_pct_sector"][syms] = roe.rank(axis=1, pct=True)
    # loss-makers get the worst value percentile instead of being ignored
    loss = fields["eps"] <= 0
    for k in ("pe_pct_sector", "roe_pct_sector"):
        out[k] = out[k].mask(loss, 0.0)
    return out
