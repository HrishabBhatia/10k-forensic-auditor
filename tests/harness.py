"""Runs app.py with fake Yahoo, SEC and Anthropic clients, so the tests need no network or keys."""
import os, sys, types, runpy, contextlib, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import fixtures as F
fake_yf = types.ModuleType("yfinance")
EMPTY = {"ZZZZ", "MSFTT", "BTC-USD"}  # tickers with no statements
class T:
    def __init__(s, t):
        s.t = t; bad = t == "BAD"
        if t in ("BANK", "LOSS", "SPY"):
            import fixtures_extra as X
            s.income_stmt, s.balance_sheet, s.cashflow = X.get(t)
            return
        s.income_stmt, s.balance_sheet, s.cashflow = ((F.bad_inc, F.bad_bal, F.bad_cf) if bad else (F.inc, F.bal, F.cf))
        if t in EMPTY: s.income_stmt = s.balance_sheet = s.cashflow = F.inc.iloc[0:0, 0:0]
    def history(s, **kw):
        import pandas as pd
        if s.t == "NOTIME": return pd.DataFrame({"Close": []})  # no daily bars: stopped trading
        return pd.DataFrame({"Close": [970.5]}, index=pd.DatetimeIndex([pd.Timestamp.now(tz="America/New_York")]))
    def get_history_metadata(s):
        if s.t == "NOTIME": return {"instrumentType": "EQUITY", "longName": "X"}  # Yahoo drops the trade time
        return {"instrumentType": {"SPY": "ETF", "BTC-USD": "CRYPTOCURRENCY"}.get(s.t, "EQUITY"), "longName": "X",
                                          # GONE stopped trading weeks ago (acquired); everyone else traded an hour ago
                                          "regularMarketTime": (__import__("pandas").Timestamp.now(tz="UTC")
                                                                - __import__("pandas").Timedelta(days=55 if s.t == "GONE" else 0, hours=1)
                                                                ).tz_convert("America/New_York")}
    def get_info(s):
        if s.t in ("FORN", "USCO"): raise RuntimeError("Yahoo profile blocked")  # currency/industry unknown to Yahoo
        if s.t == "BANK": return {"longName": "Big Bank Corp", "financialCurrency": "USD", "sector": "Financial Services", "industry": "Banks - Diversified"}
        if s.t == "INFOCAP":  # the profile carries the whole company's market cap (all share classes)
            return {"longName": "Two Class Corp", "financialCurrency": "USD", "sector": "Consumer Defensive",
                    "industry": "Discount Stores", "industryKey": "discount-stores", "marketCap": 612e9, "currency": "USD"}
        return {"longName": "Test Wholesale Corp", "financialCurrency": "USD", "sector": "Consumer Defensive", "industry": "Discount Stores",
                "industryKey": "discount-stores"}
    @property
    def insider_purchases(s):
        import pandas as pd
        if s.t != "COST": raise RuntimeError("no insider data")
        return pd.DataFrame({"Insider Purchases Last 6m": ["Purchases", "Sales", "Net Shares Purchased (Sold)",
                                                           "Total Insider Shares Held", "% Net Shares Purchased (Sold)"],
                             "Shares": [12000, 450000, -438000, 2.1e6, -0.17], "Trans": [3, 25, 28, None, None]})
    @property
    def funds_data(s):
        import pandas as pd
        if s.t != "SPY": raise RuntimeError("not a fund")
        return types.SimpleNamespace(top_holdings=pd.DataFrame(
            {"Name": ["NVIDIA Corp", "Microsoft Corp", "Apple Inc", "Berkshire Hathaway Inc Class B"],
             "Holding Percent": [0.07, 0.065, 0.06, 0.02]}, index=["NVDA", "MSFT", "AAPL", "BRK.B"]))
    @property
    def fast_info(s):
        if s.t == "NOTIME":  # delisted: a last price survives, the previous close doesn't
            class _Gone:
                last_price, currency, market_cap, previous_close = 19.31, "USD", 37e9, 19.31
                @property
                def regular_market_previous_close(self): raise KeyError("regularMarketPreviousClose")
            return _Gone()
        if s.t == "NOCAP":  # Yahoo returns a price but its share-count lookup fails
            class _FI:
                last_price, currency, regular_market_previous_close, previous_close = 970.5, "USD", 955.0, 900.0
                @property
                def market_cap(self): raise KeyError("shares")
            return _FI()
        return types.SimpleNamespace(last_price=4.2 if s.t=="^TNX" else 0.92 if s.t.endswith("=X") else 970.5, market_cap=430e9, currency="USD",
                                     regular_market_previous_close=955.0, previous_close=900.0)
fake_yf.Ticker = T
class Industry:  # Yahoo's top companies per industry, for the Compare tab's suggestions
    def __init__(s, key): s.key = key
    @property
    def top_companies(s):
        import pandas as pd
        return pd.DataFrame({"name": ["Walmart Inc.", "Costco Wholesale Corp", "Target Corp", "BJ's Wholesale Club",
                                      "ZZZZ Holdings"], "rating": [None] * 5, "market weight": [0.5, 0.3, 0.1, 0.05, 0.01]},
                            index=pd.Index(["WMT", "COST", "TGT", "BJ", "ZZZZ"], name="symbol"))
fake_yf.Industry = Industry
def _download(tickers, **kw):
    import numpy as np, pandas as pd
    idx = pd.bdate_range(end="2026-12-16", periods=22)
    rng = np.random.default_rng(7)
    data = {("Close", t): 100 * np.cumprod(1 + rng.normal(0.002, 0.015, len(idx))) for t in tickers}
    df = pd.DataFrame(data, index=idx); df.columns = pd.MultiIndex.from_tuples(df.columns); return df
fake_yf.download = _download
sys.modules["yfinance"] = fake_yf
import anthropic
class FakeStream:
    text_stream = iter(["**Bottom line.** Cash backs profit. ", "\n\n## 1. Numbers vs. Narrative\nFine.\n\n## 4. Management Candor Score\n**Score: 7/10**"])
    def __enter__(s): return s
    def __exit__(s, *a): return False
class FakeClient:
    def __init__(s, api_key): s.messages = types.SimpleNamespace(stream=lambda **kw: (open(os.path.join(tempfile.gettempdir(), "auditor_prompt.json"),"w").write(__import__("json").dumps(kw)), FakeStream())[1])
CAPTURE = {}
anthropic.Anthropic = FakeClient
import forensics, sec_fixture
def _fake_sec(t, ua=None):
    if t in EMPTY or t == "NOSEC":
        raise RuntimeError(f"No SEC filer found for ticker {t}")
    if t == "SPY":
        raise RuntimeError("404 Client Error: Not Found for url: https://data.sec.gov/api/xbrl/companyfacts/CIK0000884394.json")
    facts = sec_fixture.load()
    if t == "QTR":  # a first-quarter 10-Q filed after the FY2026 10-K (year to date and the same weeks a year earlier)
        g = facts["facts"]["us-gaap"]
        for tag, now, before in (("NetIncomeLoss", 2_020e6, 1_800e6), ("Revenues", 67_000e6, 62_000e6),
                                 ("NetCashProvidedByUsedInOperatingActivities", 4_100e6, 3_300e6),
                                 ("PaymentsToAcquirePropertyPlantAndEquipment", 1_300e6, 1_250e6),
                                 ("DepreciationDepletionAndAmortization", 650e6, 600e6)):
            g[tag]["units"]["USD"] += [
                {"start": "2026-08-31", "end": "2026-11-22", "val": now, "form": "10-Q", "filed": "2026-12-17"},
                {"start": "2025-09-01", "end": "2025-11-23", "val": before, "form": "10-Q", "filed": "2026-12-17"}]
        g["Revenues"]["units"]["USD"].append(  # this fixture's revenue line stops at FY2025: add FY2026
            {"start": "2025-09-01", "end": "2026-08-30", "val": 280_000e6, "form": "10-K", "filed": "2026-10-07"})
        g["IncreaseDecreaseInInventories"] = {"units": {"USD": [  # working capital, so owner earnings can be shown
            {"start": "2025-09-01", "end": "2026-08-30", "val": 1_100e6, "form": "10-K", "filed": "2026-10-07"},
            {"start": "2026-08-31", "end": "2026-11-22", "val": 2_400e6, "form": "10-Q", "filed": "2026-12-17"},
            {"start": "2025-09-01", "end": "2025-11-23", "val": 2_100e6, "form": "10-Q", "filed": "2026-12-17"}]}}
    return (*forensics.statements_from_companyfacts(facts), "COSTCO WHOLESALE CORP /NEW")
forensics.sec_statements = _fake_sec
_FORN = {"form": "20-F", "name": "FOREIGN CO NV", "industry": "Semiconductors", "sic": 3674, "financial": False}
_USCO = {"form": "10-K", "name": "US WHOLESALE CO", "industry": "Retail-Variety Stores", "sic": 5331, "financial": False}
forensics.sec_profile = lambda t, ua=None: dict(_FORN) if t == "FORN" else dict(_USCO) if t == "USCO" else {}
# Peers by SEC industry code, for companies Yahoo can't place in an industry
forensics.sec_sic_peers = lambda t, ua=None, n=8, subject_revenue=None: (
    [("WMT", "Walmart Inc."), ("TGT", "Target Corp"), ("BJ", "BJ's Wholesale Club"), ("USCO", "US Wholesale")]
    if t in ("USCO", "FORN") else [])
# SEC revenue for FORN: EUR matches the statements in three years; USD (a convenience translation) is 9% off in one
# Filing record: BAD restated and filed late; everyone else is clean
def _fake_events(t, ua=None):
    if t == "BAD":
        return {"since": "2021-12-21", "files_8k": True, "events": [
            {"kind": "restate", "form": "8-K", "date": "2026-03-02", "url": "https://www.sec.gov/x"},
            {"kind": "late", "form": "NT 10-K", "date": "2026-02-27", "url": "https://www.sec.gov/y"}]}
    if t in EMPTY or t == "SPY":
        raise RuntimeError("not an SEC filer")
    return {"since": "2021-12-21", "files_8k": True, "events": []}
forensics.sec_filing_events = _fake_events
forensics.sec_revenue_by_currency = lambda t, ua=None: (
    {"EUR": {"2025-08-31": 275e9, "2024-09-01": 254e9, "2023-09-03": 242e9}, "USD": {"2025-08-31": 300e9}}
    if t == "FORN" else {})
# No saved leaderboard copy from GitHub unless a test serves one itself
os.environ.setdefault("LB_SNAPSHOT_URL", "")
runpy.run_path(os.path.join(ROOT, "app.py"), run_name="__main__")
