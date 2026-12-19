import pandas as pd

from screener import brokers, corporate
from screener.sources.nepse_api import normalize_floorsheet, normalize_notices, resolve_date


def test_resolve_date_mixed_formats():
    ref = pd.Timestamp("2025-12-22")
    assert resolve_date("31/12/2025", ref) == "2025-12-31"        # dd/mm
    assert resolve_date("12/01/2026", ref) == "2026-01-12"        # dd/mm, not 1 Dec 2026
    assert resolve_date("11/25/2024", pd.Timestamp("2024-11-19")) == "2024-11-25"   # mm/dd
    assert resolve_date("12/20/2082", ref) is None                # Bikram Sambat year


def test_notices_and_calendar():
    recs = [{"companyNews": {"addedDate": "2026-12-10T10:00", "newsBody": "Fiscal Year: 2082-2083 ; AGM Date: 05/01/2027 ; Book Close Date: 26/12/2026 ; Cash Dividend: 10% ; Bonus Shares: 5%"}}]
    n = normalize_notices("ABC", "agm", recs)
    assert n.loc[0, "book_close"] == "2026-12-26" and n.loc[0, "agm_date"] == "2027-01-05"
    c = corporate.by_symbol(n, pd.Timestamp("2026-12-19"), {"ABC": 500.0})
    nx = c["ABC"]["next"]
    assert nx["days"] == 7 and abs(nx["cash_yield"] - 0.02) < 1e-9 and abs(nx["bonus_adj"] - (1 - 1 / 1.05)) < 1e-9
    assert corporate.calendar(c, 45)[0]["symbol"] == "ABC"


def test_broker_summary():
    fs = [{"stockSymbol": "A", "buyerMemberId": "1", "sellerMemberId": "2", "contractQuantity": 80, "contractAmount": 800, "businessDate": "2026-12-18"},
          {"stockSymbol": "A", "buyerMemberId": "3", "sellerMemberId": "2", "contractQuantity": 20, "contractAmount": 200, "businessDate": "2026-12-18"}]
    df = normalize_floorsheet(fs)
    s = brokers.summarize(df, {"1": "One"})
    w = s["A"]["w1"]
    assert w["volume"] == 100 and w["buyers"][0]["broker"] == "1" and w["buyers"][0]["name"] == "One"
    assert abs(w["accumulation"] - 1.0) < 1e-9 and abs(w["distribution"] - 1.0) < 1e-9
