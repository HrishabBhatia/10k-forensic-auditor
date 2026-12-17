"""Runs app.py with fake Yahoo, SEC and Anthropic clients, so the tests need no network or keys."""
import os, sys, types, runpy, contextlib, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import fixtures as F
fake_yf = types.ModuleType("yfinance")
class T:
    def __init__(s, t):
        s.t = t; bad = t == "BAD"
        if t in ("BANK", "LOSS", "SPY"):
            import fixtures_extra as X
            s.income_stmt, s.balance_sheet, s.cashflow = X.get(t)
            return
        s.income_stmt, s.balance_sheet, s.cashflow = ((F.bad_inc, F.bad_bal, F.bad_cf) if bad else (F.inc, F.bal, F.cf))
        if t == "ZZZZ": s.income_stmt = s.balance_sheet = s.cashflow = F.inc.iloc[0:0, 0:0]
    def get_history_metadata(s): return {"instrumentType": "ETF" if s.t == "SPY" else "EQUITY", "longName": "X",
                                          "regularMarketTime": __import__("pandas").to_datetime(1797454800, unit="s", utc=True).tz_convert("America/New_York")}
    def get_info(s):
        if s.t == "BANK": return {"longName": "Big Bank Corp", "financialCurrency": "USD", "sector": "Financial Services", "industry": "Banks - Diversified"}
        return {"longName": "Test Wholesale Corp", "financialCurrency": "USD", "sector": "Consumer Defensive", "industry": "Discount Stores"}
    @property
    def fast_info(s): return types.SimpleNamespace(last_price=4.2 if s.t=="^TNX" else 970.5, market_cap=430e9, currency="USD",
                                                       regular_market_previous_close=955.0, previous_close=900.0)
fake_yf.Ticker = T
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
    if t == "ZZZZ":
        raise RuntimeError("No SEC filer found for ticker ZZZZ")
    if t == "SPY":
        raise RuntimeError("404 Client Error: Not Found for url: https://data.sec.gov/api/xbrl/companyfacts/CIK0000884394.json")
    return (*forensics.statements_from_companyfacts(sec_fixture.load()), "COSTCO WHOLESALE CORP /NEW")
forensics.sec_statements = _fake_sec
runpy.run_path(os.path.join(ROOT, "app.py"), run_name="__main__")
