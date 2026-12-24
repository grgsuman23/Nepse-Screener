"""Official nepalstock.com data through the open-source `nepse` library
(github.com/basic-bgnr/NepseUnofficialApi), which handles NEPSE's token
scrambling. Prices from NEPSE are NOT adjusted for bonus/right shares —
see screener/adjust.py."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from ..utils import log, to_num

_FIELD_ALIASES = {
    "date": ["businessDate", "business_date", "date", "tradeDate"],
    "open": ["openPrice", "open", "openingPrice"],
    "high": ["highPrice", "high", "maxPrice"],
    "low": ["lowPrice", "low", "minPrice"],
    "close": ["closePrice", "close", "lastTradedPrice", "ltp", "closingPrice"],
    "volume": ["totalTradedQuantity", "totalTradeQuantity", "volume", "tradedQuantity"],
    "turnover": ["totalTradedValue", "totalTradeValue", "turnover", "amount"],
    "prev_close": ["previousDayClosePrice", "previousClose", "prevClose"],
    "symbol": ["symbol", "securitySymbol", "stockSymbol"],
}


def _pick(rec: dict, key: str):
    for k in _FIELD_ALIASES[key]:
        if k in rec and rec[k] not in (None, ""):
            return rec[k]
    return None


def normalize_records(records: list[dict], with_symbol: bool = False) -> pd.DataFrame:
    rows = []
    for r in records or []:
        d = _pick(r, "date")
        if d is None:
            continue
        row = {
            "date": pd.to_datetime(str(d)[:10], errors="coerce"),
            "open": to_num(_pick(r, "open")),
            "high": to_num(_pick(r, "high")),
            "low": to_num(_pick(r, "low")),
            "close": to_num(_pick(r, "close")),
            "volume": to_num(_pick(r, "volume")),
            "turnover": to_num(_pick(r, "turnover")),
            "prev_close": to_num(_pick(r, "prev_close")),
        }
        if with_symbol:
            row["symbol"] = str(_pick(r, "symbol") or "").upper()
        rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.dropna(subset=["date", "close"])
    df = df[df["close"] > 0]
    return df.sort_values("date").reset_index(drop=True)


class NepseApi:
    name = "nepse_api"

    def __init__(self):
        from nepse import Nepse  # imported lazily so the rest works without it

        self.n = Nepse()
        try:
            self.n.setTLSVerification(False)  # nepalstock.com's certificate chain is often broken
        except Exception:
            pass
        self._ids: dict[str, int] | None = None

    # ---------------- universe ----------------
    def universe(self) -> pd.DataFrame:
        companies = self.n.getCompanyList()
        rows = []
        for c in companies:
            rows.append(
                {
                    "symbol": str(c.get("symbol", "")).upper(),
                    "name": c.get("securityName") or c.get("companyName") or "",
                    "sector": c.get("sectorName") or "",
                    "instrument": c.get("instrumentType") or "",
                    "status": c.get("status") or "",
                    "security_id": c.get("id"),
                }
            )
        df = pd.DataFrame(rows)
        if "status" in df:
            df = df[(df["status"].astype(str).str.upper().isin(["A", "ACTIVE", ""]))]
        if "instrument" in df:
            ok = df["instrument"].astype(str).str.lower().str.contains("equ") | (df["instrument"] == "")
            df = df[ok]
        return df.drop_duplicates("symbol").reset_index(drop=True)

    # ---------------- history ----------------
    def history(self, symbol: str, start: date, end: date | None = None) -> pd.DataFrame:
        end = end or date.today()
        frames = []
        # The endpoint returns at most ~500 rows; walk the range in 1-year chunks.
        cur = start
        while cur <= end:
            chunk_end = min(end, cur + timedelta(days=365))
            data = self.n.getCompanyPriceVolumeHistory(symbol, cur, chunk_end)
            recs = data.get("content", data) if isinstance(data, dict) else data
            df = normalize_records(recs if isinstance(recs, list) else [])
            if not df.empty:
                frames.append(df)
            cur = chunk_end + timedelta(days=1)
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames).drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)

    # ---------------- end of day (all stocks, one call) ----------------
    def day(self, business_date: date | None = None) -> pd.DataFrame:
        bd = business_date or date.today()
        data = self.n.getPriceVolumeHistory(business_date=bd)
        recs = data.get("content", data) if isinstance(data, dict) else data
        df = normalize_records(recs if isinstance(recs, list) else [], with_symbol=True)
        return df

    # ---------------- live (during market hours) ----------------
    def live(self) -> pd.DataFrame:
        """Live market: one row per traded stock with the latest price.
        Falls back to today's price-volume table when the live feed is empty."""
        data = []
        for fn in ("getLiveMarket", "getPriceVolume"):
            try:
                data = getattr(self.n, fn)() or []
            except Exception as e:  # noqa: BLE001
                log.warning("NEPSE %s failed: %r", fn, e)
                data = []
            if isinstance(data, dict):
                data = data.get("content", [])
            if data:
                break
        rows = []
        for r in data:
            sym = str(_pick(r, "symbol") or "").upper()
            close = to_num(_pick(r, "close"))
            if not sym or not close or close != close:
                continue
            rows.append({"symbol": sym, "open": to_num(_pick(r, "open")), "high": to_num(_pick(r, "high")),
                         "low": to_num(_pick(r, "low")), "close": close, "volume": to_num(_pick(r, "volume")),
                         "turnover": to_num(_pick(r, "turnover")), "prev_close": to_num(_pick(r, "prev_close")),
                         "updated": r.get("lastUpdatedDateTime") or r.get("lastUpdatedTime")})
        return pd.DataFrame(rows)

    def index_live(self) -> dict | None:
        """Current NEPSE index value (live during the session)."""
        data = self.n.getNepseIndex() or []
        for r in data if isinstance(data, list) else []:
            name = str(r.get("index") or r.get("indexName") or "").strip().lower()
            if name in ("nepse index", "nepse"):
                cur = to_num(r.get("currentValue") or r.get("close"))
                return {"close": cur, "high": to_num(r.get("high")), "low": to_num(r.get("low")),
                        "prev_close": to_num(r.get("previousClose")), "time": r.get("generatedTime")}
        return None

    def market_open(self) -> bool | None:
        try:
            st = self.n.getMarketStatus() or {}
            return "OPEN" in str(st.get("isOpen", "")).upper()
        except Exception:  # noqa: BLE001
            return None

    def company_ids(self) -> dict[str, int]:
        return self.n.getCompanyIDKeyMap()

    def fiscal_reports(self, symbol: str, company_id: int | None = None) -> pd.DataFrame:
        """Every quarterly / annual report the company has filed with NEPSE
        (EPS, net worth per share, profit, filing date). History starts around
        2022 for most companies."""
        cid = company_id or self.company_ids().get(symbol)
        if cid is None:
            return pd.DataFrame()
        data = self.n.requestGETAPI(url=f"/api/nots/application/reports/{cid}")
        return normalize_reports(symbol, data if isinstance(data, list) else [])

    def notices(self, symbol: str, company_id: int | None = None) -> pd.DataFrame:
        """Dividend declarations and AGM / book-close notices the company has
        filed with NEPSE (history from about 2021)."""
        cid = company_id or self.company_ids().get(symbol)
        if cid is None:
            return pd.DataFrame()
        rows = []
        for kind in ("dividend", "agm"):
            data = self.n.requestGETAPI(url=f"/api/nots/application/{kind}/{cid}")
            rows.append(normalize_notices(symbol, kind, data if isinstance(data, list) else []))
        return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()

    def floorsheet(self) -> pd.DataFrame:
        """Every trade of the latest trading day (NEPSE serves no older days)."""
        import time
        base = f"{self.n.api_end_points['floor_sheet']}?&size=500&sort=contractId,desc"

        def page(k: int, tries: int = 6) -> dict:
            # NEPSE now and then answers a page with 404, 401 or an empty list; ask again
            last = None
            for t in range(tries):
                try:
                    r = self.n.requestPOSTAPI(url=base + (f"&page={k}" if k else ""),
                                              payload_generator=self.n.getPOSTPayloadIDForFloorSheet)
                    fs = r.get("floorsheets") if isinstance(r, dict) else None
                    if fs and fs.get("content"):
                        return fs
                    last = "empty page"
                except Exception as e:  # noqa: BLE001
                    last = repr(e)
                time.sleep(2 + 3 * t)
            raise RuntimeError(f"floorsheet page {k}: {last}")

        first = page(0)
        rows = list(first["content"])
        for k in range(1, int(first.get("totalPages") or 1)):
            rows += page(k)["content"]
        want = int(first.get("totalElements") or len(rows))
        rows = list({r.get("contractId", i): r for i, r in enumerate(rows)}.values())
        if len(rows) < 0.98 * want:   # never store a partial day
            raise RuntimeError(f"floorsheet incomplete: {len(rows)} of {want} trades")
        return normalize_floorsheet(rows)

    def index_history(self) -> pd.DataFrame:
        """NEPSE index daily graph -> DataFrame[date, close]."""
        data = self.n.getDailyNepseIndexGraph()
        rows = []
        for item in data or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                ts, val = item[0], item[1]
                d = pd.to_datetime(ts, unit="s" if ts > 1e9 and ts < 1e11 else "ms", errors="coerce")
                rows.append({"date": d.normalize(), "close": to_num(val)})
            elif isinstance(item, dict):
                rows.append({"date": pd.to_datetime(str(item.get("businessDate") or item.get("date"))[:10]),
                             "close": to_num(item.get("closingIndex") or item.get("close") or item.get("value"))})
        df = pd.DataFrame(rows).dropna()
        if df.empty:
            return df
        return df.groupby("date", as_index=False)["close"].last()


QUARTERS = {"First Quarter": 1, "Second Quarter": 2, "Third Quarter": 3, "Fourth Quarter": 4}


def normalize_reports(symbol: str, records: list[dict]) -> pd.DataFrame:
    """Flatten NEPSE fiscal-report filings into one row per filing.

    quarter 1-4 for quarterly reports, 5 for the audited annual report (it
    supersedes Q4 of the same fiscal year). `submitted` is the filing date, so
    a value can only be used from the next session on (point in time).
    EPS in quarterly reports is meant to be annualised, but some companies file
    the year-to-date figure instead; when profit and paid-up capital show that,
    it is annualised here (`eps_fixed` = 1)."""
    rows = []
    for r in records or []:
        fr = r.get("fiscalReport") or {}
        fy = fr.get("financialYear") or {}
        rt = (fr.get("reportTypeMaster") or {}).get("reportName") or ""
        qn = (fr.get("quarterMaster") or {}).get("quarterName")
        q = QUARTERS.get(qn, 5 if "Annual" in rt else None)
        docs = r.get("applicationDocumentDetailsList") or []
        sub = min((d.get("submittedDate") for d in docs if d.get("submittedDate")), default=None)
        if q is None or not sub or not fy.get("fromYear"):
            continue
        eps, bv = to_num(fr.get("epsValue")), to_num(fr.get("netWorthPerShare"))
        profit, paid = to_num(fr.get("profitAmount")), to_num(fr.get("paidUpCapital"))
        fixed = 0
        if q in (1, 2, 3) and eps == eps and profit == profit and paid == paid and paid > 0 and profit > 0 and eps > 0:
            ytd = profit / (paid / 100)
            ratio = eps / ytd
            if abs(ratio - 1) < abs(ratio - 4 / q) and abs(ratio - 1) < 0.25:
                eps, fixed = eps * 4 / q, 1
        rows.append({"symbol": symbol, "fy_start": str(fy.get("fromYear"))[:10], "fy": fy.get("fyNameNepali") or fy.get("fyName"),
                     "quarter": q, "report": rt, "eps": eps, "bvps": bv, "pe_reported": to_num(fr.get("peValue")),
                     "profit": profit, "paid_up": paid, "submitted": str(sub)[:10], "eps_fixed": fixed,
                     "status": r.get("applicationStatus")})
    return pd.DataFrame(rows)


NOTICE_COLS = ["symbol", "kind", "announced", "fiscal_year", "cash_pct", "bonus_pct", "book_close", "agm_date", "headline"]


def _clean_text(x) -> str:
    import html as _h
    import re as _re
    t = _re.sub(r"<[^>]+>", " ; ", str(x or ""))
    return _re.sub(r"\s+", " ", _h.unescape(t)).strip(" ;")


def resolve_date(text: str | None, ref: pd.Timestamp | None) -> str | None:
    """Notices mix dd/mm/yyyy and mm/dd/yyyy (and a few Bikram Sambat years).
    Pick the reading that falls closest after the notice date."""
    import re as _re
    if not text:
        return None
    m = _re.match(r"\s*(\d{1,4})[/\-](\d{1,2})[/\-](\d{1,4})", text)
    if not m:
        return None
    a, b, c = (int(x) for x in m.groups())
    if a > 1900:          # yyyy-mm-dd
        cands = [(a, b, c)]
    elif c > 2050 or c < 1990:   # Bikram Sambat or junk
        return None
    else:
        cands = [(c, b, a), (c, a, b)]   # dd/mm, mm/dd
    best = None
    for y, mo, d in cands:
        try:
            t = pd.Timestamp(year=y, month=mo, day=d)
        except ValueError:
            continue
        if ref is None or pd.isna(ref):
            best = best or t
            continue
        gap = (t - ref).days
        if -15 <= gap <= 240 and (best is None or abs(gap - 20) < abs((best - ref).days - 20)):
            best = t
    return best.strftime("%Y-%m-%d") if best is not None else None


def normalize_notices(symbol: str, kind: str, records: list[dict]) -> pd.DataFrame:
    import re as _re
    rows = []
    for r in records:
        cn = r.get("companyNews") or {}
        txt = _clean_text(cn.get("newsBody"))
        ann = pd.to_datetime(str(cn.get("addedDate") or "")[:10], errors="coerce")
        if pd.isna(ann):
            continue
        def grab(pat):
            m = _re.search(pat, txt, _re.I)
            return m.group(1) if m else None
        num = lambda v: float(v) if v not in (None, "") else None  # noqa: E731
        rows.append({
            "symbol": symbol, "kind": kind, "announced": ann.strftime("%Y-%m-%d"),
            "fiscal_year": grab(r"Fiscal Year:\s*([\d]{4}[\-/][\d]{2,4})"),
            "cash_pct": num(grab(r"Cash Dividend:\s*([\d.]+)")),
            "bonus_pct": num(grab(r"Bonus Shares?:\s*([\d.]+)")),
            "book_close": resolve_date(grab(r"Book Close Date:\s*([\d/\-]+)"), ann),
            "agm_date": resolve_date(grab(r"(?:AGM|SGM) Date:\s*([\d/\-]+)"), ann),
            "headline": _clean_text(cn.get("newsHeadline"))[:160],
        })
    return pd.DataFrame(rows, columns=NOTICE_COLS)


def normalize_floorsheet(records: list[dict]) -> pd.DataFrame:
    """Trades -> one row per stock and broker: shares and rupees bought and sold."""
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    df = df.rename(columns={"stockSymbol": "symbol", "contractQuantity": "qty", "contractAmount": "amt",
                            "buyerMemberId": "buyer", "sellerMemberId": "seller", "businessDate": "date"})
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce")
    df["amt"] = pd.to_numeric(df["amt"], errors="coerce")
    b = df.groupby(["date", "symbol", "buyer"])[["qty", "amt"]].sum().rename(columns={"qty": "buy_qty", "amt": "buy_amt"})
    s = df.groupby(["date", "symbol", "seller"])[["qty", "amt"]].sum().rename(columns={"qty": "sell_qty", "amt": "sell_amt"})
    b.index = b.index.set_names("broker", level=2)
    s.index = s.index.set_names("broker", level=2)
    out = b.join(s, how="outer").fillna(0).reset_index()
    out["broker"] = out["broker"].astype(str)
    names = {}
    for col, nm in (("buyer", "buyerBrokerName"), ("seller", "sellerBrokerName")):
        if nm in df:
            names.update(dict(zip(df[col].astype(str), df[nm])))
    out.attrs["brokers"] = names
    out.attrs["trades"] = len(df)
    return out


def try_create() -> NepseApi | None:
    try:
        return NepseApi()
    except Exception as e:
        log.warning("NEPSE API unavailable: %s", e)
        return None
