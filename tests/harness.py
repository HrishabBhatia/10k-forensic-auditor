"""Runs app.py with fake Yahoo, SEC and Anthropic clients, so the tests need no network or keys."""
import os, sys, types, runpy, contextlib, tempfile
os.environ.setdefault("FA_EAGER_TABS", "1")  # every report tab in one run (visitors get them on first open)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import fixtures as F
fake_yf = types.ModuleType("yfinance")
EMPTY = {"ZZZZ", "MSFTT", "BTC-USD", "GONEK", "FB", "NEWCO"}  # tickers with no statements (FB: renamed META)
NOQUOTE = {"ZZZZ", "MSFTT", "FB"}  # not a symbol Yahoo knows: no price either (GONEK keeps one: taken over)
class T:
    def __init__(s, t):
        s.t = t; bad = t == "BAD"
        if t in ("BANK", "LOSS", "SPY", "SLVT"):  # SLVT: a silver trust (an ETF that files 10-Ks)
            import fixtures_extra as X
            s.income_stmt, s.balance_sheet, s.cashflow = X.get("BANK" if t == "SLVT" else t)
            return
        s.income_stmt, s.balance_sheet, s.cashflow = ((F.bad_inc, F.bad_bal, F.bad_cf) if bad else (F.inc, F.bal, F.cf))
        if t in EMPTY: s.income_stmt = s.balance_sheet = s.cashflow = F.inc.iloc[0:0, 0:0]
    def _px(s):
        return 4.2 if s.t == "^TNX" else 0.92 if s.t.endswith("=X") else 970.5
    def history(s, **kw):  # daily bars: yesterday's regular-session close, then today's price
        import pandas as pd
        if s.t == "NOTIME" or s.t in NOQUOTE: return pd.DataFrame({"Close": []})  # no daily bars
        if kw.get("period") == "2y":  # two years of trading days: the market (SPY) plus 1.1x it and some noise
            import numpy as np, zlib
            days = pd.bdate_range(end=pd.Timestamp.now().normalize() - pd.Timedelta(days=1), periods=504)
            mkt = np.random.default_rng(7).normal(0.0004, 0.010, len(days))
            ret = mkt if s.t == "SPY" else 1.1 * mkt + np.random.default_rng(zlib.crc32(s.t.encode())).normal(0, 0.012, len(days))
            return pd.DataFrame({"Close": 100 * np.exp(np.cumsum(ret))}, index=days.tz_localize("America/New_York"))
        now = pd.Timestamp.now(tz="America/New_York")
        prev = 955.0 if s._px() == 970.5 else s._px()
        return pd.DataFrame({"Close": [prev, s._px()]}, index=pd.DatetimeIndex([now - pd.Timedelta(days=1), now]))
    def get_history_metadata(s):
        if s.t in NOQUOTE: return {}
        if s.t == "NOTIME":  # Yahoo drops the trade time; a last price survives
            return {"instrumentType": "EQUITY", "longName": "X", "regularMarketPrice": 19.31, "currency": "USD"}
        return {"instrumentType": {"SPY": "ETF", "SLVT": "ETF", "BTC-USD": "CRYPTOCURRENCY"}.get(s.t, "EQUITY"), "longName": "X",
                "regularMarketPrice": s._px(), "currency": "USD",
                                          # GONE stopped trading weeks ago (acquired); everyone else traded an hour ago
                                          "regularMarketTime": (__import__("pandas").Timestamp.now(tz="UTC")
                                                                - __import__("pandas").Timedelta(days=55 if s.t == "GONE" else 0, hours=1)
                                                                ).tz_convert("America/New_York")}
    def get_shares_full(s, start=None):  # share count for the market cap when the profile has none
        import pandas as pd
        if s.t == "NOCAP": raise KeyError("shares")  # Yahoo returns a price but its share-count lookup fails
        return pd.Series([430e9 / 970.5])
    def get_info(s):
        if s.t in ("FORN", "USCO"): raise RuntimeError("Yahoo profile blocked")  # currency/industry unknown to Yahoo
        if s.t == "SLVT": return {"longName": "Silver Trust", "financialCurrency": "USD", "sector": "Financial Services", "industry": "Asset Management"}
        if s.t == "BANK": return {"longName": "Big Bank Corp", "financialCurrency": "USD", "sector": "Financial Services", "industry": "Banks - Diversified"}
        if s.t == "REIT": return {"longName": "Shopping Center Trust", "financialCurrency": "USD", "sector": "Real Estate", "industry": "REIT - Retail"}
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
    if t == "NEWCO":  # listed and filing, but no full year of standard annual results yet (a new listing)
        raise ValueError("SEC filings don't tag annual net income and operating cash flow in a standard way")
    if t in EMPTY or t == "NOSEC":
        raise ValueError(f"{t} isn't in the SEC's list of US filers")  # the real message (forensics.sec_cik)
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
    if t == "BANK":  # a bank's own lines (interest income, costs, fee income), on its calendar years
        g = facts["facts"]["us-gaap"]
        for tag, vals in (("InterestIncomeExpenseNet", [66e9, 89e9, 92e9, 95e9]),
                          ("NoninterestExpense", [76e9, 87e9, 91e9, 95e9]),
                          ("NoninterestIncome", [62e9, 69e9, 84e9, 86e9])):
            g[tag] = {"units": {"USD": [{"start": f"{y}-01-01", "end": f"{y}-12-31", "val": v, "form": "10-K",
                                         "filed": f"{y + 1}-02-15"} for y, v in zip(range(2022, 2026), vals)]}}
        inc, bal, cf = forensics.statements_from_companyfacts(facts)
        inc.attrs["fin"] = forensics.fin_extras(facts, "USD")  # as the real sec_statements attaches them
        return inc, bal, cf, "BANK CORP"
    if t == "FORN":  # a euro filer: its XBRL carries euros, as the revenue-by-currency fake says
        for f in facts["facts"]["us-gaap"].values():
            if "USD" in f.get("units", {}):
                f["units"]["EUR"] = f["units"].pop("USD")
    return (*forensics.statements_from_companyfacts(facts), "COSTCO WHOLESALE CORP /NEW")
forensics.sec_statements = _fake_sec
_FORN = {"form": "20-F", "name": "FOREIGN CO NV", "industry": "Semiconductors", "sic": 3674, "financial": False}
_USCO = {"form": "10-K", "name": "US WHOLESALE CO", "industry": "Retail-Variety Stores", "sic": 5331, "financial": False}
_SECP = {"FORN": _FORN, "USCO": _USCO,  # banks and REITs carry their SEC industry codes, as the real ones do
         "BANK": {"form": "10-K", "name": "BANK CORP", "industry": "National Commercial Banks", "sic": 6021,
                  "financial": True},
         "REIT": {"form": "10-K", "name": "REIT INC", "industry": "Real Estate Investment Trusts", "sic": 6798,
                  "financial": forensics.sic_is_financial(6798)}}
forensics.sec_profile = lambda t, ua=None: dict(_SECP.get(t, {}))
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
    if t == "FORN":  # a foreign filer: results come on 6-K, which carries no item numbers
        return {"since": "2021-12-21", "files_8k": False, "events": [], "earnings": []}
    import pandas as pd  # earnings releases (8-K Item 2.02) every quarter
    _last = pd.Timestamp.now().normalize() - pd.Timedelta(days=40)
    return {"since": "2021-12-21", "files_8k": True, "events": [],
            "earnings": [(_last - pd.Timedelta(days=91 * k)).date().isoformat() for k in range(8)]}
forensics.sec_filing_events = _fake_events
# The SEC's ticker file: TMUSZ is T-Mobile's notes (same company as TMUS); NEWCO is listed but new; COST for the
# filing-alert link
_MAP = {"TMUS": 1283699, "TMUSZ": 1283699, "NEWCO": 9, "COST": 909832, "AAPL": 320193, "MSFT": 789019,
        "BANK": 70858, "REIT": 726728, "GOOGL": 1652044, "GOOG": 1652044}
forensics.sec_ticker_map = lambda ua=None: _MAP
forensics.sec_cik_tickers = lambda ua=None: {1283699: ("TMUS", "T-MOBILE US, INC."), 9: ("NEWCO", "NEWCO INC"),
                                             909832: ("COST", "COSTCO WHOLESALE CORP /NEW"),
                                             320193: ("AAPL", "Apple Inc."), 789019: ("MSFT", "MICROSOFT CORP")}
forensics.sec_revenue_by_currency = lambda t, ua=None: (
    {"EUR": {"2025-08-31": 275e9, "2024-09-01": 254e9, "2023-09-03": 242e9}, "USD": {"2025-08-31": 300e9}}
    if t == "FORN" else {})
# No saved leaderboard copy from GitHub unless a test serves one itself
os.environ.setdefault("LB_SNAPSHOT_URL", "")
runpy.run_path(os.path.join(ROOT, "app.py"), run_name="__main__")
