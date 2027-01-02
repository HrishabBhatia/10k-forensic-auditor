"""
10-K Forensic & Owner Earnings Auditor (Streamlit front end).

Run locally:  streamlit run app.py
"""
from __future__ import annotations

import difflib
import html
import re
import time
from datetime import datetime, timedelta, timezone
from datetime import time as dtime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
# The report's charts all use plotly_white. As the default it's applied once when a figure is made; naming it in
# update_layout made plotly copy and re-check the whole template for every chart, about half of each chart's build
# time. Charts that used plotly's own default (the treemap and the score radar) now ask for it by name.
# Each chart carries its template to the browser, which merges it in while drawing. plotly_white's full template
# is 7 KB of styles for two dozen chart types (maps, 3D, contours...); these copies keep only what the app's charts
# use, so each chart is about 6 KB lighter and quicker to draw, and looks the same.
def _lean_template(name: str, traces: tuple, drop: tuple):
    t = pio.templates[name].to_plotly_json()
    return go.layout.Template(data={k: v for k, v in t["data"].items() if k in traces},
                              layout={k: v for k, v in t["layout"].items() if k not in drop})


_UNUSED_LAYOUT = ("geo", "mapbox", "scene", "ternary", "coloraxis", "colorscale")
pio.templates["fa_white"] = _lean_template("plotly_white", ("bar", "scatter"), _UNUSED_LAYOUT + ("polar",))
pio.templates["fa_plotly"] = _lean_template("plotly", ("scatterpolar", "treemap"), _UNUSED_LAYOUT)
pio.templates.default = "fa_white"
import requests
import streamlit as st
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, TimeoutError as FutureTimeout, as_completed
from concurrent.futures import wait as futures_wait
try:
    from streamlit.runtime.scriptrunner_utils.script_run_context import add_script_run_ctx, get_script_run_ctx
except ImportError:  # older Streamlit
    from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx
import yfinance as yf
import logging
# yfinance prints every refused Yahoo request (HTTP 401 'Invalid Crumb', hundreds a day on shared cloud servers)
# to the log, burying real errors. The app handles those failures itself, so keep only yfinance's critical lines.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
for _lg in [n for n in logging.root.manager.loggerDict if str(n).startswith("yfinance")]:
    logging.getLogger(_lg).setLevel(logging.CRITICAL)  # newer yfinance logs from child loggers with their own level
import importlib
import os
from contextlib import suppress
import sys


def _load(name: str, force: bool = False):
    """Import one of the app's own modules, reloading it when Streamlit Cloud kept an old copy after a git pull
    (spotted by file time). Streamlit also clears changed modules out of sys.modules right after a pull, and a
    visitor's run importing at that moment used to crash with KeyError: 'lbsnap'; a short retry rides that out."""
    for attempt in range(6):
        try:
            mod = importlib.import_module(name)
            if force or getattr(mod, "_FILE_MTIME", None) != os.path.getmtime(mod.__file__):
                mod = importlib.reload(mod)
            return mod
        except (KeyError, ImportError, ModuleNotFoundError):
            if attempt == 5:
                raise
            sys.modules.pop(name, None)  # a half-removed entry: import it afresh
            time.sleep(0.15 * (attempt + 1))


_fx_was = getattr(sys.modules.get("forensics"), "_FILE_MTIME", None)
fx = _load("forensics")
# filing_analyzer copies names out of forensics (Flag and friends), so a new forensics means reloading it too
fa = _load("filing_analyzer", force=_fx_was != fx._FILE_MTIME and "filing_analyzer" in sys.modules)
lbsnap = _load("lbsnap")
sharecard = _load("sharecard")
ui = _load("ui")
pdfsummary = _load("pdfsummary")

_T0 = time.perf_counter()
# A visit's first run (see _search_list): every search box on the page leaves the big company list for later
_TK_FIRST_RUN = not st.session_state.get("_tk_painted")
st.session_state["_tk_painted"] = True
_MARKS: list[tuple[str, float]] = []


def _mark(step: str) -> None:
    """Seconds since this run started, per step; shown at the bottom with ?timing=1 (for finding slow steps)."""
    _MARKS.append((step, time.perf_counter() - _T0))

import csv
import hashlib
import io

st.set_page_config(
    page_title="10-K Forensic Auditor · Owner earnings & accounting red flags",
    page_icon="🔎", layout="wide", initial_sidebar_state="collapsed",
    menu_items={"About": "Tests whether a company's profits are backed by real cash. "
                         "Educational research tool, not investment advice.",
                "Report a bug": f"{ui.GITHUB_URL}/issues"},
)

APP_URL = "https://10k-forensic-auditor.streamlit.app"


def secret(key: str, default: str = "") -> str:
    try:
        return st.secrets.get(key, default)
    except Exception:  # no secrets file locally
        return default


DEFAULT_MODEL = secret("CLAUDE_MODEL", "claude-sonnet-5-5")
HERO_PICKS = ["MSFT", "NVDA", "AMZN", "COST", "KO"]
# Shown when the search box is empty, and used as the company list if the SEC list can't be fetched.
POPULAR_SEARCH = [["NVDA", "NVIDIA"], ["AAPL", "Apple"], ["MSFT", "Microsoft"], ["AMZN", "Amazon"],
                  ["GOOGL", "Alphabet"], ["META", "Meta Platforms"], ["TSLA", "Tesla"], ["COST", "Costco Wholesale"]]
PRETTY_NAMES = dict(POPULAR_SEARCH) | {
    "AVGO": "Broadcom", "BRK-B": "Berkshire Hathaway", "JPM": "JPMorgan Chase", "LLY": "Eli Lilly", "V": "Visa",
    "WMT": "Walmart", "ORCL": "Oracle", "MA": "Mastercard", "XOM": "Exxon Mobil", "NFLX": "Netflix",
    "PG": "Procter & Gamble", "JNJ": "Johnson & Johnson", "HD": "Home Depot", "BAC": "Bank of America",
    "ABBV": "AbbVie", "KO": "Coca-Cola", "PEP": "PepsiCo", "AMD": "Advanced Micro Devices", "ADBE": "Adobe",
    "CRM": "Salesforce", "MCD": "McDonald's", "DIS": "Walt Disney", "NKE": "Nike", "INTC": "Intel",
    "CSCO": "Cisco Systems", "PLTR": "Palantir Technologies", "UBER": "Uber Technologies", "SBUX": "Starbucks",
    "RIVN": "Rivian Automotive", "TSM": "Taiwan Semiconductor (TSMC)", "SHOP": "Shopify", "PYPL": "PayPal",
    "IBM": "IBM", "GE": "GE Aerospace", "UNH": "UnitedHealth Group", "CVX": "Chevron", "GS": "Goldman Sachs",
    "MS": "Morgan Stanley", "BLK": "BlackRock", "C": "Citigroup", "WFC": "Wells Fargo", "QCOM": "Qualcomm",
}
KNOWN_LOGOS = {"MSFT", "NVDA", "AMZN", "COST", "KO", "AAPL", "TSLA", "META"}
# The home page's leaderboard: the 200 biggest S&P 500 companies the score suits, biggest first, covering all 11
# sectors. Left out: banks, insurers, asset managers, exchanges and REITs, which earn money on their balance sheets, so
# owner earnings doesn't describe them (the app says "not a fit" for them), and Ford and GM, whose consolidated cash
# flows include their car-loan arms (Ford's looked like a 22.6% owner-earnings yield in Dec 2026). Each is scored with the default settings,
# exactly as its own report scores it. Sectors are fixed here rather than taken from Yahoo, whose profile call is often
# blocked on shared cloud servers. Refresh the list once or twice a year from the S&P 500 weights.
_T, _C, _CC, _S, _H, _I = "Tech", "Communication", "Consumer cyclical", "Consumer staples", "Healthcare", "Industrials"
_E, _M, _U, _F, _R = "Energy", "Materials", "Utilities", "Financials", "Real estate"
LB_SECTORS = [_T, _C, _CC, _S, _H, _I, _E, _M, _U, _F, _R]
_YAHOO_SECTOR = {"technology": _T, "communication services": _C, "consumer cyclical": _CC,
                 "consumer defensive": _S, "healthcare": _H, "industrials": _I, "energy": _E,
                 "basic materials": _M, "utilities": _U, "financial services": _F, "real estate": _R}


def _yahoo_sector(s_: str | None) -> str | None:
    """Yahoo's sector names, in the leaderboard's words, so a portfolio's mix doesn't list one sector twice."""
    return _YAHOO_SECTOR.get(str(s_ or "").strip().lower()) if s_ else None
LEADERBOARD = [
    ("AAPL", "Apple", _T), ("MSFT", "Microsoft", _T), ("NVDA", "NVIDIA", _T), ("AMZN", "Amazon", _CC),
    ("AVGO", "Broadcom", _T), ("META", "Meta Platforms", _C), ("GOOGL", "Alphabet", _C), ("TSLA", "Tesla", _CC),
    ("LLY", "Eli Lilly", _H), ("WMT", "Walmart", _S), ("V", "Visa", _F), ("MU", "Micron", _T), ("AMD", "AMD", _T),
    ("XOM", "Exxon Mobil", _E), ("JNJ", "Johnson & Johnson", _H), ("MA", "Mastercard", _F), ("CSCO", "Cisco", _T),
    ("ABBV", "AbbVie", _H), ("PLTR", "Palantir", _T), ("COST", "Costco", _S), ("CVX", "Chevron", _E),
    ("PANW", "Palo Alto Networks", _T), ("KO", "Coca-Cola", _S), ("PG", "Procter & Gamble", _S),
    ("GE", "GE Aerospace", _I), ("ORCL", "Oracle", _T), ("MRK", "Merck", _H), ("HD", "Home Depot", _CC),
    ("UNH", "UnitedHealth", _H), ("INTC", "Intel", _T), ("ANET", "Arista Networks", _T), ("PM", "Philip Morris", _S),
    ("RTX", "RTX", _I), ("CRWD", "CrowdStrike", _T), ("TMO", "Thermo Fisher", _H), ("IBM", "IBM", _T),
    ("CAT", "Caterpillar", _I), ("TXN", "Texas Instruments", _T), ("NFLX", "Netflix", _C), ("AMGN", "Amgen", _H),
    ("AMAT", "Applied Materials", _T), ("LIN", "Linde", _M), ("DIS", "Walt Disney", _C), ("LRCX", "Lam Research", _T),
    ("DELL", "Dell", _T), ("GEV", "GE Vernova", _I), ("VZ", "Verizon", _C), ("GILD", "Gilead", _H),
    ("MCD", "McDonald's", _CC), ("APH", "Amphenol", _T), ("PEP", "PepsiCo", _S), ("ABT", "Abbott", _H),
    ("KLAC", "KLA", _T), ("TMUS", "T-Mobile US", _C), ("NEE", "NextEra Energy", _U), ("UNP", "Union Pacific", _I),
    ("QCOM", "Qualcomm", _T), ("ADI", "Analog Devices", _T), ("DE", "Deere", _I), ("DHR", "Danaher", _H),
    ("T", "AT&T", _C), ("COP", "ConocoPhillips", _E), ("APP", "AppLovin", _T), ("TJX", "TJX", _CC),
    ("FTNT", "Fortinet", _T), ("PFE", "Pfizer", _H), ("ISRG", "Intuitive Surgical", _H),
    ("LMT", "Lockheed Martin", _I), ("MRVL", "Marvell", _T), ("STX", "Seagate", _T), ("SPGI", "S&P Global", _F),
    ("ACN", "Accenture", _T), ("VRTX", "Vertex", _H), ("WDC", "Western Digital", _T), ("MO", "Altria", _S),
    ("ETN", "Eaton", _I), ("MCK", "McKesson", _H), ("BA", "Boeing", _I), ("ADP", "ADP", _I),
    ("CRM", "Salesforce", _T), ("LOW", "Lowe's", _CC), ("SBUX", "Starbucks", _CC), ("PH", "Parker-Hannifin", _I),
    ("UBER", "Uber", _I), ("BMY", "Bristol Myers Squibb", _H), ("MDT", "Medtronic", _H), ("SYK", "Stryker", _H),
    ("BKNG", "Booking", _CC), ("NEM", "Newmont", _M), ("SO", "Southern Co.", _U), ("REGN", "Regeneron", _H),
    ("HCA", "HCA Healthcare", _H), ("ABNB", "Airbnb", _CC), ("VLO", "Valero", _E), ("MAR", "Marriott", _CC),
    ("CVS", "CVS Health", _H), ("GD", "General Dynamics", _I), ("MPC", "Marathon Petroleum", _E),
    ("MRNA", "Moderna", _H), ("PSX", "Phillips 66", _E), ("DUK", "Duke Energy", _U), ("PWR", "Quanta Services", _I),
    ("HWM", "Howmet Aerospace", _I), ("UPS", "UPS", _I), ("MMM", "3M", _I), ("CEG", "Constellation Energy", _U),
    ("CMCSA", "Comcast", _C), ("WM", "Waste Management", _I), ("MSI", "Motorola Solutions", _T),
    ("WMB", "Williams", _E), ("CTAS", "Cintas", _I), ("CSX", "CSX", _I), ("GLW", "Corning", _T),
    ("EMR", "Emerson", _I), ("MNST", "Monster Beverage", _S), ("TT", "Trane", _I), ("ECL", "Ecolab", _M),
    ("ELV", "Elevance Health", _H), ("JCI", "Johnson Controls", _I), ("MCO", "Moody's", _F),
    ("NOW", "ServiceNow", _T), ("SHW", "Sherwin-Williams", _M), ("NOC", "Northrop Grumman", _I),
    ("MDLZ", "Mondelez", _S), ("RCL", "Royal Caribbean", _CC), ("ITW", "Illinois Tool Works", _I),
    ("SNPS", "Synopsys", _T), ("HLT", "Hilton", _CC), ("ADBE", "Adobe", _T), ("EOG", "EOG Resources", _E),
    ("CDNS", "Cadence", _T), ("CL", "Colgate-Palmolive", _S),
    ("DASH", "DoorDash", _CC), ("KMI", "Kinder Morgan", _E), ("NSC", "Norfolk Southern", _I),
    ("HON", "Honeywell", _I), ("RSG", "Republic Services", _I), ("FDX", "FedEx", _I), ("TGT", "Target", _S),
    ("INTU", "Intuit", _T), ("FCX", "Freeport-McMoRan", _M), ("ORLY", "O'Reilly Automotive", _CC),
    ("TDG", "TransDigm", _I), ("VRT", "Vertiv", _I), ("DDOG", "Datadog", _T), ("CI", "Cigna", _H),
    ("URI", "United Rentals", _I), ("SLB", "SLB", _E), ("MPWR", "Monolithic Power", _T), ("COR", "Cencora", _H),
    ("TRGP", "Targa Resources", _E), ("AEP", "American Electric Power", _U), ("NXPI", "NXP", _T),
    ("GWW", "Grainger", _I), ("BSX", "Boston Scientific", _H), ("APD", "Air Products", _M),
    ("CAH", "Cardinal Health", _H), ("LNG", "Cheniere", _E), ("NUE", "Nucor", _M), ("ROST", "Ross Stores", _CC),
    ("KMB", "Kimberly-Clark", _S), ("CMI", "Cummins", _I), ("EW", "Edwards Lifesciences", _H), ("OKE", "ONEOK", _E),
    ("D", "Dominion Energy", _U), ("CRH", "CRH", _M), ("IDXX", "IDEXX", _H), ("BDX", "Becton Dickinson", _H),
    ("GRMN", "Garmin", _CC), ("DAL", "Delta Air Lines", _I), ("HUM", "Humana", _H), ("OXY", "Occidental", _E),
    ("SRE", "Sempra", _U), ("XEL", "Xcel Energy", _U), ("ETR", "Entergy", _U), ("DVN", "Devon Energy", _E),
    ("VST", "Vistra", _U), ("NKE", "Nike", _CC), ("FANG", "Diamondback", _E),
    ("AZO", "AutoZone", _CC), ("KDP", "Keurig Dr Pepper", _S), ("MSCI", "MSCI", _F), ("CMG", "Chipotle", _CC),
    ("EXC", "Exelon", _U), ("LYV", "Live Nation", _C), ("VEEV", "Veeva", _H), ("YUM", "Yum! Brands", _CC),
    ("EBAY", "eBay", _CC), ("CBRE", "CBRE", _R), ("CSGP", "CoStar", _R), ("TTWO", "Take-Two", _C),
    ("CHTR", "Charter", _C), ("VMC", "Vulcan Materials", _M), ("MLM", "Martin Marietta", _M), ("KR", "Kroger", _S),
    ("HSY", "Hershey", _S), ("GIS", "General Mills", _S), ("SYY", "Sysco", _S), ("DHI", "D.R. Horton", _CC), ("TSCO", "Tractor Supply", _CC),
]
LB_SECTOR = {t: sec for t, _, sec in LEADERBOARD}
LB_NAME = {t: n for t, n, _ in LEADERBOARD}
FUND_KINDS = ("ETF", "MUTUALFUND", "INDEX", "CRYPTOCURRENCY", "CURRENCY", "FUTURE")
BIGGEST_US = [t for t in ("NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "AVGO", "BRK-B") if t in LB_SECTOR][:6]
LB_TICKERS = {t for t, _, _ in LEADERBOARD}
LB_GROUP = {t: g for t, _, g in LEADERBOARD}
# Yahoo's sector names, for placing a company that isn't on the leaderboard next to its sector there
YAHOO_SECTOR = {"Technology": _T, "Communication Services": _C, "Consumer Cyclical": _CC,
                "Consumer Defensive": _S, "Healthcare": _H, "Industrials": _I, "Energy": _E,
                "Basic Materials": _M, "Utilities": _U, "Financial Services": _F, "Real Estate": _R}

# Well-known ticker changes, so an old ticker points to the new one instead of failing. Only changes where the same
# company kept trading under a new symbol (a takeover gets the "taken over or delisted" message instead).
RENAMED = {"FB": ("META", "Meta Platforms"), "SQ": ("XYZ", "Block"), "ANTM": ("ELV", "Elevance Health"),
           "ABC": ("COR", "Cencora"), "RE": ("EG", "Everest Group"), "FLT": ("CPAY", "Corpay"),
           "PKI": ("RVTY", "Revvity"), "MMC": ("MRSH", "Marsh"), "WRK": ("SW", "Smurfit Westrock")}
LB_SNAPSHOT_URL = os.environ.get(
    "LB_SNAPSHOT_URL", "https://raw.githubusercontent.com/HrishabBhatia/10k-forensic-auditor/lb-data/leaderboard.json")


def _desc(v) -> float:
    """Sort key for 'biggest first' with missing values last."""
    return -v if v is not None and pd.notna(v) else float("inf")


LB_SORTS = {
    "Score": lambda r: (-r["score"], _desc(r.get("oe_ni"))),
    "Cash backing": lambda r: (_desc(r.get("oe_ni")), -r["score"]),
    "Owner-earnings yield": lambda r: (_desc(r.get("oe_yield")), -r["score"]),
    "Fewest red flags": lambda r: (r.get("red", 0), r.get("amber", 0), -r["score"]),
}
LB_TTL = 6 * 3600  # rescored every six hours (statements change a few times a year; Altman moves with the price)
# The Settings defaults, built the way settings_panel builds them, so the leaderboard and Compare share cache entries
DEFAULT_TH = tuple(sorted(dict(accrual_limit=5 / 100, bloat_margin=5 / 100, capex_limit=80 / 100,
                               materiality=0.5 / 100).items()))
MARKET_CARDS = [("NVDA", "NVIDIA"), ("AAPL", "Apple"), ("MSFT", "Microsoft"), ("AMZN", "Amazon"),
                ("COST", "Costco"), ("KO", "Coca-Cola"), ("TSLA", "Tesla"), ("META", "Meta Platforms")]
FONT = "Inter, system-ui, -apple-system, Segoe UI, sans-serif"
# Colour is never the only signal: every badge, bar and verdict also carries text or an icon.
C = {
    "ni": "#94A3B8", "oe": "#0F9F6E", "oe2": "#0B6B4C", "ocf": "#0E66F0", "ar": "#D97706", "inv": "#7C3AED",
    "red": "#DC3545", "amber": "#D97706", "green": "#0F9F6E",
}
HELP = {
    "mscore": "Beneish (1999): eight ratios that were higher, on average, at companies later caught manipulating "
              "earnings. Above −1.78 is the 'likely manipulator' zone in his study; below −2.22 is clearly unlikely. "
              "A statistical screen, not proof.",
    "zscore": "Altman (1968): working capital, retained earnings, operating profit, market value and sales, each "
              "against assets or debt. Below 1.81 = distress zone (bankruptcy risk within two years in his sample), "
              "above 2.99 = safe. Built on manufacturers, so asset-light firms tend to score high.",
    "fscore": "Piotroski (2000): nine pass/fail tests on profitability, debt and liquidity, and efficiency, this "
              "year against last. 7-9 is strong, 0-3 weak.",
    "filing": "From the SEC's own records for the last five years: restatements (8-K Item 4.02), late-filing notices "
              "(Form NT), auditor changes (8-K Item 4.01) and amended annual reports.",
    "oe": "Net income + depreciation & amortization − CapEx − increase in working capital. "
          "The cash an owner could take out each year without hurting the business (Buffett, 1986).",
    "oe_ni": "Owner earnings divided by reported net income, added up over the period. "
             "Near or above 100% means reported profit is real cash.",
    "acc": "(Net income − operating cash flow) ÷ average total assets. Above 5% means profit is running "
           "ahead of cash, which research links to weaker future earnings (Sloan, 1996).",
    "flags": "How many automated accounting tests came back red (serious) or amber (watch).",
    "price": "Latest share price from Yahoo Finance.",
    "mcap": "Share price × shares outstanding.",
    "yield": "Owner earnings ÷ market cap. Buffett compares this to the 10-year Treasury: below it, "
             "you earn less today than a risk-free bond and need growth to make up the gap.",
    "poe": "Market cap ÷ owner earnings: how many years of today's owner earnings the price represents.",
}
PLOTLY_CONFIG = {"displaylogo": False, "displayModeBar": False}


def show(markup: str):
    st.markdown(markup, unsafe_allow_html=True)


show(ui.CSS)


# ---------------------------------------------------------------------------
# Data loaders (cached)
# ---------------------------------------------------------------------------

@st.cache_resource
def _pool() -> ThreadPoolExecutor:
    # 16: one report starts about a dozen downloads at once (statements, prices, filings, logos...), so with fewer
    # threads even a single visitor's requests wait in line, and two visitors at once queue behind each other
    return ThreadPoolExecutor(max_workers=16, thread_name_prefix="prefetch")


def _bg(fn, *args):
    """Start a cached loader in the background. The report then calls the same loader normally: Streamlit's
    cache holds a per-key lock, so it waits for the running fetch instead of starting a second one. Independent
    Yahoo and SEC requests overlap instead of queuing one after another."""
    ctx = get_script_run_ctx(suppress_warning=True)

    def run():
        if ctx is not None:
            add_script_run_ctx(threading.current_thread(), ctx)
        try:
            return fn(*args)
        except Exception as e:  # the foreground call reports it
            return e
    return _pool().submit(run)


@st.cache_resource
def _pf_pool() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=5, thread_name_prefix="portfolio")


def _bg5(fn, *args):
    """Like _bg, on a 5-worker pool: a 15-company portfolio check shouldn't fire 15 Yahoo requests at once."""
    ctx = get_script_run_ctx(suppress_warning=True)

    def run():
        if ctx is not None:
            add_script_run_ctx(threading.current_thread(), ctx)
        try:
            return fn(*args)
        except Exception as e:
            return e
    return _pf_pool().submit(run)


def _chart(ticker: str, period: str = "5d") -> dict:
    """Last price, its currency and time, and the previous regular-session close, from one request to Yahoo's chart
    endpoint. Replaces yfinance's fast_info, which yfinance 1.9 deprecated and which made two or three chart requests
    (a year of daily prices, then a week of hourly ones) for the same numbers. Closes are split-adjusted but not
    dividend-adjusted, as on Yahoo's quote page. A ticker with no trades in the last few days (acquired, delisted,
    halted) is retried over a year, so it still gets its last price."""
    tk = yf.Ticker(ticker)
    h = tk.history(period=period, interval="1d", auto_adjust=False)
    if (h is None or h.empty or h["Close"].dropna().empty) and period != "1y":
        return _chart(ticker, "1y")
    md = tk.get_history_metadata() or {}  # from the same request: yfinance keeps the chart's metadata
    closes = h["Close"].dropna() if h is not None and not h.empty else pd.Series(dtype=float)
    price = md.get("regularMarketPrice")
    if not price and len(closes):
        price = float(closes.iloc[-1])
    if not price:
        raise LookupError(f"no price for {ticker}")
    ts = md.get("regularMarketTime")
    if isinstance(ts, (int, float)):  # raw epoch seconds
        when = datetime.fromtimestamp(ts, timezone.utc)
    elif ts is not None:  # yfinance may already have turned it into a tz-aware Timestamp
        when = pd.Timestamp(ts).tz_convert("UTC").to_pydatetime()
    else:
        when = None
    last_bar = None
    if len(closes):
        lb = pd.Timestamp(closes.index[-1])
        last_bar = (lb.tz_localize("UTC") if lb.tzinfo is None else lb.tz_convert("UTC")).to_pydatetime()
    return {"price": float(price), "currency": md.get("currency"), "time": when, "last_bar": last_bar,
            "prev_close": float(closes.iloc[-2]) if len(closes) >= 2 else None, "_tk": tk,
            "name": md.get("longName") or md.get("shortName")}


def _yahoo_shares(tk) -> float | None:
    """Shares outstanding from Yahoo's share-count history (what fast_info.market_cap used)."""
    sh = tk.get_shares_full(start=(pd.Timestamp.now("UTC") - pd.Timedelta(548, unit="D")).date())
    if sh is None or len(sh) == 0:
        return None
    if isinstance(sh, pd.DataFrame):
        sh = sh[sh.columns[0]]
    return float(sh.dropna().iloc[-1])


_PENCE = {"GBp": 0.01, "ZAc": 0.01, "ILA": 0.01}  # quotes in pence or cents


_TNX: dict = {"at": 0.0, "v": None}
_TNX_LOCK = threading.Lock()


def treasury_10y() -> float | None:
    """The 10-year Treasury yield, fetched once every 15 minutes for all companies (not once per company)."""
    with _TNX_LOCK:
        if _TNX["v"] is not None and time.time() - _TNX["at"] < 900:
            return _TNX["v"]
    try:
        v = _chart("^TNX")["price"] / 100
    except Exception:
        v = None
    with _TNX_LOCK:
        if v:
            _TNX.update(v=v, at=time.time())
        return v or _TNX["v"]


PROFILE_WAIT = 1.5  # seconds a report waits for Yahoo's company profile (see load_market): when it answers, it
# answers in well under a second; slower means it's refusing this server, and the SEC has the same details


@st.cache_resource
def _profile_pool() -> ThreadPoolExecutor:
    """Its own few threads, so a busy prefetch pool can't queue the profile past its time limit."""
    return ThreadPoolExecutor(max_workers=6, thread_name_prefix="yahoo-profile")


@st.cache_resource
def _yahoo_profile_state() -> dict:
    """When Yahoo's company-profile call last failed. It is often blocked on shared cloud servers; while it is,
    skipping it saves a slow failed request on every report (the SEC supplies the name, industry and currency)."""
    return {"fail_until": 0.0, "fails": 0, "ins_until": 0.0, "ins_empty": 0}

def _yahoo_statements(ticker: str):
    """Yahoo rate-limits shared cloud IPs in bursts, so retry with backoff."""
    last_err: Exception = ValueError("no data")
    for wait in (0, 2, 5):
        if wait:
            time.sleep(wait)
        try:
            # Three separate Yahoo requests: run them side by side rather than one after another. A small pool of
            # its own, since this itself often runs inside the shared background pool.
            with ThreadPoolExecutor(3) as ex:
                inc, bal, cf = ex.map(lambda attr: getattr(yf.Ticker(ticker), attr),
                                      ("income_stmt", "balance_sheet", "cashflow"))
            if any(df is not None and not df.empty for df in (inc, bal, cf)):
                return inc, bal, cf
            raise LookupError("Yahoo has no financial statements for this ticker")
        except LookupError:
            raise
        except Exception as e:  # YFRateLimitError, network errors: worth a retry
            last_err = e
    raise last_err


@st.cache_data(ttl=21600, max_entries=320, show_spinner=False)  # statements change a few times a year
# (320: room for the leaderboard's 200 companies plus visitors' other reports)
def load_financials(ticker: str, source: str, ua: str, facts_version: str = fx.SEC_FACTS_VERSION) -> dict:
    errors = []
    if source in ("Auto", "Yahoo Finance"):
        try:
            inc, bal, cf = _yahoo_statements(ticker)
            return {"inc": inc, "bal": bal, "cf": cf, "name": None, "source": "Yahoo Finance (live)"}
        except Exception as e:
            errors.append(f"Yahoo Finance: {e}")
            if source == "Yahoo Finance":
                raise RuntimeError(errors[0]) from e
    try:
        return {**load_sec_frames(ticker, ua, fx.SEC_FACTS_VERSION), "source": "SEC EDGAR XBRL (as filed)"}
    except Exception as e:
        errors.append(f"SEC EDGAR: {e}")
        raise RuntimeError(" · ".join(errors)) from e


@st.cache_data(ttl=21600, max_entries=280, show_spinner=False)
def load_sec_frames(ticker: str, ua: str, facts_version: str = fx.SEC_FACTS_VERSION) -> dict:
    """The statements as filed with the SEC (XBRL company facts). Used as the data source when picked, and
    otherwise as the cross-check on Yahoo's numbers. Only the small frames are cached, not the multi-MB JSON."""
    inc, bal, cf, name = fx.sec_statements(ticker, ua)
    meta = {k: inc.attrs.pop(k, None) for k in ("currency", "taxonomy", "alts", "ttm", "fin")}
    return {"inc": inc, "bal": bal, "cf": cf, "name": name.title() if name.isupper() else name, **meta}


@st.cache_data(ttl=43200, max_entries=3000, show_spinner=False)
def yahoo_shares_cached(ticker: str) -> float | None:
    """Shares outstanding for the market-cap estimate. The count changes a few times a year (buybacks, issuance),
    so it's kept for 12 hours instead of being fetched again with every 15-minute price refresh."""
    try:
        return _yahoo_shares(yf.Ticker(ticker))
    except Exception:
        return None


@st.cache_data(ttl=900, max_entries=600, show_spinner=False)
def load_market(ticker: str) -> dict:
    """Price, market cap and Yahoo's company profile. The price (chart endpoint) and the profile (quoteSummary) are
    separate requests, so they run side by side; the profile's market cap saves a third, share-count request."""
    yp = _yahoo_profile_state()

    def price_part() -> dict:
        for attempt in range(2):  # Yahoo's chart endpoint blips under load: one quick retry
            try:
                c = _chart(ticker)
                return {"price": c["price"], "price_currency": c["currency"], "_tk": c["_tk"], "_name": c.get("name")}
            except Exception:
                if attempt == 0:
                    time.sleep(0.6)
        return {}

    def profile_part() -> dict:
        if time.time() < yp["fail_until"]:
            return {}
        try:
            info = yf.Ticker(ticker).get_info()
            if not (info.get("financialCurrency") or info.get("industry")):
                raise LookupError("empty profile")
            yp["fails"] = 0
            return {"name": info.get("longName") or info.get("shortName"), "sector": info.get("sector"),
                    "industry": info.get("industry"), "fin_currency": info.get("financialCurrency"),
                    "industry_key": info.get("industryKey"), "_cap": info.get("marketCap"),
                    "_cap_ccy": info.get("currency")}
        except Exception:
            yp["fails"] += 1
            if yp["fails"] >= 2:  # twice in a row: Yahoo is blocking this server, not just missing this company
                yp["fail_until"], yp["fails"] = time.time() + 1800, 0
            return {}

    # The profile is extra (the SEC has the name, industry and currency), and when Yahoo is refusing it the failure
    # can take seconds of crumb retries, so it gets until shortly after the price arrives and no longer. It keeps
    # running in the shared pool and counts as a failure for the switch above.
    t0 = time.monotonic()
    f_prof = _profile_pool().submit(profile_part)
    ctx = get_script_run_ctx(suppress_warning=True)

    def shares_part():  # alongside the price, not after it: needed whenever the profile has no market cap
        if ctx is not None:
            add_script_run_ctx(threading.current_thread(), ctx)
        return yahoo_shares_cached(ticker)
    # its own thread: the shared profile pool can be full of Yahoo profile calls hanging on retries (after a restart,
    # while the leaderboard rescores), and queueing behind them made every report wait for the 8-second limit
    _sh_ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix="yahoo-shares")
    f_sh = _sh_ex.submit(shares_part)
    _sh_ex.shutdown(wait=False)
    pr = price_part()
    try:
        prof = f_prof.result(timeout=max(0.8, PROFILE_WAIT - (time.monotonic() - t0)))
    except FutureTimeout:
        prof = {}
        yp["fails"] += 1
        if yp["fails"] >= 2:
            yp["fail_until"], yp["fails"] = time.time() + 1800, 0
    out: dict = {k: v for k, v in {**pr, **prof}.items() if not k.startswith("_")}
    cap = prof.get("_cap")
    if cap and cap > 0 and (prof.get("_cap_ccy") in (None, pr.get("price_currency"))):
        out["market_cap"] = float(cap)
    elif pr.get("price"):
        try:  # market cap needs the share count (fetched alongside the price); keep the price if that part fails
            sh = f_sh.result(timeout=4)
            if sh:
                out["market_cap"] = sh * pr["price"] * _PENCE.get(pr.get("price_currency"), 1)
        except Exception:
            pass
    if not out.get("name") and pr.get("_name"):
        out["name"] = pr["_name"]  # from the same chart response as the price, not a second request
    out["treasury_10y"] = treasury_10y()
    pc, fc = out.get("price_currency"), out.get("fin_currency")
    if pc and fc and pc != fc:
        try:
            out["fx_to_fin"] = _chart(f"{pc}{fc}=X")["price"]
        except Exception:
            pass
    return out


ET = ZoneInfo("America/New_York")


def us_market_open(now: datetime | None = None) -> bool:
    """Regular US session: Mon-Fri, 9:30 to 16:00 New York time. Holidays show up as a stale quote (market_status)."""
    now = (now or datetime.now(timezone.utc)).astimezone(ET)
    return now.weekday() < 5 and dtime(9, 30) <= now.time() < dtime(16, 0)


def refresh_key() -> str:
    """Cache bucket for prices: a new one every minute while the market is open, every hour otherwise."""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%d %H:%M" if us_market_open(now) else "%Y-%m-%d %H")


@st.cache_data(ttl=3600, max_entries=300, show_spinner=False)
def live_quote(ticker: str, bucket: str) -> dict:
    """Last price and the change against the last regular-session close, the way Yahoo's quote page shows it,
    from one chart request (see _chart)."""
    out: dict = {}
    c = None
    for attempt in range(2):
        try:
            c = _chart(ticker)
            break
        except Exception:
            if attempt == 0:
                time.sleep(0.6)
    if c is None:
        return out
    out["price"], out["prev_close"] = c["price"], c["prev_close"]  # delisted tickers (Kenvue) have no previous close
    if c["time"] is not None:
        out["time"] = c["time"]
    elif c["last_bar"] is not None:  # acquired or delisted tickers keep a price but lose the trade time
        out["time"] = c["last_bar"]
    else:
        out["no_trades"] = True
    return out


def market_status(quote_time: datetime | None) -> tuple[bool, str]:
    """(True, 'Live · 10:31 AM ET') during the session, else the date of the close. A quote over 20 minutes old
    during session hours means a holiday or a halt, so it counts as closed."""
    now = datetime.now(timezone.utc)
    if us_market_open(now) and (quote_time is None or now - quote_time < timedelta(minutes=20)):
        t = (quote_time or now).astimezone(ET)
        return True, f"Live · {t:%-I:%M %p} ET"
    if quote_time:
        return False, f"At close · {quote_time.astimezone(ET):%b %-d}"
    return False, "Market closed"


@st.cache_data(ttl=7 * 86400, show_spinner=False, max_entries=500)
def logo_png(ticker: str) -> bytes | None:
    """The company's logo image (for the share card, and to tell whether it's a white logo)."""
    try:
        r = requests.get(f"https://financialmodelingprep.com/image-stock/{ticker.upper()}.png", timeout=4)
        if r.ok and r.headers.get("content-type", "").startswith("image") and len(r.content) < 600_000:
            return r.content
    except Exception:
        pass
    return None


@st.cache_data(ttl=7 * 86400, max_entries=3000, show_spinner=False)
def logo_light(ticker: str) -> bool:
    """Whether the company's logo is white on transparent (Disney, Visa, IBM, Nike), so it needs a dark tile."""
    png = logo_png(ticker)
    return ui.is_light_logo(png) if png else False


def _card_or_empty(args: tuple) -> bytes:
    try:
        return score_cards(*args)[0] or b""
    except Exception:
        return b""


@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=300)
def score_cards(company: str, ticker: str, subtitle: str, score: float, band: str, head: str, level: str,
                stats: tuple, rank_line: str | None, asof: str) -> tuple[bytes, bytes]:
    """The shareable score cards (see sharecard.py), drawn once: (1080 x 1350 post, 1080 x 1920 story)."""
    return sharecard.render(company, ticker, subtitle, score, band, head, level, list(stats), rank_line, asof,
                            logo_png(ticker), logo_light(ticker), both=True)


@st.cache_data(ttl=86400, max_entries=3000, show_spinner=False)
def logo_url(ticker: str) -> str | None:
    """Company logo from Financial Modeling Prep's public image endpoint; None (monogram) if it isn't there."""
    url = f"https://financialmodelingprep.com/image-stock/{ticker.upper()}.png"
    if ticker.upper() in KNOWN_LOGOS:  # verified once by hand; skip the request so the landing page loads fast
        return url
    try:
        r = requests.get(url, timeout=4)
        if r.ok and r.headers.get("content-type", "").startswith("image") and len(r.content) > 300:
            return url
    except Exception:
        pass
    return None


@st.cache_data(ttl=3600, max_entries=4, show_spinner=False)  # one bucket a minute
def market_snapshot(tickers: tuple[str, ...], bucket: str) -> dict:
    """Last price, day change and one month of closes for the landing-page cards, in one request.
    `bucket` (refresh_key) makes it refetch every minute while the market is open. '_last' = date of the newest bar."""
    try:
        close = yf.download(list(tickers), period="1mo", interval="1d", progress=False, threads=True)["Close"]
    except Exception:
        return {}
    out: dict = {"_last": close.index[-1].date() if len(close.index) else None}
    for t in tickers:
        try:
            s = close[t].dropna()
            if len(s) >= 2:
                out[t] = {"price": float(s.iloc[-1]), "change": float(s.iloc[-1] / s.iloc[-2] - 1),
                          "series": [float(v) for v in s]}
        except Exception:
            continue
    return out


_NAME_SUFFIXES = {"INC", "CORP", "CO", "LTD", "PLC", "LLC", "LP", "THE", "AND", "OF", "NV", "SA", "AG", "SE"}


def nice_name(title: str) -> str:
    """'COSTCO WHOLESALE CORP /NEW' -> 'Costco Wholesale Corp'; keeps short acronyms like AT&T or 3M as they are."""
    title = re.sub(r"\s*/[A-Z]{2,4}/?\s*$", "", (title or "").strip())
    words = []
    for w in title.split():
        core = re.sub(r"[^A-Za-z0-9&]", "", w).upper()
        keep = "&" in w or any(ch.isdigit() for ch in w) or (len(core) <= 3 and core not in _NAME_SUFFIXES)
        words.append(w if keep else w.capitalize())
    return " ".join(words)


@st.cache_data(ttl=86400, show_spinner=False)
def _sec_universe(ua: str) -> list[list[str]]:
    """Every company in the SEC's ticker file (roughly largest first), one primary ticker each.

    No size cap: the SEC's ordering misplaces some large foreign filers (TSM sits near row 7,100 of ~10,300),
    so any cut-off hides real companies. Raises on failure so a bad download isn't cached for a day.
    """
    rows = list(fx._sec_get("https://www.sec.gov/files/company_tickers.json", ua).json().values())
    seen, out = set(), []
    for row in rows:
        t = str(row.get("ticker", "")).upper()
        cik = row.get("cik_str")
        if cik in seen or not re.fullmatch(r"[A-Z]{1,5}(-[A-Z]{1,2})?", t):
            continue
        seen.add(cik)
        out.append([t, PRETTY_NAMES.get(t) or nice_name(row.get("title", ""))])
    if len(out) < 1000:
        raise ValueError(f"SEC ticker list looks incomplete ({len(out)} rows)")
    # Well-known names first, so they win ties in search ("taiwan" -> TSMC before the small Taiwan Fund).
    out.sort(key=lambda r: r[0] not in PRETTY_NAMES)
    return out


@st.cache_resource
def _universe_fail() -> dict:
    """When the SEC list last failed. cache_resource keeps it across reruns (a plain module variable is reset every
    time Streamlit re-runs the script), so a slow or down SEC isn't retried on every click."""
    return {"at": 0.0}


def ticker_universe(ua: str) -> list[list[str]]:
    fail = _universe_fail()
    if time.time() - fail["at"] > 300:
        try:
            return _sec_universe(ua)
        except Exception:
            fail["at"] = time.time()
    return [[t, n] for t, n in PRETTY_NAMES.items()]  # SEC unreachable: the big names, so search still works


@st.cache_resource
def _register_search(version: str):
    # keyed by a hash of the component's code: a redeploy that changes it registers the new version
    return st.components.v2.component("ticker_search", html=ui.SEARCH_HTML, css=ui.SEARCH_CSS, js=ui.SEARCH_JS)


def _ticker_search_component():
    return _register_search(hashlib.sha1((ui.SEARCH_HTML + ui.SEARCH_CSS + ui.SEARCH_JS).encode()).hexdigest())


LIST_JS = """
export default function (component) {
  const d = component.data || {};
  if (Array.isArray(d.list) && d.list.length) window.__tkList = d.list;
}
"""


@st.cache_resource
def _register_list_carrier(version: str):
    return st.components.v2.component("ticker_list", html="<div></div>", js=LIST_JS)


def send_search_list() -> None:
    """Deliver the search boxes' company list (about 10,000 names) at the very end of the page, once per visit.
    Sent with the first search box it held back everything below it; asked for after the first paint it made the
    whole page run a second time. Here it goes last, in a hidden element, and every search box picks it up."""
    if ss.get("_tk_sent"):
        return
    uni = ticker_universe(secret("SEC_USER_AGENT"))
    with st.container(key="tk_list_wrap"):
        _register_list_carrier(hashlib.sha1(LIST_JS.encode()).hexdigest()[:12])(key="tk_list", data={"list": uni})
    if len(uni) > len(PRETTY_NAMES):
        ss["_tk_sent"] = True


@st.cache_data(ttl=86400, max_entries=3000, show_spinner=False)
def instrument_type(ticker: str) -> str | None:
    try:
        return yf.Ticker(ticker).get_history_metadata().get("instrumentType")
    except Exception:
        return None


@st.cache_data(ttl=86400, max_entries=400, show_spinner=False)
def load_sec_revenue(ticker: str, ua: str) -> dict:
    """Revenue as reported to the SEC, by currency: the check when Yahoo can't say what currency it reports in."""
    try:
        return fx.sec_revenue_by_currency(ticker, ua)
    except Exception:
        return {}


@st.cache_data(ttl=900, max_entries=100, show_spinner=False)
def load_fx(pc: str, fc: str) -> float | None:
    try:
        return float(_chart(f"{pc}{fc}=X")["price"]) or None
    except Exception:
        return None


def _yahoo_summary_blocked() -> bool:
    """True while Yahoo is refusing its company-summary endpoint (quoteSummary) to this server: the profile, insider
    and fund-holdings lookups all use it, so once two profile lookups in a row fail, all three are skipped for half
    an hour instead of each spending seconds on refused retries."""
    return time.time() < _yahoo_profile_state()["fail_until"]


def fund_holdings(ticker: str) -> list[tuple[str, str]]:
    """An ETF's or fund's biggest US-listed holdings, to offer instead of the fund itself ([] while Yahoo is
    refusing the lookup, without caching that empty answer)."""
    return [] if _yahoo_summary_blocked() else _fund_holdings(ticker)


@st.cache_data(ttl=86400, max_entries=300, show_spinner=False)
def _fund_holdings(ticker: str) -> list[tuple[str, str]]:
    try:
        th = yf.Ticker(ticker).funds_data.top_holdings
    except Exception:
        return []
    out = []
    for sym, row in th.iterrows():
        sym = str(sym).upper().replace(".", "-")
        if re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", sym):
            out.append((sym, nice_name(str(row.get("Name") or sym))))
    return out[:6]


def _daily_closes(symbol: str) -> pd.Series | None:
    h = yf.Ticker(symbol).history(period="2y", interval="1d", auto_adjust=True)
    c = h["Close"].dropna() if h is not None and not h.empty else None
    if c is None or c.empty:
        return None
    idx = pd.DatetimeIndex(c.index)
    c.index = (idx.tz_localize(None) if idx.tz is not None else idx).normalize()
    return c[~c.index.duplicated(keep="last")]


@st.cache_data(ttl=21600, max_entries=500, show_spinner=False)  # as long as the statements it is built from
def audit_cached(ticker: str, source: str, latest: str, n_years: int, years: int, basis: str, has_backup: bool,
                 version: str, code: float, _inc, _bal, _cf, _backup, _alts) -> pd.DataFrame:
    """The audit (owner earnings, accruals, the cross-check against the filings) for one company and setting.
    It's 0.3 to 0.6 seconds of number crunching that used to be redone on every rerun of the page; the key is the
    company, its data source and latest year, and the settings (the frames themselves aren't hashed). Keeps the
    filing's own figures next to the result (attrs "sec_vals") for ?figures=json. `code` is when forensics.py last
    changed, so a fix to the calculations shows at once instead of after the cached audits expire."""
    return fx.audit(_inc, _bal, _cf, years=years, capex_basis=basis, backup=_backup, backup_alts=_alts)


@st.cache_data(ttl=1800, max_entries=300, show_spinner=False)
def load_closes(ticker: str) -> pd.Series | None:
    """Two years of daily closes (one chart request), for volatility, beta and the moves around earnings."""
    try:
        return _daily_closes(ticker)
    except Exception:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def load_bench() -> pd.Series | None:
    """The S&P 500 (SPY) over two years, shared by every report for beta."""
    try:
        return _daily_closes("SPY")
    except Exception:
        return None


@st.cache_data(ttl=43200, max_entries=600, show_spinner=False)
def load_filing_events(ticker: str, ua: str, version: int = 2) -> dict:
    """Late filings, restatements, auditor changes and amended annual reports from the SEC's submissions feed,
    plus the dates of its earnings releases (version 2)."""
    try:
        return fx.sec_filing_events(ticker, ua)
    except Exception:
        return {}


class _EmptyAnswer(Exception):
    """Yahoo sent an empty table (how it refuses some lookups): raised so the empty answer isn't cached."""


def load_insiders(ticker: str) -> dict:
    """Yahoo's six-month summary of insider buying and selling (taken from Form 4 filings); {} while Yahoo is
    refusing the lookup, without caching that empty answer, so it comes back once Yahoo does."""
    yp = _yahoo_profile_state()
    if _yahoo_summary_blocked() or time.time() < yp["ins_until"]:
        return {}
    # Yahoo answers a refused insider lookup with an empty table, not an error, while a company with no recent
    # trades still gets its table (just no buys or sells), so three empty tables in a row mean it's refusing this
    # server: stop asking for half an hour. An empty table isn't cached, so the section returns once Yahoo does.
    try:
        out = _load_insiders(ticker)
    except _EmptyAnswer:
        yp["ins_empty"] += 1
        if yp["ins_empty"] >= 3:
            yp["ins_until"], yp["ins_empty"] = time.time() + 1800, 0
        return {}
    yp["ins_empty"] = 0
    return out


@st.cache_data(ttl=21600, max_entries=400, show_spinner=False)
def _load_insiders(ticker: str) -> dict:
    try:
        df = yf.Ticker(ticker).insider_purchases
    except Exception:
        return {}
    if df is None or getattr(df, "empty", True) or len(df.columns) < 2:
        raise _EmptyAnswer(ticker)
    lab = df.columns[0]
    rows = {str(r[lab]).strip().lower(): r for _, r in df.iterrows()}

    def num(row_key: str, col: str) -> float:
        r = rows.get(row_key)
        try:
            return float(r[col]) if r is not None and col in r.index else float("nan")
        except (TypeError, ValueError):
            return float("nan")
    out = {"bought": num("purchases", "Shares"), "buys": num("purchases", "Trans"),
           "sold": num("sales", "Shares"), "sells": num("sales", "Trans"),
           "net": num("net shares purchased (sold)", "Shares"), "held": num("total insider shares held", "Shares"),
           "net_pct": num("% net shares purchased (sold)", "Shares")}
    active = any(pd.notna(out[k]) and out[k] > 0 for k in ("bought", "sold"))
    return out if active else {}


@st.cache_data(ttl=86400, max_entries=500, show_spinner=False)
def industry_peers(industry_key: str, exclude: str) -> list[tuple[str, str]]:
    """The biggest companies in the same Yahoo industry, as suggested rivals for the Compare tab."""
    try:
        df = yf.Industry(industry_key).top_companies
    except Exception:
        return []
    if df is None or getattr(df, "empty", True):
        return []
    out = []
    for sym, row in df.iterrows():
        sym = str(sym).upper().replace(".", "-")
        if sym != exclude and re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", sym):
            out.append((sym, nice_name(str(row.get("name") or sym))))
    return out[:8]


@st.cache_data(ttl=86400, max_entries=500, show_spinner=False)
def sec_peers(ticker: str, ua: str, revenue: float | None) -> list[tuple[str, str]]:
    """Rivals from the SEC: same industry (SIC) code, closest in revenue. Used when Yahoo's industry is unknown."""
    try:
        return fx.sec_sic_peers(ticker, ua, n=8, subject_revenue=revenue)
    except Exception:
        return []


def resolve_currency(t: str, mk: dict, ua: str, revenue: pd.Series | None = None) -> tuple[str | None, dict]:
    """Reporting currency for a company: Yahoo's if it answered, else USD for 10-K filers (the SEC's word), else
    for foreign filers the currency whose SEC-reported revenue matches the statements."""
    fc = mk.get("fin_currency")
    prof = {}
    if not fc or not mk.get("industry"):
        prof = load_profile(t, ua)
        if not fc and prof.get("form") == "10-K":
            fc = "USD"
        elif not fc and prof.get("form") and revenue is not None:
            fc = fx.match_currency(load_sec_revenue(t, ua), revenue)
    return fc, prof


@st.cache_data(ttl=3600, max_entries=700, show_spinner=False)
def peer_summary(t: str, src: str, ua: str, years: int, basis: str, th: tuple,
                 version: str = fx.SCORE_VERSION) -> dict:
    """The headline numbers for one company, run through the same pipeline as the main report (the score model's
    version is part of the cache key, so a model change rescores everyone)."""
    try:
        d = load_financials(t, src, ua, fx.SEC_FACTS_VERSION)
        mk = load_market(t)
        backup = alts = sd = None
        if d["source"].startswith("Yahoo"):
            # The same SEC cross-check the main report runs (it completes a half-loaded year and fills missing
            # lines), so a company's score here matches the one on its own report.
            try:
                sd = load_sec_frames(t, ua, fx.SEC_FACTS_VERSION)
                if fx.same_basis(d["inc"], sd["inc"], sd.get("currency"), mk.get("fin_currency")):
                    sd["inc"].attrs.update(currency=sd.get("currency"), taxonomy=sd.get("taxonomy"))
                    backup, alts = (sd["inc"], sd["bal"], sd["cf"]), sd.get("alts")
            except Exception:
                pass
        # Through the report's own cache, with the same key a report with default settings uses, so the
        # leaderboard's background run leaves each company's audit ready and its report skips the 0.4s of number
        # crunching
        pm = audit_cached(t, d.get("source") or "", str(list(d["inc"].columns[:1])), len(d["inc"].columns), years,
                          basis, backup is not None, version, getattr(fx, "_FILE_MTIME", 0.0),
                          d["inc"], d["bal"], d["cf"], backup, alts)
    except Exception as e:
        return {"ticker": t, "error": str(e)[:160]}
    fc, prof = resolve_currency(t, mk, ua, pm["revenue"] if "revenue" in pm.columns else None)
    pc = mk.get("price_currency")
    if fc and pc and fc != pc and not mk.get("fx_to_fin"):
        _rate = load_fx(pc, fc)
        if _rate:
            mk = {**mk, "fx_to_fin": _rate}
    fl = fx.detect_flags(pm, **dict(th))
    fin_co = (fx.is_financial(pm, mk.get("sector"), mk.get("industry") or prof.get("industry"))
              or bool(prof.get("financial")))
    lvl, head, _ = fx.verdict(fl, pm)
    if fin_co:
        lvl, head = "gray", "Not a fit (financial)"
    mcap = mk.get("market_cap")
    if not mcap and mk.get("price") and fc and pc == fc and "shares" in pm.columns and pd.notna(pm["shares"].iloc[-1]):
        mcap = float(mk["price"]) * float(pm["shares"].iloc[-1])  # same estimate as the main report
    mcap_f = (mcap if fc and pc == fc else mcap * mk["fx_to_fin"] if mcap and fc and mk.get("fx_to_fin") else None)
    v = fx.valuation(pm, mcap_f, mk.get("treasury_10y")) if mcap_f and not fin_co else {}
    oe = pm["owner_earnings"].dropna()
    ms = None if fin_co else fx.beneish_m(pm)
    zs = None if fin_co else fx.altman_z(pm, mcap_f)
    fs = None if fin_co else fx.piotroski_f(pm)
    qs = None if fin_co else fx.quality_score(pm, fl, ms, zs, fs, lvl)
    fin: dict = {}
    if fin_co:  # banks, REITs and insurers: their own score and numbers, for head-to-heads between them
        try:
            kind = fx.financial_kind(mk.get("sector"), mk.get("industry") or prof.get("industry"), prof.get("sic"))
            extras = d.get("fin") or (sd.get("fin") if isinstance(sd, dict) else None)
            if extras is None and kind != "Financial":
                extras = (load_sec_frames(t, ua, fx.SEC_FACTS_VERSION) or {}).get("fin")
            view = fx.financial_view(pm, kind, extras)
            fsc = fx.financial_score(pm, view, kind)
            vals = {lbl: float(ser.dropna().iloc[-1]) for lbl, ser, fmt in view["rows"]
                    if fmt == "pct" and ser.notna().any()}
            ffo = next((ser.dropna() for lbl, ser, _ in view["rows"] if lbl.startswith("Funds from")), None)
            if ffo is not None and len(ffo) >= 2 and ffo.iloc[0] > 0 and ffo.iloc[-1] > 0:
                vals["FFO growth a year"] = float((ffo.iloc[-1] / ffo.iloc[0]) ** (1 / (len(ffo) - 1)) - 1)
            fin = {"fin_kind": kind, "fin_score": fsc["score"] if fsc else None,
                   "fin_band": fsc["band"] if fsc else None, "fin_vals": vals,
                   "fin_checks": [(lv, ti) for lv, ti, _ in view["checks"]]}
        except Exception:
            fin = {}
    return {**fin,
        "score": qs["score"] if qs else None, "ticker": t, "name": mk.get("name") or d.get("name") or (prof.get("name") or t).title(), "level": lvl,
        "head": head,
        "years": f"{fx.fy_labels(pm)[0]}–{fx.fy_labels(pm)[-1]}",
        "oe_ni": fx.cumulative_oe_ratio(pm), "accruals": pm["accruals_ratio"].iloc[-1],
        "red": sum(f.level == "red" for f in fl), "amber": sum(f.level == "amber" for f in fl), "checks": len(fl),
        "top_flag": next((f"{f.title}" for lv in ("red", "amber") for f in fl if f.level == lv), None),
        "m": ms, "z": zs, "f": fs, "oe_yield": v.get("oe_yield") if v else None, "mcap": mcap_f, "cur": fc,
        "implied": fx.implied_growth(oe.iloc[-1], mcap_f, 0.09) if v and len(oe) else None,
        "rev_growth": fx.cagr(pm["revenue"]), "financial": fin_co, "capex_ocf": fx.cumulative_capex_ratio(pm),
        "sector": LB_SECTOR.get(t) or fx.sic_sector(prof.get("sic")) or _yahoo_sector(mk.get("sector")),
        # figures where Yahoo disagreed with the filing and the filing's number was used (see fx.reconcile)
        "sec_fixed": len((pm.attrs.get("data_check") or {}).get("corrected") or []),
    }


@st.cache_resource
def _lb_state() -> dict:
    """The leaderboard, shared by every visitor: scored in the background, kept for LB_TTL, and served stale
    while a fresh run is under way, so the home page never waits on it. `partial` fills up during the very first
    run (no saved copy), so the table appears company by company instead of after the whole run."""
    return {"rows": None, "at": 0.0, "scored": 0.0, "running": False, "done": 0, "partial": [],
            "seeded": False, "lock": threading.Lock()}


CARRY_MAX = 36 * 3600  # a company that fails to load keeps its last good row for up to this long
LB_BOOT_GRACE = 600  # seconds after a restart before a loaded copy is rescored
LB_FIELDS = ("capex_ocf", "cur", "sector", "sec_fixed")  # newest row field; rows without it are refreshed once


def _lb_run(ua: str):
    s = _lb_state()
    n = len(LEADERBOARD)
    with s["lock"]:
        prev = {r["ticker"]: r for r in (s["rows"] or [])
                if not r.get("error") and s.get("version") == fx.SCORE_VERSION}

    def one(t: str) -> dict:
        args = (t, "Auto", ua, 4, "total", DEFAULT_TH, fx.SCORE_VERSION)
        try:
            r = peer_summary(*args)
            if r.get("error"):  # usually Yahoo rate-limiting a burst: one more try after a pause
                time.sleep(3)
                peer_summary.clear(*args)
                r = peer_summary(*args)
        except Exception as e:
            r = {"ticker": t, "error": str(e)[:160]}
        if r.get("error") and t in prev and time.time() - (prev[t].get("at") or 0) < CARRY_MAX:
            r = prev[t]  # a passing Yahoo or SEC hiccup doesn't drop a company off the board
        elif not r.get("error"):
            try:
                # cached here so the table can give white logos a dark tile without a request per row
                light = logo_light(t)
            except Exception:
                light = False
            r = {**r, "light": light, "at": time.time()}
        with s["lock"]:
            s["done"] += 1
            if s["rows"] is None or s.get("version") != fx.SCORE_VERSION:
                s["partial"].append(r)
        return r

    try:
        s["done"] = 0
        # Each company is a few Yahoo requests plus one SEC download, and a bigger burst gets rate-limited on
        # Streamlit's shared servers. Three at a time when there's nothing to show yet; two for a refresh behind a
        # table that's already showing, so visitors' own reports aren't slowed while it runs.
        first = not prev
        with ThreadPoolExecutor(3 if first else 2, thread_name_prefix="leaderboard") as ex:
            rows = list(ex.map(one, [t for t, _, _ in LEADERBOARD]))
        good = sum(not r.get("error") for r in rows)
        with s["lock"]:
            had = sum(not r.get("error") for r in s["rows"]) if s["rows"] else -1
            if good >= had or good >= 0.8 * n or s.get("version") != fx.SCORE_VERSION:
                s["rows"], s["scored"], s["version"], s["from_copy"] = rows, time.time(), fx.SCORE_VERSION, False
            # a run that lost many companies (Yahoo blocking a burst) is retried in 15 minutes, not 6 hours
            s["at"] = time.time() if good >= 0.8 * n else time.time() - LB_TTL + 900
            s["partial"] = []
    finally:
        s["running"] = False


def _lb_seed(s: dict) -> None:
    """Once per server start: load the saved copy (see lbsnap.py) so the table shows at once. It's rescored in the
    background as soon as it's older than LB_TTL, like any other copy."""
    s["seeded"] = True
    if not LB_SNAPSHOT_URL:
        return
    try:
        r = requests.get(LB_SNAPSHOT_URL, timeout=4)
        got = lbsnap.load(r.text, fx.SCORE_VERSION, LB_TICKERS) if r.ok else None
    except Exception:
        got = None
    if got:
        rows, scored = got
        s["rows"], s["scored"], s["version"], s["from_copy"] = rows, scored, fx.SCORE_VERSION, True
        # Rescored when it would have been anyway, but not in the first ten minutes after a restart, when the first
        # visitors' reports need the server more. Missing a lot of today's list (it changed since the copy was
        # saved): ten minutes too, rather than six hours.
        soon = time.time() - LB_TTL + LB_BOOT_GRACE
        s["at"] = max(scored, soon) if len(rows) >= 0.9 * len(LEADERBOARD) else soon


def _lb_csv(ok_rows: list[dict], scored: float) -> bytes:
    """The leaderboard as CSV, best score first; kept for the run it came from, so it's built once, not per click."""
    s = _lb_state()
    if s.get("csv_for") == (scored, len(ok_rows)):
        return s["csv"]
    first = {}
    for i, r in enumerate(ok_rows):  # sorted best first, so a score's first position is its rank (ties share it)
        first.setdefault(r["score"], i + 1)
    names, groups = {t: n for t, n, _ in LEADERBOARD}, LB_GROUP
    out = pd.DataFrame([{
        "Rank": first[r["score"]], "Ticker": r["ticker"], "Company": names.get(r["ticker"], r.get("name")),
        "Sector": groups.get(r["ticker"], ""), "Score (out of 10)": r["score"], "Verdict": r.get("head"),
        "Cash backing (owner earnings / net income)": r.get("oe_ni"), "Red flags": r.get("red"),
        "Amber flags": r.get("amber"), "Owner-earnings yield": r.get("oe_yield"),
        "Market cap ($bn)": round(r["mcap"] / 1e9, 1) if r.get("mcap") else None, "Years": r.get("years"),
        "Report": f"{APP_URL}/?ticker={r['ticker']}"} for r in ok_rows]).to_csv(index=False, float_format="%.4g")
    s["csv"], s["csv_for"] = out.encode(), (scored, len(ok_rows))
    return s["csv"]


def search_scores() -> dict:
    """{ticker: [score, band]} for the leaderboard's companies, shown as a badge in the search suggestions.
    Read from the shared leaderboard (never starts a scoring run); empty until it has been scored."""
    s = _lb_state()
    if s.get("version") != fx.SCORE_VERSION or not s["rows"]:
        return {}
    out = {}
    for r in s["rows"]:
        if not r.get("error") and r.get("score") is not None and r["ticker"] in LB_TICKERS:
            sc = float(r["score"])
            out[r["ticker"]] = [round(sc, 1), "Strong" if sc >= 8 else "Solid" if sc >= 6 else "Mixed" if sc >= 4
                                else "Weak"]
    return out


def leaderboard(ua: str) -> tuple[list | None, float, bool, int, bool]:
    """(rows, when they were scored, whether a run is under way, companies done so far in that run, complete).
    Before the first full run finishes, rows are the companies scored so far (complete is False), or None when
    none are. Starts a background run when the rows are missing or older than LB_TTL."""
    s = _lb_state()
    with s["lock"]:
        if not s["seeded"]:
            _lb_seed(s)
        listed = {r["ticker"] for r in s["rows"] or []}
        stale = (s["rows"] is None or time.time() - s["at"] > LB_TTL or s.get("version") != fx.SCORE_VERSION
                 # the list changed in a deploy: rescore now, not in six hours (a loaded copy waits its grace period)
                 or (not LB_TICKERS <= listed and not s.get("from_copy"))
                 # rows from before a field was added (a deploy): refresh behind the table that's showing
                 or (not s.get("from_copy") and s["rows"] is not None
                     and not any(LB_FIELDS[-1] in r for r in s["rows"] if not r.get("error"))))
        if stale and not s["running"]:
            s["running"], s["done"] = True, 0
            _pool().submit(_lb_run, ua)
        current = s.get("version") == fx.SCORE_VERSION  # never show rows scored by an older model
        if s["rows"] is not None and current:
            return s["rows"], s["scored"], s["running"], s["done"], True
        return (list(s["partial"]) or None), s["scored"], s["running"], s["done"], False


@st.cache_data(ttl=86400, max_entries=1000, show_spinner=False)
def load_profile(ticker: str, ua: str) -> dict:
    """SEC name, SIC industry and annual form: the fallback when Yahoo's profile endpoint is blocked. A new holding
    company with no annual report yet counts as a 10-K filer when it files US forms (8-K, 10-Q)."""
    return fx.sec_profile(ticker, ua)


@st.cache_data(ttl=86400, max_entries=2000, show_spinner=False)
def search_company(query: str) -> list[tuple[str, str]]:
    """Company-name search, so people can type 'costco' instead of knowing COST."""
    try:
        quotes = yf.Search(query, max_results=8).quotes
        return [(q["symbol"], q.get("longname") or q.get("shortname") or q["symbol"])
                for q in quotes if q.get("quoteType") == "EQUITY" and "." not in q["symbol"]][:4]
    except Exception:
        return []


@st.cache_data(ttl=86400, max_entries=25, show_spinner=False)  # whole 10-Ks: a few MB each
def load_edgar(ticker: str, ua: str, parser_version: str = fx.PARSER_VERSION) -> dict:
    return fx.edgar_latest_annual(ticker, ua)


@st.cache_data(ttl=3600, max_entries=8, show_spinner=False)  # uploaded annual reports
def load_pdf(data: bytes) -> str:
    return fx.pdf_to_text(data)


@st.cache_data(ttl=86400, max_entries=30, show_spinner=False)
def split_sections(text: str, parser_version: str = fx.PARSER_VERSION, form: str | None = "10-K") -> dict:
    return fx.extract_sections(text, form)


def _anthropic():
    """Imported on first use: only the optional 'Write the memo with Claude' button needs it, and loading it at
    startup added about a second to every cold start."""
    import anthropic
    return anthropic


def stream_memo(api_key: str, model: str, system: str, user: str):
    client = _anthropic().Anthropic(api_key=api_key)
    with client.messages.stream(
        model=model, max_tokens=4000, system=system,
        messages=[{"role": "user", "content": user}],
    ) as s:
        yield from s.text_stream


def looks_like_ticker(q: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z]{1,5}([.\-][A-Za-z]{1,2})?", q.strip()))


def clean_ticker(s: str | None) -> str:
    s = re.sub(r"^\s*([A-Za-z]{1,5})\s*[/ ]\s*([A-Za-z])\s*$", r"\1-\2", s or "")  # BRK/B, BRK B -> BRK-B
    t = re.sub(r"[^A-Za-z.\-]", "", s).upper()[:10]
    return re.sub(r"^([A-Z]{1,5})\.([ABC])$", r"\1-\2", t)  # BRK.B -> BRK-B, the way Yahoo writes share classes


# ---------------------------------------------------------------------------
# Chart helpers
# ---------------------------------------------------------------------------

def scale_for(values) -> tuple[float, str]:
    mx = max((abs(v) for v in values if v == v), default=0)
    return (1e9, "bn") if mx >= 1e9 else (1e6, "m")


def style(fig: go.Figure, title: str, ytitle: str = "", pct: bool = False, h: int = 400) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0.02, font=dict(size=15, color="#0F172A", family=FONT)),
        height=h, font=dict(size=13, family=FONT, color="#334155"),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=16, r=18, t=52, b=10), barcornerradius=4,
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0, font=dict(size=12)),
        hovermode="x unified",
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#CBD5E1", font=dict(family=FONT, color="#0F172A")),
    )
    fig.update_yaxes(title=ytitle, gridcolor="#EEF2F7", zerolinecolor="#CBD5E1", linecolor="#E3E8EF",
                     tickformat=".0%" if pct else None)
    fig.update_xaxes(showgrid=False, type="category", linecolor="#E3E8EF")
    return fig


def metrics_grid(df: pd.DataFrame, highlight: tuple = ("= ",)) -> None:
    """A year-by-year numbers table as plain HTML. st.dataframe's grid made the browser fetch and start a 1.5 MB
    library (plus Arrow) for a table of a dozen rows; this draws instantly and reads the same."""
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    body = "".join(
        ("<tr class='hl'>" if str(i).startswith(highlight) else "<tr>") + f"<td>{html.escape(str(i))}</td>"
        + "".join(f"<td class='num'>{html.escape(str(v))}</td>" for v in row) + "</tr>"
        for i, row in zip(df.index, df.itertuples(index=False)))
    show(f"<div class='tblwrap'><table class='scoretbl mtbl'><thead><tr><th></th>{head}</tr></thead>"
         f"<tbody>{body}</tbody></table></div>")


def chart(fig: go.Figure):
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)


def score_hex(score: float) -> str:
    """Score -> tile colour: red under 4, amber 4-6, blue 6-8, green 8 and above, shaded within each band."""
    stops = [(0, (180, 35, 24)), (4, (240, 68, 56)), (4.01, (220, 104, 3)), (6, (247, 144, 9)), (6.01, (21, 112, 239)),
             (8, (83, 177, 253)), (8.01, (3, 152, 85)), (10, (50, 213, 131))]
    sc = max(0.0, min(10.0, float(score)))
    for (a, ca), (b_, cb) in zip(stops, stops[1:]):
        if a <= sc <= b_:
            t = (sc - a) / (b_ - a) if b_ > a else 0
            return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))
    return "#98A2B3"


LB_FILTERS = {  # name: (what it means, test on a leaderboard row)
    "Score 8+": ("a score of 8 or more out of 10", lambda r: (r.get("score") or 0) >= 8),
    "No red flags": ("no red flag in the accounting", lambda r: (r.get("red") or 0) == 0),
    "Cash-backed": ("owner earnings at least 80% of reported profit",
                    lambda r: r.get("oe_ni") is not None and pd.notna(r.get("oe_ni")) and r["oe_ni"] >= 0.8),
    "Owner-earnings yield 4%+": ("owner earnings at least 4% of the market value, near what a Treasury bond pays",
                                 lambda r: r.get("oe_yield") is not None and pd.notna(r.get("oe_yield"))
                                 and r["oe_yield"] >= 0.04),
    "Growing 10%+": ("revenue up at least 10% a year",
                     lambda r: r.get("rev_growth") is not None and pd.notna(r.get("rev_growth"))
                     and r["rev_growth"] >= 0.10),
}


def leaderboard_map(rows: list[dict], group_of: dict, short: dict) -> go.Figure:
    caps = [r.get("mcap") for r in rows if r.get("mcap") and r["mcap"] > 0]
    fill = float(pd.Series(caps).median()) if caps else 1.0
    ids, labels, parents, values, colors, hover, text = [], [], [], [], [], [], []
    for g in dict.fromkeys(group_of.get(r["ticker"], "Other") for r in rows):
        ids.append(f"g:{g}"); labels.append(g); parents.append(""); values.append(0); colors.append("#E2E8F0")
        hover.append(g); text.append("")
    for r in rows:
        cap = r.get("mcap") if r.get("mcap") and r["mcap"] > 0 else fill
        band = "Strong" if r["score"] >= 8 else "Solid" if r["score"] >= 6 else "Mixed" if r["score"] >= 4 else "Weak"
        cash = "n/a" if r.get("oe_ni") is None or pd.isna(r["oe_ni"]) else f"{r['oe_ni']:.0%}"
        ids.append(r["ticker"]); labels.append(r["ticker"]); parents.append(f"g:{group_of.get(r['ticker'], 'Other')}")
        values.append(cap); colors.append(score_hex(r["score"])); text.append(f"{r['score']:.1f}")
        hover.append(f"<b>{html.escape(short.get(r['ticker'], r['name']))}</b><br>Score {r['score']:.1f} · {band}"
                     f"<br>{html.escape(r['head'])}<br>Cash backing {cash}"
                     + (f"<br>Market value {fx.fmt_money(r['mcap'], '$')}" if r.get("mcap") else ""))
    fig = go.Figure(go.Treemap(
        ids=ids, labels=labels, parents=parents, values=values, branchvalues="remainder",
        marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2), pad=dict(t=26, l=3, r=3, b=3)),
        text=text, texttemplate="<b>%{label}</b><br>%{text}", textposition="middle center",
        textfont=dict(family=FONT, size=15, color=["#334155" if i.startswith("g:") else "#FFFFFF" for i in ids]),
        hovertext=hover, hoverinfo="text",
        pathbar=dict(visible=False), tiling=dict(packing="squarify"), root=dict(color="rgba(0,0,0,0)")))
    fig.update_layout(template="fa_plotly", height=560 if len(rows) <= 60 else 760, margin=dict(l=0, r=0, t=6, b=0),
                      paper_bgcolor="rgba(0,0,0,0)", font=dict(family=FONT, size=13, color="#334155"),
                      uniformtext=dict(minsize=9, mode="hide"),  # tiny tiles drop their label instead of a smudge
                      hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#CBD5E1", font=dict(family=FONT, color="#0F172A")))
    return fig


WEB_SHORT = {"cash": "Cash backing", "checks": "Red-flag checks", "accruals": "Accruals", "beneish": "Beneish M",
             "altman": "Altman Z", "piotroski": "Piotroski F"}
BAND_HEX = {"Strong": "#12B76A", "Solid": "#2E90FA", "Mixed": "#F79009", "Weak": "#F04438"}


def score_web(q: dict) -> go.Figure:
    """A radar of the score's parts: each spoke is filled to the share of that part's points earned."""
    parts = q["parts"]
    names = [WEB_SHORT.get(p_["key"], p_["label"].split(" (")[0]) for p_ in parts]
    share = [p_["points"] / p_["max"] if p_["max"] else 0 for p_ in parts]
    col = BAND_HEX.get(q["band"], "#2E90FA")
    r, g, b = int(col[1:3], 16), int(col[3:5], 16), int(col[5:7], 16)
    fig = go.Figure(go.Scatterpolar(
        r=share + share[:1], theta=names + names[:1], fill="toself", fillcolor=f"rgba({r},{g},{b},0.28)",
        line=dict(color=col, width=2.5), marker=dict(size=6, color=col),
        customdata=[f"{p_['points']:.1f} of {p_['max']:.1f} points" for p_ in parts + parts[:1]],
        hovertemplate="<b>%{theta}</b><br>%{customdata}<extra></extra>"))
    fig.update_layout(
        template="fa_plotly", height=300, margin=dict(l=100, r=100, t=24, b=24), showlegend=False,  # room for "Beneish M"
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(size=12, family=FONT, color="#334155"),
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#CBD5E1", font=dict(family=FONT, color="#0F172A")),
        polar=dict(bgcolor="rgba(0,0,0,0)",
                   radialaxis=dict(range=[0, 1], showticklabels=False, ticks="", gridcolor="#E3E8EF",
                                   linecolor="rgba(0,0,0,0)", tickvals=[0.25, 0.5, 0.75, 1]),
                   angularaxis=dict(gridcolor="#E3E8EF", linecolor="#E3E8EF", tickfont=dict(size=12))))
    return fig


def badge(f: fx.Flag) -> str:
    label = {"red": "✕ RED FLAG", "amber": "! WATCH", "green": "✓ PASS"}[f.level]
    return (
        f'<div class="flag flag-{f.level}" role="note"><div class="flag-check"><span class="pill">{label}</span>'
        f"{html.escape(f.check)}</div><div class='flag-title'>{html.escape(f.title)}</div>"
        f"<div class='flag-detail'>{html.escape(f.detail)}</div></div>"
    )


# ---------------------------------------------------------------------------
# State: ?ticker=NVDA in the URL makes every audit shareable
# ---------------------------------------------------------------------------

# For the hourly keep-awake job: the latest complete leaderboard scores as JSON, which it saves to the lb-data branch
# so a restarted app can show the table at once (see lbsnap.py). Nothing is saved until a full run exists.
if st.query_params.get("lb") == "json":
    _r, _sc, _, _, _complete = leaderboard(secret("SEC_USER_AGENT"))
    st.code(lbsnap.export(_r if _complete else None, fx.SCORE_VERSION, _sc, len(LEADERBOARD)), language=None)
    st.stop()

ss = st.session_state
if "ticker" not in ss:
    ss["ticker"] = clean_ticker(st.query_params.get("ticker")) or None
    ss["_url_ticker_raw"] = st.query_params.get("ticker")  # checked below: a name in the link ('?ticker=apple')
ss.setdefault("recent", [])


def set_ticker(t: str):
    ss["ticker"] = clean_ticker(t)
    ss["vs"] = None
    ss["portfolio"] = None
    ss.pop("search_q", None)
    for k in ("vs", "portfolio"):
        if k in st.query_params:
            del st.query_params[k]


def set_vs(a: str | None, b: str | None):
    """Head-to-head view of two companies (typed as 'AAPL vs MSFT' or 'coca cola vs pepsi', picked in the compare
    boxes, or opened as ?vs=AAPL,MSFT). Names are turned into tickers on the page itself (resolve_side)."""
    ss["vs"], ss["ticker"] = [(a or "").strip() or None, (b or "").strip() or None], None
    ss["portfolio"] = None
    ss.pop("vs_note", None)
    ss.pop("search_q", None)
    if "ticker" in st.query_params:
        del st.query_params["ticker"]


def parse_vs(q: str) -> list[str] | None:
    """'AAPL vs MSFT', 'aapl v. msft', 'coca cola versus pepsi' -> the two sides as typed (tickers or names, up to
    40 characters each), else None. A side that names the same thing as the other gives None."""
    mt = re.fullmatch(r"\s*([A-Za-z0-9&'.\- ]{1,40}?)\s+(?:vs\.?|v\.?|versus)\s+([A-Za-z0-9&'.\- ]{1,40}?)\s*",
                      q or "", re.I)
    if not mt:
        return None
    a, b = (" ".join(g.split()) for g in (mt.group(1), mt.group(2)))
    return [a, b] if a and b and a.lower() != b.lower() else None


SECURITY_KIND = {"W": "warrants", "WT": "warrants", "WS": "warrants", "U": "units", "UN": "units", "R": "rights",
                 "RT": "rights", "Z": "notes or other securities", "P": "preferred shares"}


def other_security(t: str) -> tuple[str, str, str] | None:
    """(main ticker, company name, what this one is) when `t` is a warrant, unit, right, note or preferred share
    listed under a company whose main ticker is different (from the SEC's ticker file)."""
    try:
        ua = secret("SEC_USER_AGENT")
        cik = fx.sec_ticker_map(ua).get(t)
        main, name = fx.sec_cik_tickers(ua).get(cik, (None, None)) if cik is not None else (None, None)
    except Exception:
        return None
    if not main or main == t:
        return None
    md = re.fullmatch(r"[A-Z]{1,5}-(P[A-Z]?|WT|WS|UN?|RT?)", t)
    if md:
        kind = SECURITY_KIND["P" if md.group(1).startswith("P") else md.group(1)]
    elif len(t) == 5 and t[-1] in "WURZ" and (main.startswith(t[:4]) or t.startswith(main)):
        kind = SECURITY_KIND[t[-1]]
    else:
        return None
    return main, nice_name(name), kind


@st.cache_data(ttl=86400, show_spinner=False, max_entries=2000)
def name_to_ticker(q: str, first_word: bool = False) -> str | None:
    """A company name ('coca cola', 'bank of america', 'jp morgan') to its ticker, from the SEC's list (well-known
    names first, then roughly largest first). With first_word, only a name whose first word is exactly `q` counts:
    'ford' means Ford Motor (F), but 'dis' isn't Discover, so DIS stays Disney."""
    words = re.findall(r"[a-z0-9]+", (q or "").lower())
    key = "".join(words)
    if len(key) < 3:
        return None
    uni = ticker_universe(secret("SEC_USER_AGENT"))
    loose = None
    for t, n in uni:
        nw = re.findall(r"[a-z0-9]+", str(n).lower())
        if not nw:
            continue
        if first_word:
            if nw[0] == key:
                return t
            continue
        if "".join(nw).startswith(key) and nw[0].startswith(words[0]):
            return t
        if loose is None and len(words) > 1 and all(any(w_.startswith(x) for w_ in nw) for x in words):
            loose = t  # every word typed starts a word of the name ('morgan stanley' in any order)
    return loose


def resolve_side(q: str) -> str:
    """A ticker as typed ('AAPL', 'aapl'), or a company name ('apple', 'coca cola', 'costco') turned into its
    ticker. A bond, warrant or unit (TMUSZ) becomes the company's shares."""
    raw = " ".join(str(q or "").split())
    t = clean_ticker(raw)
    try:
        smap = fx.sec_ticker_map(secret("SEC_USER_AGENT"))
    except Exception:
        smap = {}
    if looks_like_ticker(raw) and t in smap:
        if not raw.isupper():  # typed in lower case: 'ford' is Ford Motor, not the FORD ticker
            t = name_to_ticker(raw, first_word=True) or t
        o = other_security(t) if (len(t) == 5 and t[-1] in "WURZ") or "-" in t else None
        return o[0] if o else t
    hit = name_to_ticker(raw)
    if hit:
        return hit
    hits = search_company(raw)
    return hits[0][0] if hits else t


def _name_in_link() -> None:
    """A link with a company name where the ticker goes ('?ticker=apple', '?ticker=coca cola', '?ticker=APPLE')
    opens that company instead of failing to load a ticker that doesn't exist."""
    raw = " ".join(str(ss.pop("_url_ticker_raw", None) or "").split())
    if not raw or not ss.get("ticker"):
        return
    try:
        smap = fx.sec_ticker_map(secret("SEC_USER_AGENT"))
    except Exception:
        return
    t = ss["ticker"]
    if raw != raw.upper() or " " in raw:  # typed like a name: 'apple', 'coca cola', 'ford'
        hit = resolve_side(raw)
    elif t not in smap and t not in LB_SECTOR and re.fullmatch(r"[A-Z]{4,}", t):  # 'APPLE': not a ticker anywhere
        hit = name_to_ticker(t.lower(), first_word=True)
    else:
        hit = None
    if hit and hit != t and hit in smap:
        ss["ticker"] = hit
        st.query_params["ticker"] = hit


_name_in_link()


def _vs_from_url(v: str) -> list | None:
    """?vs=AAPL,MSFT opens the comparison; ?vs=AAPL (or AAPL,AAPL) opens the compare page with AAPL in the
    first box, so a half-made link still lands somewhere useful."""
    parts = [p_.strip() for p_ in str(v or "").split(",")][:2]
    parts = [p_ or None for p_ in parts] + [None] * (2 - len(parts))
    if not any(parts):
        return None
    if parts[0] and parts[1] and parts[0].lower() == parts[1].lower():
        parts[1] = None
    return parts if parts[0] else [parts[1], None]


if "vs" not in ss:
    ss["vs"] = _vs_from_url(st.query_params.get("vs"))


PORTFOLIO_MAX = 15


_NUM = re.compile(r"^\$?\d[\d,]*(?:\.\d+)?%?$")
_WEIGHTED = re.compile(r"^(.*?\S)\s*(?:[:=]\s*|\s+)\$?(\d[\d,]*(?:\.\d+)?)\s*%?$")


def _wfmt(w: float) -> str:
    """12500.0 -> '12500', 30.5 -> '30.5' (never '1.25e+06')."""
    return f"{w:.4f}".rstrip("0").rstrip(".")


def split_weight(entry: str) -> tuple[str, float | None]:
    """'AAPL:30', 'AAPL 30', 'AAPL 30%', 'AAPL $12,500' -> ('AAPL', 30.0 / 12500.0); 'AAPL' or '3M' -> (name, None)."""
    x = " ".join(str(entry or "").split())
    m_ = _WEIGHTED.match(x)
    if m_ and not _NUM.match(m_.group(1)):
        try:
            w = float(m_.group(2).replace(",", ""))
        except ValueError:
            w = 0.0
        if w > 0:
            return m_.group(1).strip(), w
    return x, None


def parse_portfolio(text: str | None) -> list[str]:
    """'AAPL, MSFT, NVDA' or 'AAPL MSFT NVDA' or one per line; names work too ('coca cola, apple'). Commas,
    semicolons or new lines separate entries when there are any (so a name can have spaces); otherwise spaces do.
    An amount after a name ('AAPL 30', 'MSFT: 12,500', 'KO 10%') is its weight, kept as 'AAPL:30'."""
    t = str(text or "").strip()
    if re.search(r"[,;\n]", t):
        parts: list[str] = []
        for p_ in re.split(r"[;\n]+|,(?!\d{3}(?:\D|$))|,(?=\d{3}\d)", t):  # '12,500' stays one number
            parts.append(p_)
    else:
        parts = []
        for tok in t.split():
            if _NUM.match(tok) and parts and split_weight(parts[-1])[1] is None:
                parts[-1] = f"{parts[-1]} {tok}"  # 'AAPL 30 MSFT 20': a number belongs to the name before it
            else:
                parts.append(tok)
    out: list[str] = []
    seen: set[str] = set()
    for raw in parts:
        name, w = split_weight(raw)
        name = name.strip(" :=")[:40]
        if not name or _NUM.match(name) or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append(f"{name}:{_wfmt(w)}" if w else name)
    return out[:40]


def open_portfolio(entries: list[str] | None = None):
    """The portfolio check page; with entries, they're checked straight away."""
    ss["portfolio"], ss["ticker"], ss["vs"] = list(entries or []), None, None
    ss.pop("search_q", None)
    for k in ("ticker", "vs"):
        if k in st.query_params:
            del st.query_params[k]


if "portfolio" not in ss:
    ss["portfolio"] = (parse_portfolio(st.query_params.get("portfolio"))
                       if "portfolio" in st.query_params and not ss.get("ticker") and not ss.get("vs") else None)


def open_compare(a: str | None = None):
    """The compare page with its two pick boxes; `a` (the company being viewed) fills the first."""
    set_vs(a, None)
    for k in ("cmp_page_a", "cmp_page_b", "cmp_page_sync"):
        ss.pop(k, None)


def go_home():
    ss["ticker"] = None
    ss["vs"] = None
    ss["portfolio"] = None
    ss.pop("search_q", None)
    for k in ("ticker", "vs", "portfolio"):
        if k in st.query_params:
            del st.query_params[k]


def settings_panel() -> dict:
    owner_key, owner_ua = secret("ANTHROPIC_API_KEY"), secret("SEC_USER_AGENT")
    with st.popover("Settings", icon=":material/tune:", width="stretch",
                    help="Data source, history length, CapEx basis and red-flag thresholds"):
        st.markdown("**Data**")
        source = st.radio(
            "Financial data source", ["Auto", "Yahoo Finance", "SEC EDGAR XBRL"], key="set_source",
            help="Auto tries live Yahoo Finance first and falls back to the SEC's XBRL data (the numbers exactly "
                 "as filed in each 10-K). SEC data goes back about 15 years.",
        )
        ss.setdefault("set_years", 4)  # default via session state, so the 10-year button can change it cleanly
        years = st.slider("Years of history", 3, 10, key="set_years",
                          help="Yahoo provides 4 fiscal years. Pick SEC EDGAR XBRL for up to 10.")
        basis_label = st.radio(
            "CapEx in owner earnings",
            ["Total CapEx (conservative)", "Maintenance CapEx (Greenwald estimate)"], key="set_basis",
            help="Buffett subtracts only the CapEx needed to stay in place. Companies don't disclose it, so the "
                 "default subtracts all CapEx. The Greenwald option strips out growth CapEx "
                 "(PP&E-to-sales × the increase in sales), which is fairer to fast-growing companies.",
        )
        st.markdown("**Red-flag thresholds**")
        accrual_limit = st.slider("Accruals ratio warning (%)", 1, 20, 5, key="set_acc") / 100
        bloat_margin = st.slider("Receivables / inventory growth above revenue (pts)", 1, 25, 5, key="set_bloat") / 100
        materiality = st.slider("…only if the excess build is at least (% of revenue)", 0.1, 3.0, 0.5, 0.1,
                                key="set_mat") / 100
        capex_limit = st.slider("CapEx / operating cash flow red line (%)", 30, 100, 80, key="set_capex") / 100
        st.markdown("**Optional keys**")
        api_in = st.text_input("Anthropic API key (optional)", type="password", key="set_api",
                               help="Optional. The 10-K analysis is free without it; a key lets Claude write the "
                                    "memo instead. Used for this session only, never stored.")
        if owner_key:
            st.caption("✓ The app owner's Claude key is active.")
        ua_in = st.text_input("SEC contact (name + email)", key="set_ua",
                              help="The SEC requires a contact email on every request.")
        if owner_ua:
            st.caption("✓ SEC contact provided by the app owner.")
        model = st.text_input("Claude model", value=DEFAULT_MODEL, key="set_model")
    return dict(
        src_key={"Auto": "Auto", "Yahoo Finance": "Yahoo Finance", "SEC EDGAR XBRL": "SEC"}[source],
        years=years, capex_basis="maintenance" if basis_label.startswith("Maintenance") else "total",
        thresholds=dict(accrual_limit=accrual_limit, bloat_margin=bloat_margin, capex_limit=capex_limit,
                        materiality=materiality),
        api_key=api_in or owner_key, sec_ua=ua_in.strip() or owner_ua, model=model,
    )


def _ten_years():
    ss["set_source"], ss["set_years"] = "SEC EDGAR XBRL", 10


def _four_years():
    ss["set_source"], ss["set_years"] = "Auto", 4


def _resend_list():
    ss.pop("_tk_sent", None)


def _noop():
    pass


def _search_list() -> list | None:
    """The full company list for a search box, if this visit hasn't had it. On a visit's first run it comes at the
    end of the page instead (send_search_list), so the page paints first; the boxes wait for it ("defer")."""
    if ss.get("_tk_sent") or _TK_FIRST_RUN:
        return None
    return ticker_universe(secret("SEC_USER_AGENT"))


def search_bar(compact: bool) -> dict:
    """Live search (suggestions with logos as you type) plus the settings popover."""
    with st.container(key="searchbar_compact" if compact else "searchbar"):
        c_search, c_set = st.columns([5, 1.25], vertical_alignment="center", gap="small")
        with c_search:
            # The ~8,000-company list (~270 KB) goes to the browser once per session; the search box keeps it and
            # asks again ("need") if it ever renders without it.
            universe = _search_list()
            res = _ticker_search_component()(
                key="tk_band" if compact else "tk_hero",
                data={"list": universe, "popular": POPULAR_SEARCH, "scores": search_scores(),
                      "placeholder": "Search another company or ticker" if compact
                      else "Search a company or ticker, e.g. NVDA or Costco",
                      "compact": compact, "shortcut": True, "current": ss.get("ticker") or "",
                      "defer": _TK_FIRST_RUN},
                on_picked_change=_noop, on_submitted_change=_noop, on_need_change=_resend_list,
            )
            if universe and len(universe) > len(PRETTY_NAMES):
                ss["_tk_sent"] = True
        with c_set:
            cfg = settings_panel()
    picked = getattr(res, "picked", None)
    submitted = getattr(res, "submitted", None)
    if picked:
        set_ticker(picked)
        st.rerun()
    elif submitted:
        pair = parse_vs(submitted)
        if pair:
            set_vs(*pair)
        elif looks_like_ticker(submitted):
            set_ticker(submitted)
        else:
            ss["search_q"] = submitted
        st.rerun()
    return cfg


def _pill(zone: str, text: str) -> str:
    return f"<span class='pill {zone}'>{html.escape(text)}</span>"


def chip_row(items: list[tuple[str, str]], key: str, label: str | None = None, center: bool = False,
             home: bool = False, light: bool = False, compare: bool = True, portfolio: bool = True):
    with st.container(horizontal=True, horizontal_alignment="center" if center else "left", key=key,
                      gap="small", vertical_alignment="center"):
        if home:
            st.button("Home", key=f"{key}__home", icon=":material/home:", on_click=go_home)
            if compare:
                st.button("Compare", key=f"{key}__cmp", icon=":material/compare_arrows:", on_click=open_compare,
                          args=(ss.get("ticker"),), help="Put this company head to head with any other")
            if portfolio:
                st.button("Portfolio", key=f"{key}__pf", icon=":material/work:", on_click=open_portfolio,
                          help="Check all your holdings at once")
        if label:
            st.markdown(f"<span class='chip-label{' light' if light else ''}'>{html.escape(label)}</span>",
                        unsafe_allow_html=True,
                        width="content")
        for sym, text in items:
            st.button(text, key=f"{key}_{sym}", on_click=set_ticker, args=(sym,))


def vs_row(pairs: list[tuple[str, str]], key: str, label: str | None = None, light: bool = False,
           pick_for: str | None = None):
    with st.container(horizontal=True, key=key, gap="small", vertical_alignment="center"):
        if label:
            st.markdown(f"<span class='chip-label{' light' if light else ''}'>{html.escape(label)}</span>",
                        unsafe_allow_html=True, width="content")
        for a, b in pairs:
            st.button(f"{a} vs {b}", key=f"{key}_{a}_{b}", on_click=set_vs, args=(a, b))
        if pick_for:  # any other company, picked in the compare page's boxes
            st.button(f"{pick_for} vs any company…", key=f"{key}__pick", icon=":material/compare_arrows:",
                      on_click=open_compare, args=(pick_for,))


def side_picker(state_key: str, placeholder: str) -> bool:
    """One of the compare page's two boxes: the same live search as the main bar (names, tickers, logos), but
    picking a company fills the box instead of opening its report. True when this run changed the pick."""
    universe = _search_list()
    res = _ticker_search_component()(
        key=f"{state_key}_box",
        data={"list": universe, "popular": POPULAR_SEARCH, "scores": search_scores(), "placeholder": placeholder,
              "compact": True, "shortcut": False, "mode": "pick", "value": ss.get(state_key) or "",
              "defer": _TK_FIRST_RUN},
        on_picked_change=_noop, on_submitted_change=_noop, on_need_change=_resend_list,
    )
    if universe and len(universe) > len(PRETTY_NAMES):
        ss["_tk_sent"] = True
    picked, sub = getattr(res, "picked", None), getattr(res, "submitted", None)
    if picked:
        ss[state_key] = clean_ticker(picked)
        return True
    if sub and sub.strip():
        ss[state_key] = resolve_side(sub)
        return True
    return False


def pick_pair(key: str, a: str | None = None, b: str | None = None) -> None:
    """Two pick boxes and a Compare button. Once both boxes hold a company the comparison opens by itself, so
    picking the second one is enough; the button is there for people who look for one."""
    sa, sb, sync = f"{key}_a", f"{key}_b", f"{key}_sync"
    if ss.get(sync) != (a, b):  # the page's pair changed (or first draw): show it in the boxes
        ss[sa], ss[sb], ss[sync] = a, b, (a, b)
    with st.container(key=key):
        c1, cm, c2, c3 = st.columns([5, 0.6, 5, 2], vertical_alignment="center", gap="small")
        with c1:
            ch_a = side_picker(sa, "First company: name or ticker")
        with cm:
            show("<div class='vs-mid'>vs</div>")
        with c2:
            ch_b = side_picker(sb, "Second company: name or ticker")
        with c3:
            go = st.button("Compare", key=f"{key}_go", type="primary", icon=":material/compare_arrows:",
                           width="stretch")
    pa, pb = ss.get(sa), ss.get(sb)
    if (go or ch_a or ch_b) and pa and pb and pa != pb:
        set_vs(pa, pb)
        st.rerun()
    elif go:
        st.info("Pick two different companies: type a name or ticker in each box and choose from the list.",
                icon=":material/info:")


def search_hits(center: bool = False):
    q = ss.get("search_q")
    if not q:
        return
    hits = search_company(q)
    if hits:
        chip_row([(s, f"{s} · {n}") for s, n in hits], "chips_hits", label=f"Matches for “{q}”:", center=center)
    else:
        st.warning(f"No US-listed company found for “{q}”. Try the ticker symbol.")


# ---------------------------------------------------------------------------
# Landing page
# ---------------------------------------------------------------------------

VS_EXAMPLES = [("AAPL", "MSFT"), ("KO", "PEP"), ("NVDA", "AMD"), ("JPM", "BAC"), ("COST", "WMT")]
FIN_VS_SPEC = [  # label in the financial view, better (+1 higher, -1 lower, 0 neither)
    ("Return on equity", +1), ("Return on assets", +1), ("Equity / assets", +1),
    ("Net interest income / assets", +1), ("Efficiency ratio (costs / revenue)", -1), ("Provisions / loans", -1),
    ("Loans / deposits", 0), ("Loss ratio (claims / premiums)", -1), ("Dividends / FFO", -1),
    ("FFO growth a year", +1), ("Dividends / net income", 0)]


def vs_suggestions(t: str) -> list[str]:
    """Up to four rivals to suggest for `t`: leaderboard companies in its sector, closest in market cap."""
    rows = _lb_state().get("rows") or []
    grp = LB_GROUP.get(t)
    if not grp:
        return []
    me = next((r for r in rows if r.get("ticker") == t), None)
    peers = [r for r in rows if r.get("ticker") != t and LB_GROUP.get(r.get("ticker")) == grp and r.get("mcap")]
    if me and me.get("mcap"):
        peers.sort(key=lambda r: abs(np.log(r["mcap"] / me["mcap"])))
    else:
        peers.sort(key=lambda r: -r["mcap"])
    return [r["ticker"] for r in peers[:4]]


def side_problem(raw: str | None, t: str, err: str) -> tuple[str, list[tuple[str, str]]]:
    """Why one side of a head-to-head couldn't load, in plain words, with close matches to pick instead."""
    ua = secret("SEC_USER_AGENT")
    try:
        listed = t in fx.sec_ticker_map(ua)
    except Exception:
        listed = False
    shown = raw if raw and raw.upper() != t else t
    if listed and "isn't in the SEC's list" not in err:
        return (f"**{t} has nothing to compare yet.** It's listed, but its filings don't have a full year of results "
                "in the standard form (usual for new listings, SPACs and shells).", [])
    names = dict(ticker_universe(ua))
    close = difflib.get_close_matches(t, list(names), n=3, cutoff=0.6)
    if raw and not looks_like_ticker(raw):
        lw = raw.lower()
        close = [c for c, n in names.items() if lw[:4] in str(n).lower()][:3] or close
    sugg = [(c, f"{c} · {names[c]}") for c in close if c != t]
    if looks_like_ticker(t) and "no financial statements" in err and not listed:
        return (f"**Couldn't find {shown}.** It isn't in the SEC's list of companies that file now, so it was "
                "probably taken over or delisted, or the ticker is mistyped.", sugg)
    return f"**Couldn't find a company called “{html.escape(shown)}”.** Try its ticker or another spelling.", sugg


def battle_page(a: str | None, b: str | None):
    """Two companies side by side on every check, with a tally of who wins each. Uses the same summaries as the
    leaderboard (cached for the 200 there), so a pair of big names opens almost at once. Either side can be empty:
    the page then shows its two pick boxes and waits."""
    raw_of = dict(ss.get("vs_raw") or {})  # what was typed for each side, for the messages below
    a = resolve_side(a) if a else None  # already tickers when routed below; names when called directly
    b = resolve_side(b) if b else None
    same = bool(a and b and a == b)
    if not same and a and b:  # GOOGL and GOOG, BRK-A and BRK-B: two share classes, one set of accounts
        try:
            smap = fx.sec_ticker_map(secret("SEC_USER_AGENT"))
            same = smap.get(a) is not None and smap.get(a) == smap.get(b)
        except Exception:
            pass
    if same:
        twin = b if b != a else None
        b = None
    ss["vs"] = [a, b]
    if a and b:
        st.query_params["vs"] = f"{a},{b}"
    elif "vs" in st.query_params:
        del st.query_params["vs"]
    if "ticker" in st.query_params:
        del st.query_params["ticker"]
    with st.container(key="band"):
        show(ui.nav())
        search_bar(compact=True)
        search_hits()
        chip_row([], "chips_vs_nav", home=True, compare=False)
    show(ui.sec("01", f"Head to head: {a} vs {b}" if a and b else "Head to head: pick two companies"))
    pick_pair("cmp_page", a, b)
    if same:  # kept until the pair changes: the page reruns once right after loading, and the note must survive
        ss["vs_note"] = ((a, None), f"{a} and {twin} are two share classes of the same company, with one set of "
                         "accounts, so there's nothing to compare. Pick a different company for the second box."
                         if twin else "That's the same company twice. Pick a different one for the second box.")
    _note = ss.get("vs_note")
    if _note and _note[0] == (a, b):
        st.info(_note[1], icon=":material/info:")
    elif _note:
        ss.pop("vs_note", None)
    if not (a and b):
        show("<p class='muted'>Type a company name or ticker in each box and pick it from the list. The comparison "
             "opens as soon as both are chosen: scores, cash backing, red flags, valuation and how each stock moves, "
             "line by line, with a ✓ on the better number.</p>")
        vs_row(([(a, x) for x in vs_suggestions(a)] if a else []) or VS_EXAMPLES, "chips_vs_page",
               label="Or try:", light=True)
        show(ui.footer())
        send_search_list()
        return
    ua = secret("SEC_USER_AGENT")

    def args(t):
        return (t, "Auto", ua, 4, "total", DEFAULT_TH, fx.SCORE_VERSION)
    futs = {t: _bg(peer_summary, *args(t)) for t in (a, b)}  # both at once, with their prices and filings
    for t in (a, b):
        for fn, ar in ((load_closes, (t,)), (load_filing_events, (t, ua)), (logo_url, (t,)), (logo_light, (t,))):
            _bg(fn, *ar)
    _bg(load_bench)
    loading = st.empty()
    loading.markdown(ui.skeleton(f"{a} vs {b}"), unsafe_allow_html=True)
    R = {}
    for t, f in futs.items():
        try:
            R[t] = f.result(timeout=60)
        except Exception as e:
            R[t] = {"ticker": t, "error": str(e)[:160]}
    T = {}
    for t in (a, b):
        if R[t].get("error"):
            T[t] = {}
            continue
        cl = load_closes(t)
        T[t] = (fx.trading_context(cl, load_bench(), (load_filing_events(t, ua) or {}).get("earnings"))
                if cl is not None and len(cl) >= 30 else {})
    loading.empty()
    bad = [t for t in (a, b) if R[t].get("error")]
    if bad:
        for t in bad:
            msg, sugg = side_problem(raw_of.get(t), t, R[t]["error"])
            st.warning(msg, icon=":material/info:")
            if sugg:
                other = b if t == a else a
                with st.container(horizontal=True, key=f"vs_fix_{t}", gap="small", vertical_alignment="center"):
                    st.markdown("<span class='chip-label'>Did you mean:</span>", unsafe_allow_html=True,
                                width="content")
                    for c, lab in sugg:
                        st.button(lab, key=f"vs_fix_{t}_{c}", on_click=set_vs,
                                  args=((c, other) if t == a else (other, c)))
        show("<p class='muted'>Or pick another company in the boxes above.</p>")
        with st.expander("Technical details"):
            st.code("\n".join(f"{t}: {R[t]['error']}" for t in bad), language=None)
        show(ui.footer())
        send_search_list()
        return
    cols = st.columns(2)
    for col, t in zip(cols, (a, b)):
        r = R[t]
        with col:
            show(f"<div class='vs-head'>{ui.logo_tag(logo_url(t), r.get('name') or t, 'vs-logo', logo_light(t))}"
                 f"<div><b>{html.escape(r.get('name') or t)}</b> <span class='muted'>{t}</span></div></div>")
            sc, fsc = r.get("score"), r.get("fin_score")
            if sc is None and fsc is not None:  # a bank, REIT or insurer: its own score, on the same 0-10 scale
                chk = r.get("fin_checks") or []
                fp = sum(lv == "green" for lv, _ in chk)
                lvl = "green" if fsc >= 6.5 else "amber" if fsc >= 4 else "red"
                kw = {"Bank": "bank", "REIT": "REIT", "Insurer": "insurer"}.get(r.get("fin_kind"), "financial-company")
                show(ui.verdict_card(lvl, f"{r.get('fin_band')} {kw} numbers", r.get("years") or "", fp,
                                     max(len(chk), 1), {"score": fsc, "band": r.get("fin_band"),
                                                        "note": f"{r.get('fin_band')} · {r.get('fin_kind')} score · "
                                                                f"{fp} of {len(chk)} checks pass"}))
                continue
            band = (None if sc is None else "Strong" if sc >= 8 else "Solid" if sc >= 6 else "Mixed" if sc >= 4
                    else "Weak")
            show(ui.verdict_card(r.get("level") or "gray", r.get("head") or "", r.get("years") or "",
                                 max(0, (r.get("checks") or 0) - (r.get("red") or 0) - (r.get("amber") or 0)),
                                 r.get("checks") or 0, {"score": sc, "band": band} if sc is not None else None))

    fin_a, fin_b = bool(R[a].get("financial")), bool(R[b].get("financial"))
    both_fin = fin_a and fin_b

    def g(t, key):
        r, tc = R[t], T[t]
        if key in ("hv30", "beta", "typical_move", "ret_1y", "off_high"):
            return tc.get(key)
        if key in ("m", "z", "f"):
            return (r.get(key) or {}).get("score")
        if key == "score":
            return r.get("score") if r.get("score") is not None else r.get("fin_score")
        if key.startswith("fin:"):
            return (r.get("fin_vals") or {}).get(key[4:])
        return r.get(key)
    spec = [("Score out of 10", "score", "num", +1)]
    if both_fin:
        spec += [(lbl, "fin:" + lbl, "pct", better) for lbl, better in FIN_VS_SPEC]
    else:
        spec += [("Profit backed by owner cash", "oe_ni", "pct", +1),
                 ("Accruals ratio, latest year", "accruals", "pct", -1),
                 ("CapEx / operating cash flow", "capex_ocf", "pct", -1), ("Red flags", "red", "int", -1),
                 ("Owner-earnings yield", "oe_yield", "pct", +1), ("Growth the price needs", "implied", "pct", -1),
                 ("Beneish M-Score (lower is safer)", "m", "num2", -1), ("Altman Z-Score", "z", "num", +1),
                 ("Piotroski F-Score", "f", "int", +1)]
    spec += [("Revenue growth a year", "rev_growth", "pct", +1), ("Price change, past year", "ret_1y", "pct", 0),
             ("Below its 52-week high", "off_high", "pct", 0), ("Volatility, last 30 days", "hv30", "pct", -1),
             ("Beta vs S&P 500", "beta", "num2", 0), ("Typical earnings move", "typical_move", "pct", -1),
             ("Market cap", "mcap", "money", 0)]

    def fmt(v, kind, t):
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return "<span class='muted'>n/a</span>"
        return (f"{v:.1f}" if kind == "num" else f"{v:.2f}" if kind == "num2" else f"{v:.1%}" if kind == "pct"
                else fx.fmt_money(v, fx.currency_prefix(R[t].get("cur"))) if kind == "money" else f"{int(v)}")
    wins, body = {a: 0, b: 0}, ""
    for label, key, kind, better in spec:
        va, vb = g(a, key), g(b, key)
        if va is None and vb is None:
            continue  # neither company has this line (a bank's line for two industrials): leave it out
        win = None
        # A bank's score and an industrial's (or a REIT's) come from different tests, and a REIT's equity / assets
        # means something else than a bank's: only lines that mean the same for both get a ✓
        same_kind = fin_a == fin_b and R[a].get("fin_kind") == R[b].get("fin_kind")
        fair = same_kind or (key not in ("score",) and not key.startswith("fin:")) or key in (
            "fin:Return on equity", "fin:Return on assets")
        if (better and fair and va is not None and vb is not None and pd.notna(va) and pd.notna(vb)
                and abs(va - vb) > 1e-9):
            win = a if (va > vb) == (better > 0) else b
            wins[win] += 1
        cell = (lambda t, v: f"<td class='num'>{'<b>✓ ' if win == t else ''}{fmt(v, kind, t)}{'</b>' if win == t else ''}"
                             f"</td>")
        lab = label + (" <span class='muted'>(bank/REIT score for financials)</span>"
                       if key == "score" and fin_a != fin_b else "")
        body += f"<tr><td>{lab}</td>{cell(a, va)}{cell(b, vb)}</tr>"
    total = wins[a] + wins[b]
    lead = (f"<b>{a} wins {wins[a]} of {total}</b> head-to-head checks" if wins[a] > wins[b] else
            f"<b>{b} wins {wins[b]} of {total}</b> head-to-head checks" if wins[b] > wins[a] else
            f"<b>Even</b> on the head-to-head checks ({wins[a]} each)")
    show(f"<p>{lead}. A ✓ marks the better number on each line (where higher or lower is clearly better).</p>"
         f"<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Check</th><th>{a}</th><th>{b}</th></tr></thead>"
         f"<tbody>{body}</tbody></table></div>")
    if fin_a != fin_b:
        fin_t = a if fin_a else b
        _fk = {"Bank": "a bank", "REIT": "a REIT", "Insurer": "an insurer",
               "Life insurer": "a life insurer"}.get(R[fin_t].get("fin_kind"),
                                                                              "a financial company")
        show(f"<div class='note'>⚠ {fin_t} is {_fk}: it earns "
             "money on its balance sheet, so owner earnings and the M, Z and F scores don't describe it, and its "
             "score comes from bank-style tests instead. For a fair fight, compare it with another financial "
             "company.</div>")
    show("<div class='note'>Default settings for both (last four annual reports, total CapEx), so the numbers line up "
         "with the leaderboard. Research, not investment advice.</div>")
    chip_row([(a, f"Full audit of {a}"), (b, f"Full audit of {b}")], "chips_vs_open")
    with st.container(horizontal=True, gap="small", key="vs_tools"):
        st.button("Swap sides", key="vs_swap", icon=":material/swap_horiz:", on_click=set_vs, args=(b, a))
    st.caption("Share this comparison:")
    st.code(f"{APP_URL}/?vs={a},{b}", language=None)
    show(ui.footer())
    send_search_list()


PF_EXAMPLE = "AAPL, MSFT, NVDA, AMZN, KO, COST"


@st.cache_resource
def _register_pfmem(version: str):
    return st.components.v2.component("pf_memory", html=ui.PFMEM_HTML, css=ui.PFMEM_CSS, js=ui.PFMEM_JS)


def pf_memory(mode: str, key: str, **data) -> None:
    """The visitor's saved portfolio, kept in their own browser: 'save' on the portfolio page, 'offer' on the home
    page, 'add' on a report. Opening it from the home page or a report goes straight to the portfolio check."""
    try:
        comp = _register_pfmem(hashlib.sha1((ui.PFMEM_JS + ui.PFMEM_CSS).encode()).hexdigest()[:12])
        res = comp(key=key, data={"mode": mode, **data}, on_open_change=_noop)
    except Exception:
        return
    v = str(getattr(res, "open", None) or "")
    if v and ss.get("_pfm_last") != v:
        ss["_pfm_last"] = v
        entries = parse_portfolio(v.rsplit("|", 1)[0])
        if entries:
            open_portfolio(entries)
            st.rerun()


def _pf_mix_list(rows: list[dict], wts: dict | None) -> list[tuple[str, float]]:
    """[(sector, share of the portfolio)], largest first, by weight when given, else by count."""
    mix: dict[str, float] = {}
    for r in rows:
        if r.get("error"):
            continue
        k = r.get("sector") or LB_SECTOR.get(r["ticker"]) or "Other"
        mix[k] = mix.get(k, 0.0) + ((wts or {}).get(r["ticker"], 0.0) if wts else 1.0)
    tot = sum(mix.values())
    return sorted(((k, v / tot) for k, v in mix.items()), key=lambda kv: -kv[1]) if tot else []


def _pf_alternatives(rows: list[dict], held: set) -> list[tuple[dict, list[dict]]]:
    """For each holding with a red flag or a score under 5 (weakest first, up to five): the leaderboard's
    highest-scoring companies in the same sector and of similar size, with no red flags and at least 1.5 points
    better. Companies scored on the cash-flow checks only; banks, REITs and insurers are judged on other lines."""
    s_ = _lb_state()
    lbr = s_.get("rows") if s_.get("version") == fx.SCORE_VERSION else None
    if not lbr:
        return []
    pool = [c for c in lbr if not c.get("error") and c.get("score") is not None and not c.get("red")
            and c["ticker"] not in held]
    out = []
    for r in rows:
        if r.get("error") or r.get("_kind") != "main" or r.get("_score") is None:
            continue
        if r["_score"] >= 5 and not r.get("red"):
            continue
        sec_ = LB_SECTOR.get(r["ticker"]) or r.get("sector")
        if not sec_:
            continue
        hm = r.get("mcap") if r.get("cur") in (None, "USD") else None  # sizes compared in dollars only

        def rank(c, hm=hm):  # best score first, but a company nearer in size beats a slightly higher score
            cm = c.get("mcap") if c.get("cur") in (None, "USD") else None
            gap = abs(np.log10(cm / hm)) if hm and cm and hm > 0 and cm > 0 else 1.0
            return -(c["score"] - 0.8 * gap)
        cands = sorted((c for c in pool if LB_SECTOR.get(c["ticker"]) == sec_
                        and c["score"] >= max(7.0, r["_score"] + 1.5)), key=rank)[:3]
        if cands:
            out.append((r, cands))
        if len(out) == 5:
            break
    return out


def _pf_csv(rows: list[dict], wts: dict | None = None) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Ticker", "Company", *(["Weight %"] if wts else []), "Sector", "Score /10", "Verdict",
                "Biggest issue", "Red flags", "Amber flags",
                "Cash backing (owner earnings / net income)", "Owner-earnings yield", "Revenue growth a year"])
    for r in rows:
        w.writerow([r["ticker"], r.get("name") or "", *([f"{wts.get(r['ticker'], 0):.1f}"] if wts else []),
                    r.get("sector") or LB_SECTOR.get(r["ticker"]) or "",
                    r.get("_score") if r.get("_score") is not None else "",
                    r.get("head") or r.get("error") or "", r.get("top_flag") or "", r.get("red", ""),
                    r.get("amber", ""), *(f"{r[k]:.4f}" if isinstance(r.get(k), (int, float)) and pd.notna(r.get(k))
                                          else "" for k in ("oe_ni", "oe_yield", "rev_growth"))])
    return out.getvalue()


def portfolio_page(entries: list[str]) -> None:
    """Check a whole portfolio at once: up to 15 companies in one table, weakest first, with each one's biggest
    issue, so someone holding a handful of stocks sees in seconds which ones need a closer look. Uses the same
    cached summaries as the leaderboard (the 200 there come back at once), on a 5-worker pool."""
    ua = secret("SEC_USER_AGENT")
    with st.container(key="band"):
        show(ui.nav())
        search_bar(compact=True)
        search_hits()
        chip_row([], "chips_pf_nav", home=True, portfolio=False)
    raw = list(entries)
    resolved: list[tuple[str, str]] = []  # (ticker, as typed)
    wts: dict[str, float | None] = {}
    for x in raw:
        name, w = split_weight(x)
        t = resolve_side(name)
        if t and t not in wts:
            resolved.append((t, name))
            wts[t] = w
    extra = max(0, len(resolved) - PORTFOLIO_MAX)
    resolved = resolved[:PORTFOLIO_MAX]
    tickers = [t for t, _ in resolved]
    given = [t for t in tickers if wts.get(t)]
    weighted = bool(tickers) and len(given) == len(tickers) and len(tickers) > 1
    partial = bool(given) and not weighted and len(tickers) > 1
    if weighted:  # amounts become shares of the whole, so the link and the saved copy never carry money figures
        tot = sum(wts[t] for t in tickers)
        wts = {t: wts[t] / tot * 100 for t in tickers}
    keep = [f"{t}:{_wfmt(round(wts[t], 1))}" if weighted else t for t in tickers]
    ss["portfolio"] = keep
    if tickers:
        st.query_params["portfolio"] = ",".join(keep)
    elif "portfolio" in st.query_params:
        del st.query_params["portfolio"]
    show(ui.sec("01", f"Your portfolio: {len(tickers)} {'company' if len(tickers) == 1 else 'companies'}"
                if tickers else "Check your portfolio"))
    with st.form("pf_form", border=False):
        c1, c2 = st.columns([5, 1.3], vertical_alignment="bottom")
        with c1:
            text = st.text_input("Your holdings: tickers or names, separated by commas",
                                 value=", ".join(f"{t} {_wfmt(round(wts[t], 1))}%" if weighted else t
                                                 for t in tickers), placeholder=f"e.g. {PF_EXAMPLE}",
                                 help=f"Up to {PORTFOLIO_MAX} companies. Names work too: apple, coca cola, costco. "
                                      "Add an amount after each one (AAPL 30, MSFT 20, or dollar values) to weight "
                                      "the averages by how much you hold.")
        with c2:
            go = st.form_submit_button("Check portfolio", type="primary", icon=":material/fact_check:",
                                       width="stretch")
    if go:
        new = parse_portfolio(text)
        if new != raw:
            open_portfolio(new)
            st.rerun()
    if not tickers:
        show("<p class='muted'>Paste the stocks you own (or are thinking of buying) and get one table back: each "
             "company's score out of 10, its biggest accounting issue and how much of its profit is backed by cash, "
             "weakest first. Add an amount after each (AAPL 30, MSFT 20) to weight the averages. Nothing is stored on "
             "our side: the list lives in this page's address and in your own browser, so it's there next time.</p>")
        pf_memory("offer", "pfm_offer_pf")
        with st.container(horizontal=True, key="pf_try", gap="small", vertical_alignment="center"):
            st.markdown("<span class='chip-label light'>Try:</span>", unsafe_allow_html=True, width="content")
            st.button(PF_EXAMPLE, key="pf_try_btn", on_click=open_portfolio, args=(parse_portfolio(PF_EXAMPLE),))
        show(ui.footer())
        send_search_list()
        return
    if extra:
        st.info(f"Checked the first {PORTFOLIO_MAX}; {extra} more left off. Split a bigger portfolio into two links.",
                icon=":material/info:")
    if partial:
        st.info(f"Amounts given for {len(given)} of {len(tickers)} holdings, so the averages count every company "
                "equally. Add an amount to each one to weight them.", icon=":material/info:")
    pf_memory("save", "pfm_save", v=",".join(keep))

    def args(t):
        return (t, "Auto", ua, 4, "total", DEFAULT_TH, fx.SCORE_VERSION)
    futs = {_bg5(peer_summary, *args(t)): t for t in tickers}
    R: dict[str, dict] = {}
    bar = st.progress(0.0, text=f"Auditing {len(tickers)} companies…") if len(tickers) > 1 else None
    try:
        for i, f in enumerate(as_completed(futs, timeout=90), 1):
            t = futs[f]
            r = f.result()
            R[t] = r if isinstance(r, dict) else {"ticker": t, "error": str(r)[:160]}
            if bar:
                bar.progress(i / len(tickers), text=f"Audited {i} of {len(tickers)}…")
    except FutureTimeout:
        pass
    if bar:
        bar.empty()
    for t in tickers:
        R.setdefault(t, {"ticker": t, "error": "took too long to load; try again in a minute"})
    rows = []
    for t, typed in resolved:
        r = dict(R[t])
        r["ticker"] = t
        sc = r.get("score") if r.get("score") is not None else r.get("fin_score")
        r["_score"] = sc
        r["_kind"] = ("main" if r.get("score") is not None else
                      (lambda k: k if k == "REIT" else k.lower())(r.get("fin_kind") or "financial")
                      if sc is not None else None)
        if r["_kind"] not in (None, "main"):  # a bank, REIT or insurer: its own checks, not the cash-flow ones
            chk = r.get("fin_checks") or []
            kw = {"Bank": "bank", "REIT": "REIT", "Insurer": "insurer"}.get(r.get("fin_kind"), "financial")
            r["head"] = f"{r.get('fin_band')} {kw} numbers"
            r["level"] = "green" if sc >= 6.5 else "amber" if sc >= 4 else "red"
            r["top_flag"] = next((ti for lv in ("red", "amber") for lv2, ti in chk if lv2 == lv), None)
            r["red"] = sum(lv == "red" for lv, _ in chk)
            r["amber"] = sum(lv == "amber" for lv, _ in chk)
        if r.get("error"):
            r["_why"] = side_problem(typed, t, r["error"])[0].replace("**", "")
        rows.append(r)
    scored = sorted((r for r in rows if r["_score"] is not None and not r.get("error")), key=lambda r: r["_score"])
    rest = [r for r in rows if r not in scored]
    rows = scored + rest
    reds = [r["ticker"] for r in scored if (r.get("red") or 0) > 0]
    if scored:
        lo, hi = scored[0], scored[-1]
        if weighted:
            wsum = sum(wts[r["ticker"]] for r in scored)
            avg = sum(r["_score"] * wts[r["ticker"]] for r in scored) / wsum if wsum else 0.0
            red_w = sum(wts[r["ticker"]] for r in scored if (r.get("red") or 0) > 0) / wsum if wsum else 0.0
            big = max(tickers, key=lambda t: wts[t])
            lead = (f"Weighted by what you hold: average score <b>{avg:.1f}</b> out of 10, and <b>{red_w:.0%}</b> of "
                    f"the portfolio is in companies with a red flag" + (f" ({', '.join(reds)})" if reds else "")
                    + f". Weakest {lo['ticker']} ({lo['_score']:.1f}), strongest {hi['ticker']} "
                    f"({hi['_score']:.1f}). Biggest holding: {big}, {wts[big]:.0f}% of the portfolio.")
        else:
            avg = sum(r["_score"] for r in scored) / len(scored)
            lead = (f"<b>{len(reds)} of {len(scored)}</b> {'has' if len(reds) == 1 else 'have'} a red flag"
                    + (f": {', '.join(reds)}" if reds else "") + f". Average score <b>{avg:.1f}</b> out of 10; "
                    f"weakest {lo['ticker']} ({lo['_score']:.1f}), strongest {hi['ticker']} ({hi['_score']:.1f}).")
        show(f"<p>{lead}</p>")
    ok_rows = [r for r in rows if not r.get("error")]
    if len(ok_rows) >= 2:
        mix: dict[str, float] = {}
        for r in ok_rows:
            sec_ = r.get("sector") or LB_SECTOR.get(r["ticker"]) or "Other"
            mix[sec_] = mix.get(sec_, 0.0) + (wts[r["ticker"]] if weighted else 1.0)
        show(ui.sector_mix(mix, weighted))
    show(ui.portfolio_table([{
        "ticker": r["ticker"], "name": r.get("name") or r["ticker"],
        "logo": f"https://financialmodelingprep.com/image-stock/{r['ticker']}.png", "light": bool(r.get("light")),
        "link": f"{APP_URL}/?ticker={r['ticker']}", "score": r["_score"], "kind": r["_kind"],
        "level": r.get("level") or "gray", "head": r.get("head") or "",
        "issue": r.get("top_flag") or ("" if r.get("error") else "None found"), "error": r.get("_why"),
        "cash": r.get("oe_ni"), "flags": None if r.get("error") else f"{r.get('red', 0)} / {r.get('amber', 0)}",
        "yield": r.get("oe_yield"), "weight": wts.get(r["ticker"]) if weighted else None} for r in rows],
        weighted=weighted))
    if any(r["_kind"] not in (None, "main") for r in rows):
        show("<div class='note'>Banks, REITs and insurers are scored on their own numbers (returns, capital, costs, "
             "credit losses or dividend cover), out of 10 like everyone else, so their score sits in the same "
             "column; their owner-earnings figures don't describe them and are left blank.</div>")
    show("<div class='note'>Default settings for every company (last four annual reports, total CapEx), the same as "
         "the leaderboard. A high score means reported profit is backed by cash, not that the stock is cheap: "
         "research, not investment advice.</div>")
    alts = _pf_alternatives(rows, set(tickers))
    if alts:
        show("<div class='pf-h'>Cleaner accounting in the same sector</div><p class='muted'>For each holding with a red "
             "flag or a score under 5: the highest-scoring companies in its sector on the leaderboard, with no red "
             "flags. A side-by-side comparison shows where the difference comes from. Cleaner accounting isn't the "
             "same as a better or cheaper stock.</p>")
        for r, cands in alts:
            with st.container(horizontal=True, gap="small", vertical_alignment="center",
                              key=f"pf_alt_{r['ticker']}"):
                show(f"<span class='pf-alt'><b>{html.escape(r['ticker'])}</b> {r['_score']:.1f} · "
                     f"{html.escape(r.get('sector') or LB_SECTOR.get(r['ticker']) or '')}</span>")
                for c in cands:
                    st.button(f"{r['ticker']} vs {c['ticker']} ({c['score']:.1f})", key=f"pf_vs_{r['ticker']}_{c['ticker']}",
                              icon=":material/compare_arrows:", on_click=set_vs, args=(r["ticker"], c["ticker"]))
    chip_row([(r["ticker"], f"Audit {r['ticker']}") for r in rows if not r.get("error")][:PORTFOLIO_MAX],
             "chips_pf_open", label="Open a full audit:", light=True)
    _pf_pdf_data = {
        "n": len(rows), "lead": re.sub(r"<[^>]+>", "", html.unescape(lead)) if scored else "", "weighted": weighted,
        "url": f"{APP_URL}/?portfolio={','.join(keep)}",
        "rows": [{"ticker": r["ticker"], "name": r.get("name") or "", "weight": wts.get(r["ticker"]) if weighted
                  else None, "score": r["_score"], "level": r.get("level") or "gray", "head": r.get("head") or "",
                  "issue": r.get("top_flag"), "cash": r.get("oe_ni"),
                  "flags": None if r.get("error") else f"{r.get('red', 0)} / {r.get('amber', 0)}",
                  "error": r.get("_why") if r.get("error") else None} for r in rows],
        "mix": _pf_mix_list(rows, wts if weighted else None),
        "alts": [(r["ticker"], r["_score"], [(c["ticker"], c["score"]) for c in cands]) for r, cands in alts]}
    c1, c2 = st.columns([1, 2], vertical_alignment="center")
    with c1:
        st.download_button("Save as a one-page PDF", lambda: pdfsummary.portfolio_pager(_pf_pdf_data),
                           file_name="portfolio-check.pdf", mime="application/pdf", icon=":material/picture_as_pdf:",
                           key="pf_pdf", on_click="ignore", type="primary")
        st.download_button("Download as a spreadsheet (CSV)", lambda r_=rows, w_=(wts if weighted else None): _pf_csv(r_, w_),
                           file_name="portfolio-check.csv",
                           mime="text/csv", icon=":material/download:", key="pf_csv", on_click="ignore")
    with c2:
        st.caption("Bookmark or share this check:")
        st.code(f"{APP_URL}/?portfolio={','.join(keep)}", language=None)
    show(ui.footer())
    send_search_list()


# Browser history: Streamlit rewrites the address in place, so Back used to leave the app instead of returning to
# the previous company. This invisible helper adds a history step for each company or comparison and, on Back or
# Forward, tells the app which one to show.
HISTORY_JS = """
export default function (component) {
  const { data, setTriggerValue } = component;
  const w = window, q = String((data && data.q) || '');
  const urlFor = (s) => {
    const u = new URL(w.location.href), p = new URLSearchParams(u.search);
    p.delete('ticker'); p.delete('vs'); p.delete('portfolio');
    if (s) { const i = s.indexOf('='); p.set(s.slice(0, i), s.slice(i + 1)); }
    const qs = p.toString(); u.search = qs ? '?' + qs : ''; return u.toString();
  };
  w.__hsNav = (s) => setTriggerValue('nav', s + '|' + Date.now());
  if (!w.__hsInit) {
    w.__hsInit = true; w.__hsLast = q;
    w.addEventListener('popstate', () => {
      const p = new URLSearchParams(w.location.search);
      const s = p.get('ticker') ? 'ticker=' + p.get('ticker') : p.get('vs') ? 'vs=' + p.get('vs')
        : p.get('portfolio') !== null ? 'portfolio=' + p.get('portfolio') : '';
      if (s === w.__hsLast) return;
      w.__hsLast = s; w.__hsNav(s);
    });
    return;
  }
  if (q !== w.__hsLast) {  // a new company or comparison: keep the last one as its own step, then add this one
    const prev = w.__hsLast; w.__hsLast = q;
    try { w.history.replaceState(w.history.state, '', urlFor(prev)); w.history.pushState(w.history.state, '', urlFor(q)); }
    catch (e) { /* history API unavailable: Back just behaves as before */ }
  }
}
"""


@st.cache_resource
def _register_history(version: str):
    return st.components.v2.component("history_sync", html="<div></div>", js=HISTORY_JS)


def history_sync() -> None:
    """One history step per company (?ticker=) or comparison (?vs=); Back and Forward reopen them."""
    if ss.get("vs") and not ss["ticker"] and any(ss["vs"]):
        raw = list(ss["vs"])  # names typed in ('coca cola'): resolve once here, so the step records the tickers
        ss["vs"] = [resolve_side(x) if x else None for x in raw]
        ss["vs_raw"] = {t: r for t, r in zip(ss["vs"], raw) if t}
    q = (f"ticker={ss['ticker']}" if ss.get("ticker") else
         f"vs={ss['vs'][0]},{ss['vs'][1]}" if ss.get("vs") and all(ss["vs"]) else
         "portfolio=" + ",".join(ss["portfolio"]) if ss.get("portfolio") is not None and not ss.get("vs") else "")
    with st.container(key="hist_sync"):
        res = _register_history(hashlib.sha1(HISTORY_JS.encode()).hexdigest()[:12])(
            key="hist", data={"q": q}, on_nav_change=_noop)
    nav = str(getattr(res, "nav", None) or "")
    if nav:
        target = nav.rsplit("|", 1)[0]
        k, _, v = target.partition("=")
        pair = parse_vs(v.replace(",", " vs ")) if k == "vs" else None
        if k == "ticker" and clean_ticker(v):
            set_ticker(v)
        elif pair:
            set_vs(*pair)
        elif k == "portfolio":
            open_portfolio(parse_portfolio(v))
        else:
            go_home()
        st.rerun()


_mark("setup")
history_sync()
_mark("history")
if ss.get("vs") and not ss["ticker"]:
    battle_page(*ss["vs"])
    st.stop()
if ss.get("portfolio") is not None and not ss["ticker"]:
    portfolio_page(ss["portfolio"])
    st.stop()

if not ss["ticker"]:
    for _k in ("ticker", "vs", "portfolio"):  # a link with no usable ticker (?ticker=1234) lands here: tidy it
        if _k in st.query_params:
            del st.query_params[_k]
    with st.container(key="hero"):
        show(ui.nav() + ui.hero_copy())
        cfg = search_bar(compact=False)
        search_hits()
        for _s in dict.fromkeys(HERO_PICKS + [c for c, _ in MARKET_CARDS]):
            _bg(logo_light, _s)  # fetched side by side; the calls below pick them up from the cache
        show(ui.chip_logo_css({s: logo_url(s) for s in HERO_PICKS}, "chips_quick",
                              {s for s in HERO_PICKS if logo_light(s)}))
        chip_row([(s, s) for s in HERO_PICKS], "chips_quick", label="Popular:")
    _mark("home: hero")

    with st.container(key="cmp_home_wrap"):
        show(ui.section_head("Head to head", "Compare any two companies",
                             "Type a name or ticker in each box and pick it from the list. The comparison opens as "
                             "soon as both are chosen."))
        pick_pair("cmp_home")
        vs_row(VS_EXAMPLES, "chips_vs_try", label="Or try:", light=True)
    _mark("home: compare")

    with st.container(key="pf_home_wrap"):
        show(ui.section_head("Portfolio check", "Check all your holdings at once",
                             "Paste the stocks you own, tickers or names, and get one table back: each company's "
                             "score, its biggest accounting issue and how much of its profit is backed by cash, "
                             "weakest first. Add an amount after each (AAPL 30, MSFT 20) to weight the averages."))
        pf_memory("offer", "pfm_offer")
        with st.form("pf_home", border=False):
            c1, c2 = st.columns([5, 1.3], vertical_alignment="bottom")
            with c1:
                _pf_text = st.text_input("Your holdings", placeholder=f"e.g. {PF_EXAMPLE}",
                                         label_visibility="collapsed")
            with c2:
                _pf_go = st.form_submit_button("Check portfolio", type="primary", icon=":material/fact_check:",
                                               width="stretch")
        if _pf_go:
            if parse_portfolio(_pf_text):
                open_portfolio(parse_portfolio(_pf_text))
                st.rerun()
            st.info("Type at least one ticker or company name, separated by commas.", icon=":material/info:")

    show(ui.section_head("Market snapshot", "Start with a company you know",
                         "Prices from Yahoo Finance. Pick any card to run the full audit."))

    @st.fragment(run_every=60 if us_market_open() else None)
    def market_cards():
        quotes = market_snapshot(tuple(s for s, _ in MARKET_CARDS), refresh_key())
        last, now_et = quotes.get("_last"), datetime.now(ET)
        if us_market_open() and last == now_et.date():
            show(ui.live_badge(True, f"Live · updated {now_et:%-I:%M %p} ET · refreshes every minute"))
        elif last:
            show(ui.live_badge(False, f"Market closed · prices from the {last:%b %-d} close"))
        for row in (MARKET_CARDS[:4], MARKET_CARDS[4:]):
            for col, (sym, name) in zip(st.columns(4, gap="medium"), row):
                with col, st.container(key=f"stock_{sym}"):
                    show(ui.stock_card(sym, name, logo_url(sym), quotes.get(sym), logo_light(sym)))
                    # a click inside a fragment only reruns the fragment, so rerun the whole app to open the report
                    if st.button(f"Audit {sym}", key=f"cardbtn_{sym}", icon=":material/arrow_forward:",
                                 icon_position="right", width="stretch"):
                        set_ticker(sym)
                        st.rerun(scope="app")

    market_cards()
    _mark("home: market cards")

    show(ui.section_head("Leaderboard", "Whose profit is most backed by cash?",
                         f"{len(LEADERBOARD)} of the biggest S&P 500 companies, across all 11 sectors, each scored out "
                         "of 10 by exactly the same tests as a full audit. Pick a company to see why it scored what "
                         "it did.", anchor="leaderboard"))
    _lb_ua = secret("SEC_USER_AGENT")
    _lb_complete = leaderboard(_lb_ua)[4]

    # Polls every few seconds only while the very first scoring run is under way (after a restart with no saved
    # copy, or after a change to the score model): the table fills in as companies are scored.
    @st.fragment(run_every=3 if not _lb_complete else None)
    def leaderboard_section():
        rows, scored, running, done, complete = leaderboard(_lb_ua)
        if rows is None:
            show(ui.lb_loading(done, len(LEADERBOARD)))
            return
        if complete and not _lb_complete:  # the first run just finished: redraw once so this section stops polling
            st.rerun(scope="app")
        group_of = {t: g for t, _, g in LEADERBOARD}
        short = {t: n for t, n, _ in LEADERBOARD}
        ok_rows = sorted((r for r in rows if not r.get("error") and r.get("score") is not None
                          and r["ticker"] in group_of),
                         key=lambda r: (-r["score"], -(r["oe_ni"] if pd.notna(r.get("oe_ni")) else -9)))
        not_fit = [r["ticker"] for r in rows if not r.get("error") and r.get("financial")]
        unscored = [r["ticker"] for r in rows
                    if (r.get("error") or r.get("score") is None) and r["ticker"] not in not_fit]
        if not complete:
            show(ui.lb_loading(done, len(LEADERBOARD), partial=True))
        present = {group_of.get(r["ticker"]) for r in ok_rows}
        groups = ["All"] + [g for g in LB_SECTORS if g in present]
        grp = st.pills("Sector", groups, default="All", key="lb_group", label_visibility="collapsed") or "All"
        # Screener filters (Finviz-style), on numbers the leaderboard already has
        picks = st.pills("Filters", list(LB_FILTERS), selection_mode="multi", key="lb_filters",
                         label_visibility="collapsed",
                         help="Narrow the list: each filter you pick must hold. " + " ".join(
                             f"{k}: {d}." for k, (d, _) in LB_FILTERS.items())) or []
        c2, c_sort, c3 = st.columns([1.1, 1.9, 1.3], vertical_alignment="center")
        with c2:
            view = st.segmented_control("View", ["Table", "Map"], default="Table", key="lb_view",
                                        label_visibility="collapsed") or "Table"
        with c_sort:
            # Screener-style sorting (Finviz, Stockopedia): the rank column stays the score rank
            sort_by = st.selectbox("Sort by", list(LB_SORTS), key="lb_sort", label_visibility="collapsed",
                                   format_func=lambda k: f"Sort by: {k}", disabled=view != "Table")
        with c3:
            # always drawn (greyed out on the map, which shows everything), so the switch keeps its position when
            # you change view or sector and come back
            in_grp = [r for r in ok_rows if grp == "All" or group_of.get(r["ticker"]) == grp]
            shown = [r for r in in_grp if all(LB_FILTERS[k][1](r) for k in picks)]
            n_pass = len(shown)
            _all_na = view != "Table" or len(shown) <= 10
            show_all = st.toggle("Show all", key="lb_all", disabled=_all_na) or _all_na
        if view == "Table" and sort_by != "Score":
            shown = sorted(shown, key=LB_SORTS[sort_by])
        if view == "Map":
            # Finviz-style map: a tile per company, sized by market value and coloured by score, grouped by sector
            chart(leaderboard_map(shown, group_of, short))
            show("<div class='note'>Each tile is a company: the bigger the tile, the bigger its market value; the "
                 "colour is its score (green strong, blue solid, amber mixed, red weak). Hover for the details, "
                 "click a sector to zoom in, and switch to Table to open a company's audit.</div>")
        if not show_all:
            shown = shown[:10]

        def pct(v):
            return "n/a" if v is None or pd.isna(v) else f"{v:.1%}" if abs(v) < 0.1 else f"{v:.0%}"
        items = [{
            "rank": 1 + sum(o["score"] > r["score"] for o in ok_rows), "ticker": r["ticker"],
            "name": short.get(r["ticker"], r["name"]), "group": group_of.get(r["ticker"], ""),
            "logo": f"https://financialmodelingprep.com/image-stock/{r['ticker']}.png",
            "light": bool(r.get("light")),  # worked out while scoring, so the table never waits on a logo
            "link": f"{APP_URL}/?ticker={r['ticker']}", "score": r["score"], "level": r["level"], "head": r["head"],
            "cash": pct(r.get("oe_ni")),
            "flags": f"{r['red']} / {r['amber']}", "years": r["years"], "yield": pct(r.get("oe_yield")),
        } for r in shown]
        if picks:
            show(f"<div class='note'><b>{n_pass}</b> of {len(in_grp)} "
                 f"{'companies' if grp == 'All' else html.escape(grp.lower()) + ' companies'} pass "
                 f"{'the filter' if len(picks) == 1 else 'all ' + str(len(picks)) + ' filters'}"
                 f"{'' if show_all or n_pass <= 10 else '; switch on Show all to see every one'}.</div>"
                 if n_pass else "<div class='note'>No company here passes all of those filters. Try removing "
                 "one, or pick another sector.</div>")
        if view == "Table" and (items or not picks):
            show(ui.leaderboard_table(items))
        mins = max(0, int((time.time() - scored) / 60))
        ago = "just now" if mins < 2 else f"{mins} minutes ago" if mins < 90 else f"{round(mins / 60)} hours ago"
        note = ((f"Scored {ago}" if complete else "Being scored now")
                + " with the default settings, from each company's last four annual reports (checked against its "
                "SEC filings). The rank is always the score rank, whatever the sort; ties share a rank. Cash backing "
                "is owner earnings ÷ net income over those years; owner-earnings yield is owner earnings ÷ market "
                "cap. A high score means reported profit is backed by cash, not that the stock is cheap: this is "
                "research, not investment advice. Banks, insurers, exchanges and REITs aren't on the list: they earn "
                "money on their balance sheets, so owner earnings doesn't describe them. Nor are Ford and GM, whose "
                "accounts fold in their car-loan businesses.")
        if unscored and complete:
            note += (f" Couldn't score {', '.join(unscored)} this time (their data didn't load); they're retried on "
                     "the next refresh.")
        if not_fit:
            note += f" Left out as not a fit for these tests: {', '.join(not_fit)}."
        show(f"<div class='note'>{html.escape(note)}</div>")
        if complete:  # the whole table as a spreadsheet, built once per scoring run
            st.download_button(f"Download all {len(ok_rows)} as a spreadsheet (CSV)",
                               lambda r_=ok_rows, s_=scored: _lb_csv(r_, s_),
                               file_name=f"cash-backed-leaderboard-{pd.Timestamp(scored, unit='s'):%Y-%m-%d}.csv",
                               mime="text/csv", icon=":material/download:", key="lb_csv", on_click="ignore")

    leaderboard_section()
    _mark("home: leaderboard")
    show(ui.product_cards() + ui.research_band() + ui.how_it_works() + ui.methodology() + ui.footer())
    send_search_list()
    if st.query_params.get("timing"):
        st.caption("Server timing: " + " · ".join(f"{k} {v - _p:.2f}s" for (k, v), _p in
                                                  zip(_MARKS, [0.0] + [v for _, v in _MARKS[:-1]]))
                   + f" · total {time.perf_counter() - _T0:.2f}s")
    st.stop()

# ---------------------------------------------------------------------------
# Report: data
# ---------------------------------------------------------------------------

ticker = ss["ticker"]
band = st.container(key="band")
with band:
    show(ui.nav())
    cfg = search_bar(compact=True)
    search_hits()
    chip_row([(t, t) for t in ss["recent"] if t != ticker][:6], "chips_recent",
             label="Recent:" if any(t != ticker for t in ss["recent"]) else None, home=True)
thresholds, years, capex_basis, sec_ua = cfg["thresholds"], cfg["years"], cfg["capex_basis"], cfg["sec_ua"]
accrual_limit, capex_limit = thresholds["accrual_limit"], thresholds["capex_limit"]

loading = st.empty()
loading.markdown(ui.skeleton(ticker), unsafe_allow_html=True)
_sd = None
# Fire every independent request at once; the code below picks the answers up from the cache as it needs them.
_f_kind = _bg(instrument_type, ticker)  # first: a fund or index has no statements, so find out before waiting on them
_f_sec = _bg(load_sec_frames, ticker, sec_ua, fx.SEC_FACTS_VERSION) if cfg["src_key"] != "SEC" else None
_f_fin = _bg(load_financials, ticker, cfg["src_key"], sec_ua, fx.SEC_FACTS_VERSION)
for _fn, _args in ((load_market, (ticker,)),
                   (load_filing_events, (ticker, sec_ua)), (load_insiders, (ticker,)), (load_profile, (ticker, sec_ua)),
                   (logo_url, (ticker,)), (logo_light, (ticker,)), (live_quote, (ticker, refresh_key())),
                   (load_closes, (ticker,)), (load_bench, ())):
    _bg(_fn, *_args)
# A bond, warrant, unit, right or preferred share of a listed company (TMUSZ is T-Mobile's notes): its price isn't
# the share price, so the audit would value the company wrongly. Point to the shares instead.
_other = other_security(ticker) if (len(ticker) == 5 and ticker[-1] in "WURZ") or "-" in ticker else None
if _other:
    loading.empty()
    _main, _cname, _what = _other
    st.info(f"**{ticker} is {_cname}'s {_what}, not its ordinary shares.** Its price isn't the share price, so this "
            "tool audits the company through its shares:", icon=":material/info:")
    chip_row([(_main, f"Audit {_main} · {_cname}")], "chips_main", light=True)
    show(ui.footer())
    send_search_list()
    st.stop()

load_error = None
# Whichever answers first: cached statements (most reports) go straight on without waiting for the instrument
# type; a fund's statement requests take seconds of retries, so its type arrives first and skips them
_kind0 = None
try:
    _done, _ = futures_wait([_f_fin, _f_kind], timeout=1.5, return_when=FIRST_COMPLETED)
    if not (_f_fin in _done and not isinstance(_f_fin.result(), Exception)):
        _r = _f_kind.result(timeout=1.5)
        _kind0 = _r if isinstance(_r, str) else None
except Exception:
    _kind0 = None
try:
    _mark("page set up")
    if _kind0 in FUND_KINDS:
        # ETFs, funds, indexes, coins: Yahoo's statement requests for them come back empty after seconds of retries
        # (QQQ took 17s to say it's an ETF), so go straight to the explanation
        raise LookupError(f"{ticker} is a {_kind0}, not a company")
    data = load_financials(ticker, cfg["src_key"], sec_ua, fx.SEC_FACTS_VERSION)
    _mark("statements")
    mkt = load_market(ticker)
    if not mkt.get("fin_currency"):  # Yahoo's profile didn't answer: the currency check below needs SEC revenue
        _bg(load_sec_revenue, ticker, sec_ua)
    _mark("market data")
    _backup = _alts = None
    if _f_sec is not None and data["source"].startswith("Yahoo"):
        try:
            _sd = _f_sec.result(timeout=8)
            # Same currency only: Yahoo's Sony figures are in yen, and so are Sony's IFRS filings. Without Yahoo's
            # profile the currency is unknown, so only dollar filings are compared (as before).
            if isinstance(_sd, dict) and fx.same_basis(data["inc"], _sd["inc"], _sd.get("currency"),
                                                       mkt.get("fin_currency")):
                _sd["inc"].attrs.update(currency=_sd.get("currency"), taxonomy=_sd.get("taxonomy"))  # foreign filer?
                _backup, _alts = (_sd["inc"], _sd["bal"], _sd["cf"]), _sd.get("alts")
        except FutureTimeout:
            pass
    _mark("SEC filing data")
    m = audit_cached(ticker, data.get("source") or "", str(list(data["inc"].columns[:1])), len(data["inc"].columns),
                     years, capex_basis, _backup is not None, fx.SCORE_VERSION, getattr(fx, "_FILE_MTIME", 0.0),
                     data["inc"], data["bal"], data["cf"], _backup, _alts)
    _mark("audit")
except Exception as e:
    load_error = e
loading.empty()

if load_error is not None:
    kind = _kind0 or instrument_type(ticker)
    if kind in FUND_KINDS:
        label = {"ETF": "an ETF", "MUTUALFUND": "a mutual fund", "INDEX": "an index",
                 "CRYPTOCURRENCY": "a cryptocurrency", "CURRENCY": "a currency", "FUTURE": "a futures contract"}[kind]
        lead = (f"**{ticker} is {label}, not a company.** This tool audits one company's financial statements "
                "and annual report.")
        if kind in ("ETF", "MUTUALFUND"):
            hold = fund_holdings(ticker)
            if hold:
                st.warning(lead + " Audit one of its biggest holdings instead:", icon=":material/info:")
                chip_row([(s_, f"{s_} · {n_}") for s_, n_ in hold], "chips_hold", light=True)
            else:  # Yahoo wouldn't list the holdings: the biggest US companies are what most funds hold most of
                st.warning(lead + " A fund holds other companies' shares, or an asset like gold or bitcoin, so "
                           "there are no owner earnings to audit. Most stock funds' biggest holdings are the "
                           "largest US companies:", icon=":material/info:")
                chip_row([(t, f"{t} · {LB_NAME.get(t, t)}") for t in BIGGEST_US], "chips_hold", light=True)
        elif kind == "CRYPTOCURRENCY":
            st.warning(lead + " A coin has no financial statements, but these companies' results move with "
                       "crypto:", icon=":material/info:")
            chip_row([("COIN", "COIN · Coinbase"), ("MSTR", "MSTR · Strategy"), ("HOOD", "HOOD · Robinhood")],
                     "chips_crypto", light=True)
        else:
            st.warning(lead + " Try a company instead:", icon=":material/info:")
            chip_row([(t, t) for t in POPULAR_SEARCH[:6]], "chips_try", light=True)
    elif ticker.upper() in RENAMED:
        _new, _who = RENAMED[ticker.upper()]
        st.warning(f"**{ticker} is an old ticker: {_who} now trades as {_new}.**", icon=":material/info:")
        chip_row([(_new, f"Audit {_new} · {_who}")], "chips_renamed", light=True)
    elif ("isn't in the SEC's list" in str(load_error) and "no financial statements" in str(load_error)
          and live_quote(ticker, refresh_key()).get("price")):
        # Yahoo still knows the symbol but has no reports, and the SEC no longer lists it: taken over or delisted
        # (Kellanova after Mars bought it). Saying so beats a generic failure.
        _qt = live_quote(ticker, refresh_key()).get("time")
        _when = f" It last traded on {_qt.astimezone(ET):%-d %B %Y}." if _qt else ""
        st.warning(f"**{ticker} doesn't look listed any more.** Yahoo has no annual reports for it and it's no "
                   f"longer in the SEC's list of companies that file, which usually means it was taken over or "
                   f"delisted.{_when} Its old filings are still on SEC EDGAR, but there's nothing current to audit.",
                   icon=":material/info:")
        chip_row([(t, t) for t in POPULAR_SEARCH[:6]], "chips_try", label="Try:", light=True)
    else:
        try:
            _listed = ticker in fx.sec_ticker_map(sec_ua)
        except Exception:
            _listed = False
        _new = _listed and "isn't in the SEC's list" not in str(load_error)
        if _new:
            # Listed and filing, but no full year of standard annual results yet: a new listing, a SPAC, a shell
            st.info(f"**{ticker} has nothing to audit yet.** It's listed and files with the SEC, but its filings "
                    "don't have a full set of annual results in the standard form. That's usual for companies that "
                    "listed in the last year or two, SPACs (blank-check companies) and shells. It can be audited once "
                    "its annual reports carry a year of revenue, profit and cash flow.", icon=":material/schedule:")
        else:
            st.error(f"Couldn't build the financials for **{ticker}**.", icon=":material/error:")
        if cfg["src_key"] == "SEC":
            st.button("Switch back to Yahoo Finance data", key="back_yahoo", icon=":material/undo:",
                      on_click=_four_years, type="primary")
        hits = [] if _new else search_company(ticker)
        if not hits and not _new:  # Yahoo search found nothing: suggest close tickers from the SEC list instead
            uni = ticker_universe(sec_ua)
            names = dict(uni)
            hits = [(c, names[c]) for c in difflib.get_close_matches(ticker, list(names), n=4, cutoff=0.6)]
        if hits and hits[0][0] != ticker:
            chip_row([(s, f"{s} · {n}") for s, n in hits], "chips_dym", label="Did you mean:", light=True)
        if _new:
            chip_row([(t, t) for t in POPULAR_SEARCH[:6]], "chips_try", label="Try:", light=True)
        elif "isn't in the SEC's list" in str(load_error) and "no financial statements" in str(load_error):
            # Neither source knows it: a takeover or delisting (Kellanova, bought by Mars), or a typo
            st.info(f"Yahoo has no annual reports for {ticker} and it isn't in the SEC's list of companies that "
                    "currently file. That usually means it was taken over or delisted (its old filings stay on SEC "
                    "EDGAR), or that the ticker is mistyped.")
        else:
            st.info("This tool needs a US-listed company with at least three years of annual reports. If Yahoo is "
                    "rate-limiting, switch the data source to **SEC EDGAR XBRL** under Settings.")
    with st.expander("Technical details"):
        st.code(str(load_error)[:800], language=None)
    show(ui.footer())
    send_search_list()
    st.stop()

st.query_params["ticker"] = ticker
if "portfolio" in st.query_params:
    del st.query_params["portfolio"]
if not ss["recent"] or ss["recent"][0] != ticker:
    ss["recent"] = [ticker] + [t for t in ss["recent"] if t != ticker][:7]

profile = load_profile(ticker, sec_ua) if not (mkt.get("fin_currency") and mkt.get("industry")) else {}
currency, ccy_verified = mkt.get("fin_currency"), True
if not currency and data.get("currency"):  # statements straight from the SEC filing say their own currency
    currency = data["currency"]
if not currency and isinstance(_sd, dict) and _sd.get("currency"):
    # Net income matching the filing to within 2% in two or more years settles the currency: it's the filing's.
    # (Revenue alone can mislead: Diageo's net sales sit within 15% of its old pound-sterling gross sales.)
    _yrs = ((m.attrs.get("data_check") or {}).get("years") or {}).values()
    if sum(1 for y in _yrs if isinstance(y, dict) and y.get("net_income") in ("match", "alt")) >= 2:
        currency = _sd["currency"]
if not currency:
    if profile.get("form") == "10-K":
        currency = "USD"
    else:
        # Yahoo's profile call failed: use the currency whose SEC-reported revenue matches these statements,
        # rather than assuming dollars (which once put "$" on ASML's euro figures).
        found = (fx.match_currency(load_sec_revenue(ticker, sec_ua), m["revenue"])
                 if profile.get("form") and "revenue" in m.columns else None)
        currency, ccy_verified = found or mkt.get("price_currency") or "USD", bool(found)
if (ccy_verified and mkt.get("price_currency") and mkt["price_currency"] != currency
        and not mkt.get("fx_to_fin")):
    _rate = load_fx(mkt["price_currency"], currency)
    if _rate:
        mkt = {**mkt, "fx_to_fin": _rate}
cur = fx.currency_prefix(currency)
sec_name = profile.get("name")
company = (mkt.get("name") or data.get("name")
           or (sec_name.title() if sec_name and sec_name.isupper() else sec_name) or ticker)
sector, industry = mkt.get("sector"), mkt.get("industry") or profile.get("industry")
fy = fx.fy_labels(m)
flags = fx.detect_flags(m, **thresholds)
last = m.iloc[-1]
cum_ratio = fx.cumulative_oe_ratio(m)
n_red = sum(f.level == "red" for f in flags)
n_amber = sum(f.level == "amber" for f in flags)
n_pass = len(flags) - n_red - n_amber
price_ccy = mkt.get("price_currency") or "USD"
form_hint = profile.get("form") or ("10-K" if currency == "USD" else "20-F")
if form_hint == "40-F":
    form_hint = "annual report"


def live_price_and_cap() -> tuple[float | None, float | None, dict]:
    """Latest price, and market cap scaled to it from the slower-moving Yahoo figure (no extra request)."""
    q = live_quote(ticker, refresh_key())
    p0, cap0 = mkt.get("price"), mkt.get("market_cap")
    p_now = q.get("price") or p0
    cap = cap0 * p_now / p0 if cap0 and p0 and p_now else cap0
    return p_now, cap, q


_p_now, _cap_now, _ = live_price_and_cap()
if _cap_now:
    mkt = {**mkt, "price": _p_now, "market_cap": _cap_now}
elif _p_now and ccy_verified and price_ccy == currency and pd.notna(last.get("shares")) and last.get("shares") > 0:
    # Yahoo's share-count lookup failed but the price came back: price x latest diluted shares is close enough
    # for yields and multiples (not for ADRs, whose shares and listing differ, hence the same-currency check).
    mkt = {**mkt, "price": _p_now, "market_cap": float(_p_now) * float(last["shares"]), "mcap_est": True}
mcap_fin = None
if mkt.get("market_cap") and ccy_verified:
    mcap_fin = mkt["market_cap"] if price_ccy == currency else (
        mkt["market_cap"] * mkt["fx_to_fin"] if mkt.get("fx_to_fin") else None)
financial = fx.is_financial(m, sector, industry) or bool(profile.get("financial"))
if financial and instrument_type(ticker) in ("ETF", "MUTUALFUND"):
    # Commodity and bitcoin trusts (SLV, GLD, IBIT) file 10-Ks, so their statements load, but they're funds holding
    # one asset, not businesses: say so instead of calling them a bank
    st.warning(f"**{ticker} is an exchange-traded fund, not an operating company.** It files annual reports, but it's "
               "a trust that holds an asset (silver, gold, bitcoin and the like) rather than running a business, so "
               "there are no owner earnings or accounting red flags to audit. Try a company instead:",
               icon=":material/info:")
    chip_row([(t, t) for t in POPULAR_SEARCH[:6]], "chips_try", light=True)
    show(ui.footer())
    send_search_list()
    st.stop()
val = {} if financial else fx.valuation(m, mcap_fin, mkt.get("treasury_10y"))

# ---------------------------------------------------------------------------
# Report: header, verdict, key numbers
# ---------------------------------------------------------------------------

basis_note = "Maintenance CapEx" if capex_basis == "maintenance" else "Total CapEx"


@st.fragment(run_every=60 if us_market_open() else None)
def price_header():
    price, cap, q = live_price_and_cap()
    prev = q.get("prev_close") if q.get("price") else None
    day_change = price / prev - 1 if price and prev else None
    live, status = market_status(q.get("time")) if q else (False, None)
    show(ui.company_header(company, ticker, [sector, industry, f"{fy[0]}–{fy[-1]}", currency, basis_note],
                           data["source"], logo_url(ticker),
                           f"{fx.currency_prefix(price_ccy)}{price:,.2f}" if price else None, day_change,
                           f"Market cap {fx.fmt_money(cap, fx.currency_prefix(price_ccy))}" if cap else None,
                           status, live, logo_light(ticker)))


with band:
    price_header()

if not mkt.get("industry_key") and not financial:
    _rv0 = last.get("revenue")
    _bg(sec_peers, ticker, sec_ua, round(float(_rv0), -6) if pd.notna(_rv0) else None)

# A ticker whose last trade is weeks old has usually been acquired or delisted (Kenvue, bought by Kimberly-Clark
# in November 2026). Yahoo keeps serving its old statements and final price, which would otherwise read as live.
_gone = None
_q0 = live_quote(ticker, refresh_key())
_qt = _q0.get("time")
if _q0.get("no_trades") or (_qt is not None and datetime.now(timezone.utc) - _qt > timedelta(days=10)):
    try:
        _gone = "unlisted" if ticker.upper().replace(".", "-") not in fx.sec_ticker_map(sec_ua) else "stale"
    except Exception:
        _gone = "stale"
    _since = f"since {_qt.astimezone(ET):%-d %B %Y}" if _qt is not None else "in the past month"
    st.warning(f"**{ticker} hasn't traded {_since}.** "
               + ("It's no longer in the SEC's list of listed companies, which usually means it was acquired, merged "
                  "or delisted. " if _gone == "unlisted" else "It may have been suspended, delisted or acquired. ")
               + "The figures below are its last reported results and the valuation uses that final price, so read "
                 "this as history, not a live quote.", icon=":material/history:")

data_check = m.attrs.get("data_check") if data["source"].startswith("Yahoo") else None
if data_check is not None:
    _dc_level, _dc_line = fx.data_check_summary(data_check, list(m.index))
    show(ui.data_check_line(_dc_level, _dc_line))
elif isinstance(_sd, dict) and _sd.get("currency") and _sd["currency"] != currency and data["source"].startswith("Yahoo"):
    show(ui.data_check_line("gray", f"Not checked against the SEC filings: the filing reports in {_sd['currency']}, "
                                    f"Yahoo's figures are in {currency}."))
elif _gone == "unlisted":
    show(ui.data_check_line("gray", "Not checked against the SEC filings: the ticker is no longer in the SEC's list."))
elif data["source"].startswith("Yahoo") and currency == "USD":
    show(ui.data_check_line("gray", "Not checked against the SEC filings this time: the SEC's XBRL data for this "
                                    "ticker didn't load or has no annual statements yet (a new holding company, "
                                    "for example). The numbers below are Yahoo's alone."))

# The latest twelve months, from the 10-Qs filed since the last annual report (Coca-Cola's FY2025 10-K is ten
# months old by December 2026; three quarterly reports have come out since)
ttm = None
if (not financial and isinstance(_sd, dict) and _sd.get("currency") == currency and isinstance(_sd.get("ttm"), dict)
        and _sd["ttm"]["end"] > m.index[-1] + pd.Timedelta(days=20)):
    ttm = _sd["ttm"]
    _items = []
    if pd.notna(ttm["owner_earnings"]):
        _items.append((fx.fmt_money(ttm["owner_earnings"], cur), "owner earnings"))
        if pd.notna(ttm["oe_to_ni"]):
            _items.append((fx.fmt_x(ttm["oe_to_ni"]), "of net income"))
    _items.append((fx.fmt_money(ttm["net_income"], cur), "net income"))
    if pd.notna(ttm["fcf"]):
        _items.append((fx.fmt_money(ttm["fcf"], cur), "free cash flow"))
    if ttm.get("ytd_revenue_growth") is not None and pd.notna(ttm["ytd_revenue_growth"]):
        _n = max(1, round((ttm["end"] - ttm["start"]).days / 30.44))
        _items.append((f"{ttm['ytd_revenue_growth']:+.1%}",
                       f"revenue, {_n} months to {ttm['end']:%-d %b} vs a year earlier"))
    _fy_ratio = last["oe_to_ni"]
    _note, _lvl = None, "gray"
    if pd.notna(ttm["oe_to_ni"]) and pd.notna(_fy_ratio):
        if ttm["oe_to_ni"] < 0.7 <= _fy_ratio - 0.2:
            _note, _lvl = (f"Cash conversion has slipped since the {fy[-1]} annual report ({fx.fmt_x(_fy_ratio)} then): "
                           "worth reading the latest 10-Q before trusting the annual verdict."), "amber"
        elif _fy_ratio < 0.7 <= ttm["oe_to_ni"] - 0.2:
            _note, _lvl = (f"Cash conversion has recovered since the {fy[-1]} annual report "
                           f"({fx.fmt_x(_fy_ratio)} then)."), "green"
    _base = fx.fy_label(ttm["start"] - pd.Timedelta(days=1))  # the annual report the quarters follow
    show(ui.ttm_card(f"Latest 12 months · to {ttm['end']:%-d %b %Y} · from the 10-Q filings since {_base}",
                     _items, _note, _lvl))

_fv = _fscore = None
_kind = "Financial"
if financial:
    v_level, v_head, v_sub = ("gray", "Not a fit for this framework",
                              "Banks, insurers, brokers and REITs earn money on their balance sheet, so operating cash "
                              "flow, CapEx and working capital don't mean what they mean elsewhere. Treat the flags "
                              "below as noise, not warnings.")
    # Their own numbers and score instead (returns, costs, credit losses, capital; FFO and dividend cover for REITs)
    _fin_extra = data.get("fin") or (_sd.get("fin") if isinstance(_sd, dict) else None) or {}
    _kind = fx.financial_kind(sector, industry, profile.get("sic") if profile else None)
    try:
        _fv = fx.financial_view(m, _kind, _fin_extra)
        _fscore = fx.financial_score(m, _fv, _kind)
    except Exception:
        _fv = _fscore = None
    if _fscore and _fv and _fv["checks"]:
        _kw = {"Bank": "bank", "REIT": "REIT", "Insurer": "insurer"}.get(_kind, "financial-company")
        v_level = "green" if _fscore["score"] >= 6.5 else "amber" if _fscore["score"] >= 4 else "red"
        v_head = f"{_fscore['band']} {_kw} numbers"
        v_sub = (f"Scored as {'an' if _kw[0] in 'aeiou' else 'a'} {_kw}: on returns, capital"
                 + {"Bank": ", costs, credit losses and funding", "REIT": " and how well FFO covers the dividend",
                    "Insurer": " and underwriting"}.get(_kind, "") +
                 ". Owner earnings and the cash-flow flags further down don't describe a balance-sheet business, so "
                 "read them as background, not warnings.")
else:
    v_level, v_head, v_sub = fx.verdict(flags, m)
mscore = None if financial else fx.beneish_m(m)
zscore = None if financial else fx.altman_z(m, mcap_fin)
fscore = None if financial else fx.piotroski_f(m)
qscore = None if financial else fx.quality_score(m, flags, mscore, zscore, fscore, v_level)
if st.query_params.get("figures") == "json":
    # The exact yearly figures behind this report, as plain JSON, so they can be checked line by line against the
    # SEC filings (public data only; like ?lb=json for the leaderboard)
    import json as _json
    _cols = list(fx.CHECK_COLS) + ["owner_earnings", "gross_margin", "accruals_ratio"]
    _fig = {"ticker": ticker, "source": data.get("source"), "currency": currency, "financial": bool(financial),
            "price": mkt.get("price"), "price_currency": price_ccy, "market_cap": mkt.get("market_cap"),
            "market_cap_fin": mcap_fin, "score": (qscore or {}).get("score"), "oe_ni": cum_ratio,
            "data_check": fx.data_check_summary(data_check, list(m.index))[1] if data_check is not None else None,
            "sec_newer": str(data_check.get("sec_newer"))[:10] if data_check and data_check.get("sec_newer") else None,
            "years": {str(d)[:10]: {c: (None if pd.isna(m.at[d, c]) else round(float(m.at[d, c]), 4))
                                    for c in _cols if c in m.columns} for d in m.index},
            "sec": {d: v for d, v in (m.attrs.get("sec_vals") or {}).items()
                    if any(abs((pd.Timestamp(d) - y).days) <= 10 for y in m.index)}}
    def _clean(v):  # NaN isn't valid JSON (loss-making companies have no cash-backing ratio): write null
        if isinstance(v, dict):
            return {k: _clean(x) for k, x in v.items()}
        return None if isinstance(v, float) and not np.isfinite(v) else v
    st.code(_json.dumps(_clean(_fig), default=str), language=None)
    st.stop()
# Where it stands on the home-page leaderboard (same settings only, so the numbers compare): its rank overall and in
# its sector when it's on the board, or where it would rank when it isn't. All from the shared leaderboard in memory.
_rank = _rank_line = _rank_verdict = _sector = None
_n_lb, _sector_top = 0, []
_lbr = _lb_state()["rows"] if _lb_state().get("version") == fx.SCORE_VERSION else None
if (qscore and _lbr and cfg["src_key"] == "Auto" and years == 4 and capex_basis == "total"
        and tuple(sorted(thresholds.items())) == DEFAULT_TH):
    _ok = [r for r in _lbr if not r.get("error") and r.get("score") is not None and r["ticker"] in LB_TICKERS]
    if len(_ok) >= 0.8 * len(LEADERBOARD):
        _me = float(qscore["score"])
        _on = ticker in LB_TICKERS
        _others = [r for r in _ok if r["ticker"] != ticker]
        _rank, _n_lb = 1 + sum(r["score"] > _me for r in _others), len(_others) + (1 if _on else 0)
        _sector = (LB_GROUP.get(ticker) or YAHOO_SECTOR.get(sector or "")
                   or fx.sic_sector(profile.get("sic") if profile else None))
        _sec_rows = [r for r in _others if LB_GROUP[r["ticker"]] == _sector] if _sector else []
        _srank = 1 + sum(r["score"] > _me for r in _sec_rows)
        _sector_top = sorted(_sec_rows, key=lambda r: -r["score"])[:4]
        _in = f" · #{_srank} of {len(_sec_rows) + (1 if _on else 0)} in {_sector}" if _sec_rows else ""
        if _on:
            _rank_line = f"Ranks #{_rank} of {_n_lb} big S&P 500 companies"
            _rank_verdict = f"Leaderboard: #{_rank} of {_n_lb}{_in}"
        else:
            _rank_verdict = f"Would rank #{_rank} of {_n_lb + 1} next to the leaderboard's companies{_in}"

_mark("header")
_SECN = iter(range(1, 30))  # sections are numbered as they appear (some only show when they apply)
_SECS: list[tuple[str, str]] = []  # (short name, anchor) of each section drawn, for the jump links
_jump = st.empty()  # "On this page" links, filled in once every section has been drawn


def _sec(title: str, short: str | None = None) -> None:
    n = next(_SECN)
    anchor = f"s{n:02d}"
    _SECS.append((short or title.split(":")[0], anchor))
    show(ui.sec(f"{n:02d}", title, anchor))


_sec("Verdict")
_pdf: dict = {}  # filled in at the end of the report; the PDF itself is only built when someone asks for it


def _pdf_bytes() -> bytes:
    # clicked before the report finished filling _pdf in: still hand back a valid page with what's known so far
    return pdfsummary.one_pager({"ticker": ticker, "company": _pdf.get("company") or ticker,
                                 "url": f"https://10k-forensic-auditor.streamlit.app/?ticker={ticker}", **_pdf})


if _fscore and _fv and _fv["checks"]:
    _fp = sum(lv == "green" for lv, _, _ in _fv["checks"])
    show(ui.verdict_card(v_level, v_head, v_sub, _fp, len(_fv["checks"]), {
        "score": _fscore["score"], "band": _fscore["band"],
        "note": f"{_fscore['band']} · {_kind} score · {_fp} of {len(_fv['checks'])} checks pass · breakdown in the "
                f"{_kind} view below"}))
else:
    show(ui.verdict_card(v_level, v_head, v_sub, n_pass, len(flags), qscore, rank=_rank_verdict))
with st.container(horizontal=True, gap="small", key="verdict_tools"):
    st.download_button("Save a one-page PDF", _pdf_bytes, file_name=f"{ticker}_forensic_summary.pdf",
                       mime="application/pdf", icon=":material/picture_as_pdf:", key="pdf_dl_verdict",
                       on_click="ignore", help="The verdict, red flags and key numbers on one page, to print or send")
    pf_memory("add", "pfm_add", t=ticker)
if not financial:
    show(ui.plain_box(fx.plain_english(m, flags, company, val, cur)))
    # Car makers with a lending arm (Toyota, Ford, GM) put customer loans in receivables and leased cars in CapEx,
    # so owner earnings and the bloat tests measure the loan book as much as the factory.
    _rec, _rev = last.get("receivables"), last.get("revenue")
    _ratio = _rec / _rev if pd.notna(_rec) and pd.notna(_rev) and _rev > 0 else 0.0
    if _ratio >= 0.5 or ("auto manufacturer" in str(industry or "").lower() and _ratio >= 0.15):
        show("<div class='note'>⚠ <b>Big lending arm.</b> Receivables are "
             f"{_ratio:.0%} of revenue, which usually means the company finances its own customers (car loans and "
             "leases). Loans to customers count as working capital here and leased-out vehicles as CapEx, so owner "
             "earnings and the bloat tests look worse than the core business is. Read the flags with that in "
             "mind.</div>")

# Banks, insurers and REITs: owner earnings doesn't describe them, so show the numbers that do
if financial:
    if _fv and (_fv["rows"] or _fv["checks"]):
        _title = {"REIT": "REIT view: funds from operations and the dividend",
                  "Bank": "Bank view: lending, costs and capital",
                  "Insurer": "Insurer view: underwriting and capital",
                  "Life insurer": "Life insurer view: returns and capital"}.get(_kind, "Financial company view: returns and "
                                                                                  "capital")
        _sec(_title)
        _cols = [fx.fy_label(d) for d in m.index[-4:]]

        def _fv_cell(v, fmt):
            if v is None or pd.isna(v):
                return "<span class='muted'>n/a</span>"
            if fmt == "pct":
                return f"{v:.1%}"
            if fmt == "per_share":
                return f"{fx.currency_prefix(currency)}{v:,.2f}"
            return fx.fmt_money(v, cur)
        _body = "".join(
            f"<tr><td>{html.escape(lbl)}</td>" + "".join(
                f"<td class='num'>{_fv_cell(ser.get(d), fmt)}</td>" for d in m.index[-4:]) + "</tr>"
            for lbl, ser, fmt in _fv["rows"])
        show("<div class='tblwrap'><table class='scoretbl'><thead><tr><th>From the filings</th>"
             + "".join(f"<th>{c_}</th>" for c_ in _cols) + f"</tr></thead><tbody>{_body}</tbody></table></div>")
        for _lvl, _t, _d in _fv["checks"]:
            show(f"<p>{_pill(_lvl, {'green': 'Fine', 'amber': 'Watch', 'red': 'Red flag'}[_lvl])} "
                 f"<b>{html.escape(_t)}</b><br><span class='muted'>{html.escape(_d)}</span></p>")
        if _fscore:
            with st.expander(f"How the {_kind} score of {_fscore['score']:.1f} out of 10 is built"):
                show("<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Part</th><th>Points</th>"
                     "<th>Out of</th></tr></thead><tbody>"
                     + "".join(f"<tr><td>{html.escape(p_['label'])}</td><td class='num'>{p_['points']:.1f}</td>"
                               f"<td class='num'>{p_['max']:.1f}</td></tr>" for p_ in _fscore["parts"])
                     + "</tbody></table></div><div class='note'>Each part scores on a straight line between a weak "
                       "and a strong value, using the latest year. Parts the filings don't report are left out and "
                       "the rest are scaled up to 10, the same way the main score works. It's a different set of "
                       "tests from the main score, so compare it with other financial companies.</div>")
        show("<div class='note'>"
             + {"REIT": "FFO (funds from operations) is net income plus property depreciation, minus gains on property "
                        "sales, plus property write-downs: the standard way to see what a REIT's buildings earn. ",
                "Bank": "A bank's raw material is money: what matters is the spread it earns on loans, what it costs "
                        "to run, how much it sets aside for bad loans, and how much capital stands behind it. ",
                "Insurer": "An insurer earns from underwriting (premiums minus claims) and from investing the float. ",
                "Life insurer": "A life insurer pays out close to what it takes in premiums by design and earns on "
                                "investing the money over decades, so the claims-to-premiums test used for car and "
                                "home insurers doesn't apply, and there's no score: returns and capital are shown "
                                "instead. ",
                }.get(_kind, "")
             + "These figures come from the company's SEC filings; a line it doesn't report is left blank. They "
               "aren't part of the score out of 10, which is built for other businesses.</div>")

_sec_ccy = _sd.get("currency") if isinstance(_sd, dict) else None
if cfg["src_key"] != "SEC" and len(m) < 10 and (
        _sec_ccy == currency or (_sd is None and currency == "USD" and profile.get("form") in (None, "10-K"))):
    st.button("See up to 10 years from the SEC filings", key="go_10y", icon=":material/history:",
              on_click=_ten_years, type="tertiary",
              help="Yahoo gives 4 years. The SEC's own XBRL data, as filed in each annual report, goes back further.")
elif cfg["src_key"] == "SEC":
    st.button("Back to live Yahoo data (4 years)", key="go_4y", icon=":material/undo:", on_click=_four_years,
              type="tertiary")

notes = []
if years > len(m):
    notes.append(f"Only {len(m)} fiscal years available from this source. Pick SEC EDGAR XBRL under Settings for "
                 "a longer record.")
if capex_basis == "maintenance" and not m.attrs.get("has_ppe"):
    notes.append("No PP&E data for this company, so maintenance CapEx falls back to total CapEx.")
if not ccy_verified:
    notes.append(f"Couldn't confirm the reporting currency, so figures are assumed to be in {currency} and the "
                 "valuation row is hidden.")
if m.attrs.get("partial_year") is not None:
    notes.append(f"{fx.fy_label(m.attrs['partial_year'])} is left out: its annual report was filed recently and the "
                 "cash-flow detail owner earnings need (working capital, D&A) isn't in Yahoo's or the SEC's data yet. "
                 f"The report runs through {fy[-1]} and will pick the new year up once the data arrives.")
for _d in m.attrs.get("disc_ops") or []:
    if _d["date"] in m.index:
        notes.append(f"{fx.fy_label(_d['date'])} net income of {fx.fmt_money(_d['reported'], cur)} includes "
                     f"{fx.fmt_money(_d['reported'] - _d['continuing'], cur)} from discontinued operations (a business "
                     f"sold or spun off). The audit uses profit from continuing operations, "
                     f"{fx.fmt_money(_d['continuing'], cur)}, so a one-off gain or loss doesn't swamp the cash "
                     "comparison.")
_imp = m.loc[m["impairment"] > 0.05 * m["net_income_reported"].abs().clip(lower=1.0), "impairment"]
if len(_imp):
    notes.append("Owner earnings add back write-downs (impairments) of goodwill, brands and other long-lived assets: "
                 + "; ".join(f"{fx.fy_label(d)} {fx.fmt_money(v, cur)}" for d, v in _imp.items())
                 + ". Like depreciation they cut reported profit without using cash that year; the cash went out "
                   "earlier, when the asset was bought.")
if m.attrs.get("wc_netted") and (m["wc_netted"].abs() > 0).any():
    _wn = m.loc[m["wc_netted"].abs() > 0, "wc_netted"]
    notes.append(f"Working capital netted: every year {company}'s cash-flow statement adds back large non-cash charges "
                 f"(about {fx.fmt_money(_wn.mean(), cur)} a year) that reverse part of its working-capital line, "
                 "usually money paid upfront and expensed later (Visa's client incentives work this way). Counting "
                 "the payment but not the add-back would understate owner earnings, so the matching amounts are "
                 "netted in the '− Increase in working capital' row.")
if m.attrs.get("da_netted") and (m["da_netted"].abs() > 0).any():
    _dn = -m.loc[m["da_netted"].abs() > 0, "da_netted"]
    notes.append(f"Upfront payments netted against D&A: every year {company}'s cash-flow statement subtracts a large "
                 f"amount among its other operating adjustments (about {fx.fmt_money(_dn.mean(), cur)} a year) beside "
                 "a D&A figure of similar size. That's the pattern of costs paid upfront and amortised later (Netflix "
                 "pays for its shows this way), so adding the amortisation back without the payments would overstate "
                 "owner earnings. The payments are deducted, up to the D&A amount, in the '− Upfront payments netted "
                 "against D&A' row.")
if val and price_ccy != currency:
    notes.append(f"Market cap converted from {price_ccy} to {currency} at today's exchange rate so it lines up with "
                 "the financial statements.")

_sec("Earnings quality")
if financial:
    show("<div class='note'>For a bank, insurer or REIT these figures are shown for reference only. "
         "They aren't scored.</div>")
acc_high = last["accruals_ratio"] > accrual_limit and not financial
with st.container(key="kpis_fin" if financial else "kpis"):
    k1, k2, k3, k4 = st.columns(4)
    _ni_last = last["net_income"]
    k1.metric(f"Owner earnings {fy[-1]}", fx.fmt_money(last["owner_earnings"], cur),
              f"{fx.fmt_x(last['oe_to_ni'])} net income" if pd.notna(last["oe_to_ni"]) else
              f"net loss of {fx.fmt_money(-_ni_last, cur)}" if pd.notna(_ni_last) and _ni_last < 0 else
              "cash-flow detail not reported" if pd.isna(last["owner_earnings"]) else "net income not reported",
              delta_color="off", delta_arrow="off", help=HELP["oe"])
    k2.metric(f"Owner earnings / NI ({len(m)} yrs)", fx.fmt_pct(cum_ratio), f"{fy[0]}–{fy[-1]} combined",
              delta_color="off", delta_arrow="off", help=HELP["oe_ni"])
    k3.metric(f"Accruals ratio {fy[-1]}", fx.fmt_pct(last["accruals_ratio"]),
              "not scored" if financial else
              f"above {accrual_limit:.0%} limit" if acc_high else f"within {accrual_limit:.0%} limit",
              delta_color="inverse" if acc_high else "off", delta_arrow="auto" if acc_high else "off",
              help=HELP["acc"])
    k4.metric("Red / amber flags", f"{n_red} / {n_amber}",
              "not scored" if financial else f"{n_pass} of {len(flags)} checks pass", delta_color="off",
              delta_arrow="off", help=HELP["flags"])
show(ui.yoy_strip(fx.yoy_changes(m, financial=financial)))



# ---------------------------------------------------------------------------
# Second opinion: the classic scores GuruFocus and Stockopedia show, plus an Audit Analytics-style filing record
# ---------------------------------------------------------------------------
ZONE_COLOR = {"green": "green", "amber": "orange", "red": "red"}
frec = load_filing_events(ticker, sec_ua)
fflags = fx.filing_record_flags(frec) if frec else []
insiders = load_insiders(ticker)

_mark("verdict + quality")

# The shareable score cards take a few tenths of a second to draw (more with a logo to fetch), so they start now in
# the background and are ready by the time the Scores tab shows them.
_card_args = None
if qscore:
    try:
        _cash = (fx.fmt_pct(cum_ratio), "of profit backed by owner cash") if pd.notna(cum_ratio) else (
            fx.fmt_money(m["owner_earnings"].sum(), cur), f"owner earnings over {len(m)} years")
        _third = ((fx.fmt_pct(val["oe_yield"]), "owner-earnings yield") if val and pd.notna(val.get("oe_yield"))
                  else (f"{fscore['score']} / {fscore['out_of']}", "Piotroski F-Score") if fscore
                  else (f"{len(m)} years", "of annual reports checked"))
        _card_args = (company, ticker, f"{ticker} · {industry or sector or 'US-listed'} · {fy[0]}–{fy[-1]}",
                      float(qscore["score"]), qscore["band"], v_head, v_level,
                      (_cash, (f"{n_red} / {n_amber}", "red / amber flags"), _third), _rank_line,
                      f"{pd.Timestamp.now(tz='UTC'):%-d %b %Y}")
        _bg(score_cards, *_card_args)
    except Exception:
        _card_args = None
_sec("Second opinion: classic forensic scores", "Classic scores")
with st.container(key="scores"):
    s1, s2, s3, s4 = st.columns(4)
    if mscore:
        s1.metric(f"Beneish M-Score {fx.fy_label(mscore['year'])}", f"{mscore['score']:.2f}", mscore["label"],
                  delta_color=ZONE_COLOR[mscore["zone"]], delta_arrow="off", help=HELP["mscore"])
    else:
        s1.metric("Beneish M-Score", "n/a", "not meaningful for financials" if financial else "not enough data",
                  delta_color="off", delta_arrow="off", help=HELP["mscore"])
    if zscore:
        s2.metric(f"Altman Z-Score {fx.fy_label(zscore['year'])}", f"{zscore['score']:.2f}", zscore["label"],
                  delta_color=ZONE_COLOR[zscore["zone"]], delta_arrow="off", help=HELP["zscore"])
    else:
        s2.metric("Altman Z-Score", "n/a", "not meaningful for financials" if financial else
                  "needs market cap and balance sheet", delta_color="off", delta_arrow="off", help=HELP["zscore"])
    if fscore:
        s3.metric(f"Piotroski F-Score {fx.fy_label(fscore['year'])}", f"{fscore['score']} / {fscore['out_of']}",
                  fscore["label"], delta_color=ZONE_COLOR[fscore["zone"]], delta_arrow="off", help=HELP["fscore"])
    else:
        s3.metric("Piotroski F-Score", "n/a", "not meaningful for financials" if financial else "not enough data",
                  delta_color="off", delta_arrow="off", help=HELP["fscore"])
    if fflags:
        _worst = min(fflags, key=lambda f: {"red": 0, "amber": 1, "green": 2}[f.level])
        _issues = [f for f in fflags if f.level != "green"]
        s4.metric("Filing record (5 yrs)",
                  "Clean" if not _issues else f"{len(_issues)} issue{'s' if len(_issues) > 1 else ''}",
                  f"since {frec['since'][:4]}" if not _issues else _worst.title,
                  delta_color=ZONE_COLOR[_worst.level], delta_arrow="off", help=HELP["filing"])
    else:
        s4.metric("Filing record (5 yrs)", "n/a", "no longer listed" if _gone == "unlisted" else "not an SEC filer",
                  delta_color="off", delta_arrow="off", help=HELP["filing"])
if insiders:
    _bits = []
    if pd.notna(insiders.get("bought")):
        _n = insiders.get("buys")
        _bits.append(f"acquired {fx.fmt_count(insiders['bought'])} shares"
                     + (f" in {int(_n)} trade{'s' if _n != 1 else ''}" if pd.notna(_n) else ""))
    if pd.notna(insiders.get("sold")):
        _n = insiders.get("sells")
        _bits.append(f"sold {fx.fmt_count(insiders['sold'])}"
                     + (f" in {int(_n)} trade{'s' if _n != 1 else ''}" if pd.notna(_n) else ""))
    _np = insiders.get("net_pct")
    _net = (f", a net {abs(_np):.1%} {'rise' if _np > 0 else 'cut'} in their holdings"
            if pd.notna(_np) and abs(_np) >= 0.0005 else "")
    show(f"<div class='note'>👤 <b>Insiders, last 6 months:</b> {html.escape(' and '.join(_bits))}{_net}. "
         "Acquisitions include stock awards and option exercises, and most selling is pre-planned or for taxes, "
         "so the open-market buys in the 10-K's Form 4s are the stronger signal.</div>")
show("<div class='note'>These scores come from published research and don't change the verdict above: they're a "
     "second opinion. The workings are under <b>Scores &amp; filings</b> in the deep dive.</div>")


@st.fragment(run_every=60 if us_market_open() else None)
def valuation_row():
    price, cap, _q = live_price_and_cap()
    v = val
    if cap and mcap_fin and mkt.get("market_cap"):  # re-price with the latest quote, same currency handling
        v = fx.valuation(m, mcap_fin * cap / mkt["market_cap"], mkt.get("treasury_10y")) or val
    with st.container(key="vals"):
        v1, v2, v3, v4 = st.columns(4)
    v1.metric("Share price", f"{fx.currency_prefix(price_ccy)}{price:,.2f}" if price else "n/a", help=HELP["price"])
    v2.metric("Market cap" + (" (est.)" if mkt.get("mcap_est") else ""), fx.fmt_money(v["market_cap"], cur),
              help=HELP["mcap"] + (" Estimated as price × diluted shares, because Yahoo didn't return a market cap "
                                   "this time." if mkt.get("mcap_est") else ""))
    v3.metric(
        "Owner-earnings yield", fx.fmt_pct(v["oe_yield"]),
        (f"{v['spread'] * 100:+.1f} pts vs 10-yr ({fx.fmt_pct(v['treasury_10y'])})"
         if v.get("treasury_10y") else None),
        delta_color="normal", help=HELP["yield"],
    )
    v4.metric("Price / owner earnings", "n/a" if pd.isna(v["p_oe"]) else f"{v['p_oe']:.1f}x",
              f"FCF yield {fx.fmt_pct(v['fcf_yield'])}", delta_color="off", delta_arrow="off", help=HELP["poe"])


@st.fragment
def priced_in():
    """Reverse DCF in the style of Alpha Spread and Expectations Investing, run on owner earnings instead of
    analyst forecasts, plus a worst / your / best fair-value range."""
    oe_series = m["owner_earnings"].dropna()
    c1, c2, c3 = st.columns([1.15, 1, 1.25])
    start = c1.radio("Start from", ["Latest year", "3-year average"], horizontal=True, key="dcf_start",
                     help="The owner earnings to grow from. The average smooths out a lumpy year.")
    disc = c2.slider("Required return", 6.0, 14.0, 9.0, 0.5, format="%.1f%%", key="dcf_r",
                     help="The yearly return you want. 8-10% is typical for a large, steady company.") / 100
    hist = fx.cagr(m["revenue"])
    base_g = min(max(hist if hist is not None else 0.05, -0.05), 0.25)
    your_g = c3.slider("Your growth guess (next 10 years)", -10.0, 30.0, round(base_g * 100, 1), 0.5,
                       format="%.1f%%", key=f"dcf_g_{ticker}",
                       help="Starts at the company's past revenue growth. After year 10 it grows 2.5% a year.") / 100
    oe0 = oe_series.iloc[-1] if start == "Latest year" else oe_series.tail(3).mean()
    if pd.isna(oe0) or oe0 <= 0 or not mcap_fin:
        show("<div class='note'>Owner earnings are negative, so there's no cash stream to discount yet. Today's "
             "price is a bet that the business turns cash-positive.</div>")
        return
    g_imp = fx.implied_growth(oe0, mcap_fin, disc)
    if g_imp is not None:
        imp_txt = f"<b>{g_imp:+.1%} a year</b> for the next 10 years"
    elif fx.dcf_value(oe0, 1.0, disc) < mcap_fin:
        imp_txt = "<b>more than 100% a year</b>, which no business sustains for a decade"
    else:
        imp_txt = "<b>shrink by more than half every year</b>, so the price looks very low for these earnings"
    past = (f" For comparison, revenue grew {hist:+.1%} a year over the last {len(m)} years."
            if hist is not None else "")
    show(f"<div class='plain'><div><b>What the price assumes.</b> At a {disc * 100:.1f}% required return, today's "
         f"market value of {fx.fmt_money(mcap_fin, cur)} only makes sense if owner earnings grow {imp_txt}, then "
         f"2.5% a year after that.{past}</div></div>")
    price_now = mkt.get("price")
    body = ""
    for name, g in (("Worst case", your_g - 0.05), ("Your case", your_g), ("Best case", your_g + 0.05)):
        v = fx.dcf_value(oe0, g, disc)
        up = v / mcap_fin - 1
        per_share = f"{fx.currency_prefix(price_ccy)}{price_now * (1 + up):,.2f}" if price_now else "n/a"
        body += (f"<tr><td>{name}</td><td class='num'>{g:+.1%} a year</td><td class='num'>{fx.fmt_money(v, cur)}</td>"
                 f"<td class='num'>{per_share}</td><td class='num'><span class='pill {'green' if up >= 0 else 'red'}'>"
                 f"{up:+.0%}</span></td></tr>")
    show("<div class='tblwrap'><table class='dcf'><thead><tr><th>Scenario</th><th>Owner-earnings growth</th>"
         "<th>Business worth</th><th>Per share</th><th>vs today</th></tr></thead><tbody>" + body + "</tbody></table></div>"
         "<div class='note'>A two-stage discounted cash flow on owner earnings, not analyst forecasts. Small changes "
         "to the inputs move the answer a lot, so treat it as a range, not a price target.</div>")


def sector_section():
    """Its numbers next to its sector's on the leaderboard (median and the middle half), the three companies there
    closest to it in size, and a sector-adjusted reading of the CapEx and accruals flags. All from memory."""
    if financial or not _sector or not _lbr:
        return
    rows = [r for r in _lbr if r["ticker"] in LB_TICKERS and LB_GROUP[r["ticker"]] == _sector
            and not r.get("error") and r.get("score") is not None and r["ticker"] != ticker]
    if len(rows) < 5:
        return
    # Sizes in dollars, like the leaderboard's (TSM's statements are in TWD, its US shares price in dollars)
    me_cap = (mkt.get("market_cap") if mkt.get("price_currency") == "USD" else mcap_fin if currency == "USD"
              else None)
    sized = [r for r in rows if r.get("mcap")]
    peers = sorted(sized, key=lambda r: abs(np.log(r["mcap"] / me_cap)))[:3] if me_cap and me_cap > 0 else \
        sorted(sized, key=lambda r: -r["mcap"])[:3]
    me = {"score": qscore["score"] if qscore else None, "oe_ni": cum_ratio, "accruals": last["accruals_ratio"],
          "capex_ocf": fx.cumulative_capex_ratio(m), "oe_yield": val.get("oe_yield") if val else None,
          "red": n_red}
    spec = [("Score out of 10", "score", "num", +1), ("Profit backed by owner cash", "oe_ni", "pct", +1),
            ("Accruals ratio, latest year", "accruals", "pct", -1), ("CapEx / operating cash flow", "capex_ocf", "pct", -1),
            ("Owner-earnings yield", "oe_yield", "pct", +1), ("Red flags", "red", "int", -1)]

    def fmt(v, kind):
        if v is None or pd.isna(v):
            return "<span class='muted'>n/a</span>"
        return f"{v:.1f}" if kind == "num" else f"{v:.0%}" if kind == "pct" else f"{int(v)}"

    body, adjusted = "", {}
    for label, key, kind, better in spec:
        vals = pd.Series([r.get(key) for r in rows], dtype=float).dropna()
        mine = me.get(key)
        if len(vals) < 5:
            continue
        lo, med, hi = vals.quantile(0.25), vals.median(), vals.quantile(0.75)
        if mine is None or pd.isna(mine):
            read = "<span class='muted'>n/a</span>"
        else:
            top = mine > hi if better > 0 else mine < lo
            bottom = mine < lo if better > 0 else mine > hi
            read = (_pill("green", "Better than most") if top else _pill("red", "Worse than most") if bottom
                    else _pill("gray", "Typical"))
            adjusted[key] = (mine, med, hi, int((vals > mine).sum()) if better < 0 else int((vals < mine).sum()))
        body += (f"<tr><td>{label}</td><td class='num'><b>{fmt(mine, kind)}</b></td><td class='num'>{fmt(med, kind)}"
                 f"</td><td class='num'>{fmt(lo, kind)} to {fmt(hi, kind)}</td>"
                 + "".join(f"<td class='num'>{fmt(p.get(key), kind)}</td>" for p in peers) + f"<td>{read}</td></tr>")
    if not body:
        return
    _sec(f"Against its sector: {_sector}", "Sector")
    show(f"<p>{html.escape(company)} next to the {len(rows)} other {_sector.lower()} companies on the home page's "
         "leaderboard, and the three closest to it in size. Accounting that looks alarming in one industry is normal "
         "in another, so this is the fair comparison.</p>"
         "<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Measure</th><th>This company</th>"
         "<th>Sector median</th><th>Middle half</th>"
         + "".join(f"<th>{html.escape(p['ticker'])}</th>" for p in peers) + "<th>Reading</th></tr></thead>"
         f"<tbody>{body}</tbody></table></div>")
    # Sector-adjusted reading of the two flags that depend most on the industry
    notes_ = []
    for fl in flags:
        if fl.level == "green":
            continue
        key = {"CapEx intensity": "capex_ocf", "Accruals ratio": "accruals"}.get(fl.check)
        if key and key in adjusted:
            mine, med, hi, n_worse = adjusted[key]
            if mine <= hi:
                notes_.append(f"<b>{html.escape(fl.check)}</b> is flagged on the general limit, but {mine:.0%} is "
                              f"within the usual range for {_sector.lower()} (median {med:.0%}; {n_worse} of "
                              f"{len(rows)} spend more), so read it as normal for the industry rather than a warning.")
            else:
                notes_.append(f"<b>{html.escape(fl.check)}</b> stands out even for {_sector.lower()}: {mine:.0%} "
                              f"against a median of {med:.0%}.")
    for n_ in notes_:
        show(f"<div class='note'>{n_}</div>")
    vs_row([(ticker, p["ticker"]) for p in peers], "chips_vs", label="Head to head:", pick_for=ticker)


sector_section()

if val:
    _sec("Valuation at today's price", "Valuation")
    valuation_row()
    with st.expander("What's priced in? Reverse DCF and a fair-value range", icon=":material/calculate:"):
        priced_in()


def trading_section():
    """How the stock trades: volatility, beta and the moves around its earnings releases, then valuation, those
    moves and the accounting in one line. Two years of daily closes, fetched in the background at the start."""
    closes = load_closes(ticker)
    if closes is None or len(closes) < 30:
        return
    tc = fx.trading_context(closes, load_bench(), (frec or {}).get("earnings"))
    if not tc:
        return
    _sec("Trading context: how it moves", "Trading")
    with st.container(key="trade"):
        t1, t2, t3, t4 = st.columns(4)
    hv30, hv1y, beta = tc.get("hv30"), tc.get("hv1y"), tc.get("beta")
    t1.metric("Volatility, last 30 days", f"{hv30:.0%}" if hv30 is not None else "n/a",
              f"{hv1y:.0%} over a year" if hv1y is not None else None, delta_color="off", delta_arrow="off",
              help="How much the price has swung, as an annual figure (standard deviation of daily moves × √252). "
                   "The S&P 500 usually runs at 12-20%.")
    t2.metric("Beta vs S&P 500", f"{beta:.2f}" if beta is not None else "n/a",
              ("swings more than the market" if beta > 1.2 else "swings less than the market" if beta < 0.8
               else "moves with the market") if beta is not None else None, delta_color="off", delta_arrow="off",
              help="How much the stock has moved for each 1% move in the S&P 500 over the last year of daily prices.")
    tm = tc.get("typical_move")
    t3.metric("Typical earnings move", f"±{tm:.1%}" if tm is not None else "n/a",
              f"median of the last {len(tc['moves'])} reports" if tm is not None else
              "foreign filers' 6-Ks aren't tagged" if not (frec or {}).get("files_8k", True) else "not enough reports yet",
              delta_color="off", delta_arrow="off",
              help="The two-day move around each earnings release (close before the release day to close the day "
                   "after), from the dates of its earnings 8-Ks at the SEC. Options markets price the next one; this "
                   "is what actually happened.")
    nxt = tc.get("next_est")
    t4.metric("Next earnings report", f"~{pd.Timestamp(nxt):%-d %b %Y}" if nxt else "n/a",
              ("overdue on its usual timing" if tc.get("next_overdue") else "estimated from its usual timing")
              if nxt else None, delta_color="off", delta_arrow="off",
              help="Its last earnings release plus its usual gap between releases. Companies confirm the date on their "
                   "investor-relations site a few weeks ahead.")
    if tc.get("hi52") is not None:  # where the price sits in its past year, as stock pages show it
        _pc = fx.currency_prefix(price_ccy)
        _bits = [f"<b>{tc['ret_1y']:+.0%}</b> over the past year"] if tc.get("ret_1y") is not None else []
        _bits.append(f"{abs(tc['off_high']):.0%} below its 52-week high of {_pc}{tc['hi52']:,.2f}"
                     if tc["off_high"] < -0.005 else f"at its 52-week high of {_pc}{tc['hi52']:,.2f}")
        _bits.append(f"52-week low {_pc}{tc['lo52']:,.2f}")
        show(f"<div class='note'>Price: {' · '.join(_bits)}.</div>")
    oe_s = m["owner_earnings"].dropna()
    implied = (fx.implied_growth(oe_s.iloc[-1], mcap_fin, 0.09) if val and len(oe_s) and mcap_fin else None)
    lvl, head, reasons = fx.priced_for_perfection(val.get("oe_yield") if val else None, implied, tm, hv30,
                                                  0 if financial else n_red, None if financial else cum_ratio)
    why = ("; ".join(reasons) + ".") if reasons else "No stretched valuation, no violent moves, no accounting strain."
    show(f"<div class='datacheck {lvl}'><span class='dot'></span><span><b>{html.escape(head)}.</b> "
         f"{html.escape(why[0].upper() + why[1:])}</span></div>")
    if qscore and qscore["score"] >= 8 and ((hv30 or 0) >= 0.40 or (beta or 0) >= 1.5):
        show("<div class='note'>Solid accounting, but the stock trades like a rollercoaster: a strong score says the "
             "profit is real, not that the price is calm.</div>")
    if tc.get("moves"):
        with st.expander("Its last earnings moves", icon=":material/show_chart:"):
            show("<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Earnings release (8-K)</th>"
                 "<th>Two-day move</th></tr></thead><tbody>"
                 + "".join(f"<tr><td>{pd.Timestamp(d):%-d %b %Y}</td><td class='num'>{x:+.1%}</td></tr>"
                           for d, x in reversed(tc["moves"]))
                 + "</tbody></table></div><div class='note'>Not investment advice: past moves don't promise the next "
                   "one, and options can price a different move.</div>")


trading_section()

for n in notes:
    show(f"<div class='note'>⚠ {html.escape(n)}</div>")

sh1, sh2 = st.columns([1, 3.2], vertical_alignment="center")
sh1.markdown("<div class='note' style='font-weight:650'>🔗 Share this audit</div>", unsafe_allow_html=True)
sh2.code(f"{APP_URL}/?ticker={ticker}", language=None)

_mark("scores + valuation")
_sec("Deep dive")

_deep = st.tabs([
    ":material/account_balance_wallet: Owner earnings", ":material/flag: Red flags",
    ":material/fact_check: Scores & filings", ":material/compare_arrows: Compare",
    f":material/plagiarism: {'10-K' if form_hint == 'annual report' else form_hint} analysis", ":material/download: Export",
], key="deep_tabs", on_change="rerun")
tab_a, tab_b, tab_s, tab_p, tab_c, tab_d = _deep
# Tabs are drawn the first time they're opened, then kept. Drawing all six up front cost the browser about a second
# of work (four charts and some 1,700 page elements nobody had asked to see yet) before the page settled. The first
# click on a tab waits for one quick rerun; every later switch is instant, since the tab is already there.
_opened = ss.get("_tabs_opened")
if not _opened or _opened[0] != ticker:
    _opened = (ticker, {0})
_opened[1].update(i for i, t_ in enumerate(_deep) if getattr(t_, "open", False))
ss["_tabs_opened"] = _opened
_EAGER_TABS = os.environ.get("FA_EAGER_TABS") == "1"  # the test suite checks every tab in one run


class _SkipTab(Exception):
    pass


class _LazyTab:
    """`with suppress(_SkipTab), _LazyTab(tab, i):` runs the body inside the tab if it has been opened; otherwise it
    leaves a short placeholder there and skips the body."""
    def __init__(self, tab, i: int):
        self.tab, self.i = tab, i

    def __enter__(self):
        if _EAGER_TABS or self.i in _opened[1]:
            return self.tab.__enter__()
        with self.tab:  # holds the tab's usual height, so the page doesn't jump while the section comes in
            show("<div class='tab-wait'><span class='spin'></span>Loading this section…</div>")
        raise _SkipTab

    def __exit__(self, *exc):
        return self.tab.__exit__(*exc)


# ---------------------------------------------------------------------------
# Module A: Owner earnings
# ---------------------------------------------------------------------------

with tab_a:
    show(ui.formula())
    div, unit = scale_for(list(m["net_income"]) + list(m["owner_earnings_total"]) + list(m["ocf"]))
    ytitle = f"{currency} {unit}"

    left, right = st.columns([3, 2])
    with left:
        fig = go.Figure()
        fig.add_bar(name="GAAP net income", x=fy, y=m["net_income"] / div, marker_color=C["ni"],
                    hovertemplate="%{y:,.2f}" + unit)
        fig.add_bar(name="Owner earnings (total CapEx)", x=fy, y=m["owner_earnings_total"] / div,
                    marker_color=C["oe"], hovertemplate="%{y:,.2f}" + unit)
        if m.attrs.get("has_ppe"):
            fig.add_bar(name="Owner earnings (maintenance CapEx est.)", x=fy, y=m["owner_earnings_maint"] / div,
                        marker_color=C["oe2"], marker_pattern_shape="/", hovertemplate="%{y:,.2f}" + unit)
        fig.add_scatter(name="Operating cash flow", x=fy, y=m["ocf"] / div, mode="lines+markers",
                        line=dict(color=C["ocf"], width=2.5, dash="dot"), marker=dict(size=8),
                        hovertemplate="%{y:,.2f}" + unit)
        fig.update_layout(barmode="group", bargap=0.22)
        top = max([v for v in list(m["net_income"] / div) + list(m["owner_earnings_maint"] / div) +
                   list(m["ocf"] / div) if v == v] + [0])
        low = min([v for v in list(m["owner_earnings_total"] / div) if v == v] + [0])
        fig.update_yaxes(range=[low * 1.15, top * 1.12])
        chart(style(fig, "Reported profit vs cash owners could actually take out", ytitle))
    with right:
        steps = [last["net_income"], last["da"], -last["capex_used"], -last["wc_investment"]]
        names = ["Net income", "+ D&A", "− CapEx", "− ΔWC"]
        if last["impairment"]:
            steps.insert(2, last["impairment"])
            names.insert(2, "+ Write-<br>downs")
        if last.get("da_netted_paid", 0) and last["da_netted_paid"] == last["da_netted_paid"]:
            steps.insert(2, -last["da_netted_paid"])
            names.insert(2, "− Upfront<br>payments")
        steps = [0 if v != v else v for v in steps]
        wf = go.Figure(go.Waterfall(
            x=names + ["Owner<br>earnings"],
            measure=["absolute"] + ["relative"] * (len(steps) - 1) + ["total"],
            y=[v / div for v in steps] + [0],
            text=[fx.fmt_money(v, cur) for v in steps] + [fx.fmt_money(sum(steps), cur)],
            textposition="outside", cliponaxis=False,
            increasing=dict(marker_color=C["oe"]), decreasing=dict(marker_color=C["red"]),
            totals=dict(marker_color=C["ocf"]), connector=dict(line=dict(color="rgba(15,23,42,.25)")),
        ))
        wf_fig = style(wf, f"{fy[-1]} bridge: GAAP profit → owner earnings", ytitle)
        wf_fig.update_xaxes(tickangle=0)
        wf_fig.update_layout(margin=dict(l=16, r=30, t=52, b=10))
        chart(wf_fig)

    _imp_shown = bool((m["impairment"].abs() > 0).any())
    a_rows = [r for r in fx.TABLE_ROWS if r[1] in
              ("net_income", "da", "da_netted_paid", "capex_used", "wc_investment", "owner_earnings", "ocf", "fcf",
               "sbc", "fcf_after_sbc", "oe_to_ni") or (r[1] == "impairment" and _imp_shown)]
    metrics_grid(fx.metrics_table(m, cur, a_rows))
    show("<div class='note'>Stock-based compensation is already deducted in net income, so owner earnings account for "
         "it. Operating cash flow adds it back, which is why 'FCF after stock comp' is the fairer cash figure for tech "
         "companies.</div>")

    # Where the owner earnings went: Buffett's second question, after "how much does it really earn"
    cap_alloc = None if financial else fx.capital_allocation(m, mcap_fin, cur)
    if cap_alloc:
        show("<h4 class='subhead'>Where the owner earnings went</h4>")
        ca = go.Figure()
        ca.add_bar(name="Dividends", x=fy, y=m["dividends"].fillna(0) / div, marker_color=C["ocf"],
                   hovertemplate="%{y:,.2f}" + unit)
        ca.add_bar(name="Net buybacks", x=fy, y=m["net_buybacks"].fillna(0) / div, marker_color=C["inv"],
                   hovertemplate="%{y:,.2f}" + unit)
        if (m["acquisitions"].fillna(0) > 0).any():
            ca.add_bar(name="Acquisitions", x=fy, y=m["acquisitions"].fillna(0) / div, marker_color=C["ar"],
                       hovertemplate="%{y:,.2f}" + unit)
        ca.add_scatter(name="Owner earnings", x=fy, y=m["owner_earnings"] / div, mode="lines+markers",
                       line=dict(color=C["oe"], width=2.5), marker=dict(size=8), hovertemplate="%{y:,.2f}" + unit)
        ca.update_layout(barmode="relative", bargap=0.3)
        chart(style(ca, "Payouts and deals against owner earnings", ytitle, h=360))
        show(f"<div class='note'>{html.escape(cap_alloc['line'])}</div>")
        if cap_alloc["warning"]:
            show(f"<div class='note warn'>{html.escape(cap_alloc['warning'])}</div>")

# ---------------------------------------------------------------------------
# Module B: Red flags
# ---------------------------------------------------------------------------

_mark("owner earnings tab")
with suppress(_SkipTab), _LazyTab(tab_b, 1):
    cols = st.columns(2)
    for i, f in enumerate(flags):
        cols[i % 2].markdown(badge(f), unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        acc = m["accruals_ratio"]
        fig = go.Figure(go.Bar(
            x=fy, y=acc, marker_color=[C["red"] if v > accrual_limit else C["oe"] for v in acc],
            text=[f"{fx.fmt_pct(v)}{' ⚠' if v > accrual_limit else ''}" for v in acc], textposition="outside",
            hovertemplate="%{y:.2%}", name="Accruals ratio",
        ))
        fig.add_hline(y=accrual_limit, line_dash="dash", line_color=C["red"],
                      annotation_text=f"{accrual_limit:.0%} warning", annotation_position="top left")
        chart(style(fig, "Accruals ratio: (NI − OCF) / avg. total assets", pct=True, h=360))
    with c2:
        ci = m["capex_intensity"]
        fig = go.Figure(go.Scatter(x=fy, y=ci, mode="lines+markers+text", text=[fx.fmt_pct(v) for v in ci],
                                   textposition="top center", line=dict(color=C["ocf"], width=3),
                                   marker=dict(size=9), hovertemplate="%{y:.1%}", name="CapEx / OCF"))
        fig.update_traces(cliponaxis=False)
        fig.add_hline(y=0.5, line_dash="dot", line_color=C["amber"], annotation_text="50% watch",
                      annotation_position="top right", annotation_xanchor="right")
        fig.add_hline(y=capex_limit, line_dash="dash", line_color=C["red"],
                      annotation_text=f"{capex_limit:.0%} red line", annotation_position="top right",
                      annotation_xanchor="right")
        fig.update_yaxes(range=[0, max(capex_limit, ci.max() if ci.notna().any() else 0) * 1.18])
        fig.update_xaxes(range=[-0.4, len(fy) - 0.6])
        chart(style(fig, "CapEx intensity: share of operating cash flow reinvested", pct=True, h=360))

    fig = go.Figure()
    for col, name, color in (("rev_growth", "Revenue", C["ni"]), ("ar_growth", "Receivables", C["ar"]),
                             ("inv_growth", "Inventory", C["inv"])):
        if m[col].notna().any():
            fig.add_bar(name=name, x=fy, y=m[col], marker_color=color, hovertemplate="%{y:+.1%}",
                        text=[fx.fmt_pct(v, signed=True) for v in m[col]], textposition="outside")
    fig.update_layout(barmode="group")
    chart(style(fig, "Working-capital bloat: are receivables or inventory outrunning sales?", pct=True, h=380))

    with st.expander("Full metrics table (screen-reader friendly view of every chart)"):
        metrics_grid(fx.metrics_table(m, cur))

# ---------------------------------------------------------------------------
# Scores & filings: the workings behind the second-opinion row
# ---------------------------------------------------------------------------


_mark("red flags tab")
card_png = story_png = None  # the shareable score cards, made in the Scores tab and offered again under Export
with suppress(_SkipTab), _LazyTab(tab_s, 2):
    show("<div class='lead-in'>Three scoring models from academic research that sites like GuruFocus, "
         "Stockopedia and Stock Rover show side by side, plus the company's filing record with the SEC. Each is a "
         "screen, not a conclusion: a bad score is a reason to read the 10-K closely, not proof of anything.</div>")

    if qscore:
        st.markdown(f"#### Score: {qscore['score']:.1f} out of 10 ({qscore['band']})")
        _rows = "".join(f"<tr><td>{html.escape(p_['label'])}</td><td class='num'>{p_['points']:.1f} / {p_['max']:.1f}</td></tr>"
                        for p_ in qscore["parts"])
        c_tbl, c_web = st.columns([1.45, 1], vertical_alignment="center")
        with c_tbl:
            show(f"<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Part</th><th>Points</th></tr></thead>"
                 f"<tbody>{_rows}</tbody></table></div>")
        with c_web:
            # The shape of the score, the way Simply Wall St's "snowflake" shows it: each spoke is one part, filled
            # to the share of its points earned, so strengths and weak spots show at a glance.
            if len(qscore["parts"]) >= 3:
                chart(score_web(qscore))
        _sn = ("Every company is scored the same way, so scores can be compared and ranked: 8 and above is strong, "
               "6 to 8 solid, 4 to 6 mixed, under 4 weak.")
        if qscore["missing"]:
            _sn += (" Not measurable here: " + "; ".join(x.split(":")[0].split(" (")[0] for x in qscore["missing"])
                    + ", so the other parts are scaled up to keep the total out of 10.")
        if qscore["capped"]:
            _sn += (f" The parts add up to {qscore['raw']:.1f}, but a score can't contradict the verdict: with this "
                    f"verdict, points above {qscore['soft_from']:.0f} count for less so it stays under "
                    f"{qscore['cap']:.1f}, which gives {qscore['score']:.1f}.")
        _lost = max(qscore["parts"], key=lambda p_: p_["max"] - p_["points"])
        if _lost["max"] - _lost["points"] >= 0.5:
            _sn += (f" Most points lost on: {_lost['label'].split(' (')[0].split(':')[0]} "
                    f"({_lost['points']:.1f} of {_lost['max']:.1f}).")
        if _rank_line:
            _sn += f" Ranks {_rank} of {_n_lb} on the home page's leaderboard of big S&P 500 companies."
        elif _rank_verdict:
            _sn += (f" It isn't on the home page's leaderboard, but with this score it would rank {_rank} of "
                    f"{_n_lb + 1} there.")
        show(f"<div class='note'>{html.escape(_sn)}</div>")
        if _sector_top:  # one click to the best-scoring neighbours, already scored, so they open fast
            chip_row([(r["ticker"], f"{r['ticker']} · {r['score']:.1f}") for r in _sector_top], "chips_sector",
                     label=f"Top in {_sector}:")

        _mark("scores: table + radar")
        # A picture of the score to post (Instagram, LinkedIn): same numbers as the report. Usually drawn already,
        # in the background while the sections above were built (see _card_args).
        try:
            card_png, story_png = score_cards(*_card_args) if _card_args else (None, None)
        except Exception:
            card_png = story_png = None
        if card_png:
            c_img, c_txt = st.columns([0.85, 2], vertical_alignment="center")
            with c_img:
                st.image(card_png, width=260)
            with c_txt:
                st.markdown("**Share this score**")
                show("<div class='note'>Ready-to-post pictures of this result, with the same numbers as the report and "
                     "the date they were made: one for a post (4:5, Instagram and LinkedIn) and one that fills a "
                     "story (9:16).</div>")
                b1, b2 = st.columns(2)
                with b1:
                    st.download_button("For a post (4:5)", lambda b=card_png: b, file_name=f"{ticker}_score_card.png",
                                       mime="image/png", icon=":material/image:", key="card_dl_scores",
                                       width="stretch", on_click="ignore")
                with b2:
                    if story_png:
                        st.download_button("For a story (9:16)", lambda b=story_png: b,
                                           file_name=f"{ticker}_score_story.png",
                                           mime="image/png", icon=":material/smartphone:", key="story_dl_scores",
                                           width="stretch", on_click="ignore")
                st.caption("Or share the link to this report (copy button on the right):")
                st.code(f"{APP_URL}/?ticker={ticker}", language=None)

    _mark("scores: card")
    st.markdown("#### Beneish M-Score: was profit dressed up?")
    if mscore:
        _mc = mscore.get("capped") or {}
        rows = "".join(
            f"<tr><td><b>{k}</b> · {fx.BENEISH_LABEL[k][0]}<br><span class='muted'>{fx.BENEISH_LABEL[k][1]}</span></td>"
            f"<td class='num'>{v:.3f}{' (no data, set to 1)' if k in mscore['imputed'] else ''}"
            f"{f' (actual {_mc[k]:.2f}, counted as {v:.0f})' if k in _mc else ''}</td>"
            f"<td class='num'>{fx.BENEISH_W[k]:+.3f}</td><td class='num'>{fx.BENEISH_W[k] * v:+.3f}</td></tr>"
            for k, v in mscore["parts"].items())
        show(f"<p>{fx.fy_label(mscore['year'])} against the year before: <b>{mscore['score']:.2f}</b> "
             f"{_pill(mscore['zone'], mscore['label'])}. Beneish's cut-off is −1.78: above it, a company looked more "
             "like the manipulators in his sample than the honest reporters. Most healthy companies sit between "
             "−3 and −2.2.</p>"
             "<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Input</th><th>Value</th><th>Weight</th><th>Adds</th></tr></thead>"
             f"<tbody>{rows}<tr><td><b>Constant</b></td><td></td><td></td><td class='num'>−4.840</td></tr></tbody>"
             "</table></div>")
        if mscore.get("capped"):
            show("<div class='note'>" + ", ".join(sorted(mscore["capped"])) + " came out far outside the range "
                 "Beneish's sample covered, so it counts as " + f"{fx.BENEISH_CAP:.0f}" + " at most. A swing that "
                 "big usually comes from one unusual year (a large write-down in cost of sales, a big acquisition), "
                 "which the model wasn't built to read.</div>")
    else:
        show("<div class='note'>Not shown: " + ("Beneish built the model on industrial companies; it doesn't fit a "
             "bank's balance sheet." if financial else "needs at least two years of receivables, sales, total "
             "assets and operating cash flow.") + "</div>")

    st.markdown("#### Altman Z-Score: how close to financial distress?")
    if zscore:
        names = {"X1": ("Working capital / total assets", 1.2), "X2": ("Retained earnings / total assets", 1.4),
                 "X3": ("Operating profit (EBIT) / total assets", 3.3), "X4": ("Market value / total liabilities", 0.6),
                 "X5": ("Sales / total assets", 1.0)}
        rows = "".join(f"<tr><td>{names[k][0]}{' (no data, set to 0)' if k in zscore['missing'] else ''}</td>"
                       f"<td class='num'>{v:.3f}</td><td class='num'>×{names[k][1]}</td>"
                       f"<td class='num'>{names[k][1] * v:+.3f}</td></tr>" for k, v in zscore["parts"].items())
        show(f"<p>{fx.fy_label(zscore['year'])}: <b>{zscore['score']:.2f}</b> {_pill(zscore['zone'], zscore['label'])}. "
             "Above 2.99 is safe and below 1.81 is the distress zone, where most of Altman's bankrupt companies sat "
             "two years before failing. Asset-light businesses (software, services) score high almost by default, "
             "so the model says most about capital-heavy companies.</p>"
             "<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Ratio</th><th>Value</th><th>Weight</th><th>Adds</th></tr></thead>"
             f"<tbody>{rows}</tbody></table></div>")
    else:
        show("<div class='note'>Not shown: " + ("the model doesn't fit banks, insurers or REITs." if financial else
             "needs a market cap plus total liabilities and operating profit on the balance sheet.") + "</div>")

    st.markdown("#### Piotroski F-Score: is the business getting stronger?")
    if fscore:
        rows = "".join(
            f"<tr><td>{name}</td><td>{_pill('gray', 'no data') if ok is None else _pill('green', 'Pass') if ok else _pill('red', 'Fail')}</td></tr>"
            for name, ok in fscore["tests"])
        show(f"<p>{fx.fy_label(fscore['year'])} against the year before: <b>{fscore['score']} of {fscore['out_of']}</b> "
             f"{_pill(fscore['zone'], fscore['label'])}. Piotroski found that cheap stocks scoring 8-9 went on to beat "
             "those scoring 0-1 by a wide margin.</p>"
             f"<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Test</th><th>Result</th></tr></thead><tbody>{rows}</tbody></table></div>")
    else:
        show("<div class='note'>Not shown: " + ("gross margin, the current ratio and asset turnover don't mean "
             "the same thing for a bank, so the tests don't apply." if financial else "needs at least two years of "
             "profit, cash flow, assets and revenue.") + "</div>")

    _mark("scores: M, Z, F")
    st.markdown("#### Filing record with the SEC")
    try:
        _cik = fx.sec_ticker_map(sec_ua).get(ticker)
    except Exception:
        _cik = None
    if _cik:
        show(f"<div class='note'>🔔 <b>Get told when {html.escape(ticker)} files.</b> The SEC publishes a free feed of "
             f"<a href='https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(_cik):010d}&type=&dateb="
             "&owner=include&count=40&output=atom' target='_blank' rel='noopener'>every new filing</a>: add it to a "
             "feed reader (Feedly, Inoreader) or an alert service such as IFTTT to get an email when a new 10-K, 10-Q "
             "or 8-K lands, then reopen this audit to see whether the flags moved.</div>")
    if frec:
        for f in fflags:
            show(f"<p>{_pill(f.level, {'green': 'Clean', 'amber': 'Watch', 'red': 'Red flag'}[f.level])} "
                 f"<b>{html.escape(f.title)}</b><br><span class='muted'>{html.escape(f.detail)}</span></p>")
        if frec["events"]:
            items = "".join(f"<li>{e['date']}: <a href='{e['url']}' target='_blank' rel='noopener'>{e['form']}</a> · "
                            f"{fx.FILING_EVENT_TEXT[e['kind']]}</li>" for e in frec["events"][:12])
            show(f"<ul class='events'>{items}</ul>")
        if not frec.get("files_8k", True):
            show("<div class='note'>Foreign companies file 6-Ks instead of 8-Ks, so auditor changes and restatement "
                 "notices aren't tagged the same way; only late filings and amended annual reports are checked.</div>")
    else:
        show("<div class='note'>Not shown: this company doesn't file with the SEC (or the SEC didn't answer).</div>")

    if insiders:
        st.markdown("#### Insider buying and selling (last 6 months)")
        cells = [("Acquired (incl. awards)", fx.fmt_count(insiders.get("bought")), insiders.get("buys")),
                 ("Sold", fx.fmt_count(insiders.get("sold")), insiders.get("sells"))]
        rows = "".join(f"<tr><td>{a}</td><td class='num'>{b} shares</td>"
                       f"<td class='num'>{'' if pd.isna(c) else f'{int(c)} trades'}</td></tr>" for a, b, c in cells)
        _np = insiders.get("net_pct")
        show(f"<div class='tblwrap'><table class='scoretbl'><tbody>{rows}</tbody></table></div>"
             + (f"<p>Net change in insider holdings: <b>{_np:+.1%}</b>.</p>" if pd.notna(_np) else "")
             + "<div class='note'>From Form 4 filings via Yahoo Finance. Acquisitions include stock awards and "
               "option exercises, not just open-market buys. Selling is common (taxes, planned sales); several "
               "insiders buying on the open market at once is rarer and more telling.</div>")

    if data_check and data_check.get("checked"):
        _mark("scores: filings + insiders")
        st.markdown("#### Data check: Yahoo's numbers against the SEC filings")
        _yrs = [d for d in m.index if d in data_check["years"]]
        _diff = {(x["date"], x["item"]): x for x in data_check["diffs"] + (data_check.get("corrected") or [])}
        _cellmap = {"match": "<span class='pill green'>✓</span>", "filled": "<span class='pill gray'>filled</span>",
                    "alt": "<span class='pill green'>✓</span><br><span class='muted'>other line</span>",
                    "no_sec": "<span class='muted'>not in filing</span>", "missing": "<span class='muted'>missing</span>"}
        _rows = ""
        for _k, _lab in fx.CHECK_ITEMS:
            _cells = ""
            for _d in _yrs:
                _st = data_check["years"][_d].get(_k)
                if _st in ("differs", "corrected"):
                    _x = _diff[(_d, _k)]
                    _tag = (f"<span class='pill amber'>{_x['gap']:+.1%}</span>" if _st == "differs" else
                            "<span class='pill green'>SEC used</span>")
                    _cells += (f"<td class='num'>{_tag}<br><span class='muted'>"
                               f"Yahoo {fx.fmt_money(_x['main'], cur)} · SEC {fx.fmt_money(_x['sec'], cur)}</span></td>")
                else:
                    _cells += f"<td class='num'>{_cellmap.get(_st, '–')}</td>"
            _rows += f"<tr><td>{_lab}</td>{_cells}</tr>"
        _hd = "".join(f"<th>{fx.fy_label(_d)}</th>" for _d in _yrs)
        show(f"<div class='tblwrap'><table class='scoretbl'><thead><tr><th>Item</th>{_hd}</tr></thead>"
             f"<tbody>{_rows}</tbody></table></div>")
        _nf = [f for f in data_check["filled"] if f["date"] in m.index]
        _notes = ("Each figure is compared with the company's own XBRL filing for the same year (the latest filing "
                  "wins, so restated numbers count). Where Yahoo's operating cash flow, CapEx or total assets "
                  "differ from the filing by more than 2% and no other line of the filing explains it, the report "
                  "uses the filing's number ('SEC used'): Yahoo's CapEx, for instance, sometimes folds in acquisitions "
                  "or licences, which would make owner earnings look smaller than they are. Revenue and net income "
                  "are compared but not replaced: a revenue gap is usually a definition (excise duties, other "
                  "income), and the report uses profit from continuing operations in years with a sale of a "
                  "business.")
        if any(x.get("item") == "receivables" for x in data_check.get("corrected") or []):
            _x = next(x for x in data_check["corrected"] if x["item"] == "receivables")
            _notes += (f" Receivables come from the filing's accounts receivable ({fx.fmt_money(_x['sec'], cur)} "
                       f"in the latest year): Yahoo's figure ({fx.fmt_money(_x['main'], cur)}) "
                       + ("also counts customer funds or loans, so days-to-collect would mean little."
                          if _x['main'] > _x['sec'] else "leaves part of the line out.") )
        if any(x.get("item") == "shares" for x in data_check.get("corrected") or []):
            _x = next(x for x in data_check["corrected"] if x["item"] == "shares")
            _notes += (f" The share count also comes from the filing: Yahoo's ({fx.fmt_count(_x['main'])}) was "
                       f"{_x['main'] / _x['sec']:.1f}× the filing's ({fx.fmt_count(_x['sec'])}), usually a stock split "
                       "counted twice.")
        _na = [x for x in data_check.get("alt", []) if x["date"] in m.index]
        if _na:
            _seen = []
            for x in _na:
                _t = f"{dict(fx.CHECK_ITEMS)[x['item']].lower()} matches the filing's “{x['line']}” line"
                if _t not in _seen:
                    _seen.append(_t)
            _notes += (" 'Other line' means Yahoo's figure is the same number under a different heading in the "
                       f"filing: {'; '.join(_seen[:4])}.")
        if _nf:
            _notes += (" Filled from the filings because Yahoo left them blank: "
                       + ", ".join(f"{fx.ITEM_NAMES.get(f['item'], f['item'].replace('_', ' '))} "
                                   f"{fx.fy_label(f['date'])}" for f in _nf[:8])
                       + (f" and {len(_nf) - 8} more" if len(_nf) > 8 else "") + ".")
        if data_check.get("sec_newer") is not None:
            _notes += (f" The SEC already has {fx.fy_label(data_check['sec_newer'])}, which Yahoo hasn't added yet: "
                       "use 'See up to 10 years from the SEC filings' to include it.")
        show(f"<div class='note'>{_notes}</div>")

# ---------------------------------------------------------------------------
# Compare: the same audit for up to four rivals, side by side (Simply Wall St / GuruFocus-style peer view)
# ---------------------------------------------------------------------------

def _zone_cell(x: dict | None, fmt: str) -> str:
    if not x:
        return "<span class='muted'>n/a</span>"
    val = fmt.format(**x) if "{" in fmt else fmt
    return f"<span class='pill {x['zone']}'>{html.escape(val)}</span>"


@st.fragment
def compare_panel():
    on_key = f"cmp_on_{ticker}"
    if not ss.get(on_key):
        show(f"<div class='lead-in'>Line {html.escape(ticker)} up against its rivals: the same verdict, scores and "
             "valuation for each, side by side. Peers load only when you ask, so reports stay fast.</div>")
        if st.button("Compare with rivals", key=f"cmp_go_{ticker}", type="primary", icon=":material/compare_arrows:"):
            ss[on_key] = True
            st.rerun(scope="fragment")
        return
    sugg = industry_peers(mkt["industry_key"], ticker) if mkt.get("industry_key") else []
    sugg_help = "Suggestions are the biggest companies in the same Yahoo industry."
    if not sugg:
        _rv = last.get("revenue")
        sugg = sec_peers(ticker, sec_ua, round(float(_rv), -6) if pd.notna(_rv) else None)
        sugg_help = "Suggestions are listed companies with the same SEC industry code, closest in revenue first."
    names = dict(sugg)
    picked = st.multiselect(
        "Companies to compare (type any ticker)", [s for s, _ in sugg], default=[s for s, _ in sugg][:3],
        max_selections=4, accept_new_options=True, key=f"cmp_peers_{ticker}",
        format_func=lambda s: f"{s} · {names[s]}" if s in names else s,
        help=sugg_help)
    picked = [clean_ticker(p) for p in picked if clean_ticker(p) and clean_ticker(p) != ticker][:4]
    th = tuple(sorted(thresholds.items()))
    rows = [peer_summary(ticker, cfg["src_key"], sec_ua, years, capex_basis, th, fx.SCORE_VERSION)]
    with st.spinner("Auditing the rivals…"):
        futs = [_bg(peer_summary, p, cfg["src_key"], sec_ua, years, capex_basis, th, fx.SCORE_VERSION) for p in picked]
        for p, f in zip(picked, futs):
            try:  # a rival that hangs or fails shows as a row with the reason, never a broken tab
                r = f.result(timeout=60)
            except Exception as e:
                r = {"ticker": p, "error": str(e)[:160] or "timed out"}
            rows.append(r if isinstance(r, dict) else {"ticker": p, "error": str(r)[:160]})
    rows = rows[:1] + sorted(rows[1:], key=lambda r: -(r.get("score") if r.get("score") is not None else -1))
    head = ("<tr><th>Company</th><th>Score / 10</th><th>Verdict</th><th>Owner earnings / NI</th><th>Accruals</th>"
            "<th>Red / amber</th>"
            "<th>Beneish M</th><th>Altman Z</th><th>Piotroski F</th><th>Owner-earnings yield</th>"
            "<th>Price implies</th><th>Revenue growth</th></tr>")
    body = ""
    for r in rows:
        link = f"<a href='{APP_URL}/?ticker={r['ticker']}' target='_top'><b>{r['ticker']}</b></a>"
        if r.get("error"):
            body += (f"<tr><td>{link}</td><td colspan='11'><span class='muted'>Couldn't audit: "
                     f"{html.escape(r['error'][:90])}</span></td></tr>")
            continue
        here = " <span class='pill gray'>this report</span>" if r["ticker"] == ticker else ""

        def pct(v, signed=False, suffix=""):
            if v is None or pd.isna(v):
                return "n/a"
            return (f"{v:+.1%}" if signed else f"{v:.1%}" if abs(v) < 0.1 else f"{v:.0%}") + suffix
        name_txt = html.escape(str(r["name"]))[:40]
        body += (
            f"<tr><td>{link}{here}<br><span class='muted'>{name_txt} · {r['years']}</span></td>"
            + (f"<td class='num'><b>{r['score']:.1f}</b></td>" if r.get("score") is not None
               else "<td><span class='muted'>not rated</span></td>")
            + f"<td><span class='pill {r['level']}'>{html.escape(r['head'])}</span></td>"
            f"<td class='num'>{pct(r['oe_ni'])}</td><td class='num'>{pct(r['accruals'])}</td>"
            f"<td class='num'>{r['red']} / {r['amber']}</td>"
            f"<td>{_zone_cell(r['m'], '{score:.2f}')}</td><td>{_zone_cell(r['z'], '{score:.2f}')}</td>"
            f"<td>{_zone_cell(r['f'], '{score} / {out_of}')}</td>"
            f"<td class='num'>{pct(r['oe_yield'])}</td>"
            f"<td class='num'>{pct(r['implied'], True, ' a yr')}</td>"
            f"<td class='num'>{pct(r['rev_growth'], True, ' a yr')}</td></tr>")
    show(f"<div class='tblwrap'><table class='scoretbl cmp'><thead>{head}</thead><tbody>{body}</tbody></table></div>"
         "<div class='note'>Each company runs through the same tests and thresholds as this report; rivals are ranked "
         "by their score out of 10. 'Price implies' is "
         "the yearly owner-earnings growth today's price needs at a 9% required return (see the reverse DCF). "
         "Click a ticker to open its full audit.</div>")


_mark("scores tab")
with suppress(_SkipTab), _LazyTab(tab_p, 3):
    compare_panel()

# ---------------------------------------------------------------------------
# Module C: 10-K cross-examiner
# ---------------------------------------------------------------------------

filing_key, memo_key = f"filing_{ticker}", f"memo_{ticker}"
api_key, model = cfg["api_key"], cfg["model"]

_mark("compare tab")
with suppress(_SkipTab), _LazyTab(tab_c, 4):
    show(f"<div class='lead-in'>Pull the company's latest {form_hint} and cross-examine it against the numbers above: "
         "numbers vs narrative, hidden footnote risks, a moat verdict and a management candor score. <b>Free, no "
         "account or API key needed.</b> Works with US 10-Ks and the 20-F annual reports foreign companies file. Every "
         "quote is copied word for word from the filing.</div>")
    src = st.radio("Filing source", ["Auto-fetch from SEC EDGAR", "Upload annual report PDF", "Paste sections"],
                   horizontal=True, label_visibility="collapsed")

    if src == "Auto-fetch from SEC EDGAR":
        if st.button(f"Fetch and analyze {ticker}'s latest {form_hint}", type="primary", icon=":material/bolt:"):
            with st.spinner("Downloading from SEC EDGAR and reading the filing…"):
                try:
                    res = load_edgar(ticker, sec_ua, fx.PARSER_VERSION)
                    form = res.get("form", "10-K")
                    ss[filing_key] = {
                        "sections": split_sections(res["text"], fx.PARSER_VERSION, form),
                        "form": form,
                        "note": f"Form {form} for period ending {res['period']}, filed {res['filed']} ({res['url']})",
                    }
                    ss.pop(memo_key, None)
                except Exception as e:
                    st.error(f"EDGAR fetch failed: {e}")

    elif src == "Upload annual report PDF":
        up = st.file_uploader("Annual report PDF (10-K or 20-F)", type="pdf")
        if up is not None:
            with st.spinner("Reading PDF…"):
                text = load_pdf(up.getvalue())
            if len(text.strip()) < 2000:
                st.error("Almost no text came out of that PDF. It's probably a scan; "
                         "use Auto-fetch or paste the sections instead.")
            else:
                sec_auto = split_sections(text, fx.PARSER_VERSION, None)
                ss[filing_key] = {"sections": sec_auto, "note": f"Uploaded PDF: {up.name}",
                                  "form": "20-F" if re.search(r"form\s*20-F", text[:20000], re.I) else "10-K"}

    else:
        rf = st.text_area("Risk factors (10-K Item 1A, or 20-F Item 3.D)", height=180)
        md = st.text_area("Management's discussion (10-K Item 7, or 20-F Item 5)", height=180)
        fn = st.text_area("Optional: notes to the financial statements (leases, commitments, segments)", height=120)
        if st.button("Analyze pasted text", type="primary") and (rf.strip() or md.strip()):
            ss[filing_key] = {"sections": fx.sections_from_paste(rf, md, fn), "note": "Excerpts pasted by user"}
            ss.pop(memo_key, None)

    filing = ss.get(filing_key)
    if filing:
        sec = filing["sections"]
        f_form = filing.get("form", "10-K")
        md_lab, rf_lab = (("Item 5 (operating and financial review)", "Item 3.D (risk factors)") if f_form == "20-F"
                          else ("Item 7 (MD&A)", "Item 1A (risk factors)"))
        st.success(f"Loaded: {filing['note']}", icon=":material/check_circle:")
        if not sec["mdna"] and not sec["risk_factors"] and f_form == "20-F":
            st.warning("This 20-F is laid out as a full annual report with a cross-reference table, so the standard "
                       "Item 3 and Item 5 headings aren't there to split on. Paste the risk factors and the financial "
                       "review under **Paste sections** for a full read.")
        else:
            if not sec["mdna"]:
                st.warning(f"Couldn't locate {md_lab}. Some companies incorporate it by reference to a separate "
                           "annual report; paste it under **Paste sections** for a full read.")
            if not sec["risk_factors"]:
                st.warning(f"Couldn't locate {rf_lab}. Paste it under **Paste sections** if you need it.")

        free_memo = fa.analyze(company, ticker, m, flags, sec, filing["note"], cur, f_form)
        claude_memo = ss.get(memo_key, {}).get("text")
        with st.container(border=True, key="memo"):
            st.markdown(claude_memo or free_memo)
        ss["export_memo"] = {"ticker": ticker, "text": claude_memo or free_memo, "note": filing["note"]}

        with st.expander("What the analysis read"):
            s1, s2, s3 = st.columns(3)
            s1.metric("Risk factors", f"{len(sec['risk_factors']):,} chars")
            s2.metric("MD&A", f"{len(sec['mdna']):,} chars")
            s3.metric("Footnote snippets", f"{len(sec['footnotes']):,} chars")
            for k, lab in (("risk_factors", rf_lab), ("mdna", md_lab), ("footnotes", "Footnote snippets")):
                st.markdown(f"**{lab}**")
                st.text((sec[k][:1500] + " …") if sec[k] else "(empty)")

        with st.expander("Optional: have Claude write the memo instead (needs your own Anthropic API key)"):
            st.caption("The free analysis above uses transparent rules. Claude reads the same sections and writes a "
                       "narrative memo. Paste a key under **Settings** at the top of the page to enable it.")
            if st.button("Write the memo with Claude", disabled=not api_key):
                anthropic = _anthropic()
                system, user = fx.build_memo_prompt(ticker, company, m, flags, sec, filing["note"], cur)
                try:
                    with st.container(border=True):
                        memo = st.write_stream(stream_memo(api_key, model, system, user))
                    ss[memo_key] = {"text": memo, "note": filing["note"]}
                    st.rerun()
                except anthropic.AuthenticationError:
                    st.error("Anthropic rejected the API key.")
                except anthropic.NotFoundError:
                    st.error(f"Model `{model}` wasn't found. Check the model name under Settings.")
                except anthropic.APIError as e:
                    st.error(f"Claude API error: {e}")
            if claude_memo and st.button("Switch back to the free analysis"):
                ss.pop(memo_key, None)
                st.rerun()

# ---------------------------------------------------------------------------
# Module D: Export
# ---------------------------------------------------------------------------

with suppress(_SkipTab), _LazyTab(tab_d, 5):
    exp = ss.get("export_memo") or {}
    memo_state = exp if exp.get("ticker") == ticker else {}
    report = fx.build_report(ticker, company, m, flags, memo_state.get("text"), memo_state.get("note"),
                             cur, thresholds, data["source"], val, financial)
    report = report.replace("\n## 10-K cross-examination",
                            fx.scores_markdown(mscore, zscore, fscore, fflags)
                            + (f"\n**Data check:** {fx.data_check_summary(data_check, list(m.index))[1]}\n"
                               if data_check is not None else "")
                            + (f"\n**Score:** {qscore['score']:.1f} out of 10 ({qscore['band']}).\n" if qscore else "")
                            + (f"\n**Capital allocation:** {cap_alloc['line']}\n" if cap_alloc else "")
                            + (f"\n**Latest 12 months (to {ttm['end']:%-d %b %Y}, from the 10-Qs):** owner earnings "
                               f"{fx.fmt_money(ttm['owner_earnings'], cur)} ({fx.fmt_x(ttm['oe_to_ni'])} net income), "
                               f"free cash flow {fx.fmt_money(ttm['fcf'], cur)}.\n" if ttm else "")
                            + "\n## 10-K cross-examination", 1)
    with st.container(horizontal=True, gap="small"):
        st.download_button("One-page summary (.pdf)", _pdf_bytes, file_name=f"{ticker}_forensic_summary.pdf",
                           mime="application/pdf", type="primary", icon=":material/picture_as_pdf:",
                           key="pdf_dl_export", on_click="ignore")
        # Every file here is handed over when its button is clicked. With the contents passed directly,
        # the browser fetched all of them (about half a megabyte, mostly the two score pictures) on every report
        # visit, and each click reran the whole report
        st.download_button("Download report (.md)", lambda r=report: r, file_name=f"{ticker}_forensic_audit.md",
                           mime="text/markdown", icon=":material/download:", on_click="ignore")
        st.download_button("Download (.txt)", lambda r=report: r, file_name=f"{ticker}_forensic_audit.txt",
                           mime="text/plain", icon=":material/description:", on_click="ignore")
        st.download_button("Numbers for Excel (.csv)", lambda m_=m, c_=currency: fx.metrics_csv(m_, c_),
                           file_name=f"{ticker}_owner_earnings_{fy[0]}-{fy[-1]}.csv", mime="text/csv",
                           icon=":material/table_view:", on_click="ignore")
        if card_png or _card_args:  # drawn in the Scores tab, or here on click if that tab wasn't opened
            st.download_button("Score card (.png)",
                               (lambda b=card_png: b) if card_png else (lambda a=_card_args: _card_or_empty(a)),
                               file_name=f"{ticker}_score_card.png",
                               mime="image/png", icon=":material/image:", key="card_dl_export", on_click="ignore")
        if story_png:
            st.download_button("Story card (.png)", lambda b=story_png: b, file_name=f"{ticker}_score_story.png",
                               mime="image/png", icon=":material/smartphone:", key="story_dl_export",
                               on_click="ignore")
    if not memo_state:
        show(f"<div class='note'>Run the {form_hint} analysis first if you want the filing review in the export.</div>")
    with st.container(border=True, key="report"):
        st.markdown(report)

_mark("10-K + export tabs")
_jump.markdown(ui.jump_links(_SECS), unsafe_allow_html=True)
_zone_word = {"green": "Safe zone", "amber": "Grey zone", "red": "Danger zone"}
_last = m.iloc[-1]
def _pdf_fin_numbers() -> list:
    out = [("Revenue, latest year", fx.fmt_money(_last.get("revenue"), cur)),
           ("Net income, latest year", fx.fmt_money(_last.get("net_income"), cur))]
    for lbl, ser, fmt in _fv["rows"]:
        s_ = ser.dropna()
        if not len(s_):
            continue
        v_ = float(s_.iloc[-1])
        out.append((f"{lbl}, {fx.fy_label(s_.index[-1])}",
                    f"{v_:.1%}" if fmt == "pct" else f"{fx.currency_prefix(currency)}{v_:,.2f}"
                    if fmt == "per_share" else fx.fmt_money(v_, cur)))
    if mkt.get("treasury_10y"):
        out.append(("10-year Treasury", f"{mkt['treasury_10y']:.1%}"))
    return [(a, b) for a, b in out if b and b not in ("n/a", "–")]


_pdf.update({
    "company": company, "ticker": ticker, "years": f"{fy[0]}–{fy[-1]}" if fy else "", "currency": currency,
    "source": data.get("source"), "url": f"{APP_URL}/?ticker={ticker}",
    "price": (f"{fx.currency_prefix(price_ccy)}{mkt['price']:,.2f}" if mkt.get("price") else None),
    "mcap": fx.fmt_money(mkt["market_cap"], fx.currency_prefix(price_ccy)) if mkt.get("market_cap") else None,
    "sector": " · ".join(x for x in (sector, industry) if x) or None,
    "rank": _rank_verdict if qscore else None,
    "score": (qscore or {}).get("score") if qscore else (_fscore or {}).get("score"),
    "band": (qscore or _fscore or {}).get("band"),
    "score_label": ((qscore or {}).get("band") if qscore else f"{_kind} score" if _fscore else None),
    "level": v_level, "head": v_head, "sub": v_sub,
    "checks": (f"{n_pass} of {len(flags)} checks pass" if not financial else
               f"{sum(lv == 'green' for lv, _, _ in _fv['checks'])} of {len(_fv['checks'])} checks pass"
               if _fv and _fv.get("checks") else None),
    "data_check": (fx.data_check_summary(data_check, list(m.index))[1].split(".")[0]
                   if data_check is not None else None),
    "flags": ([(f.level, f.title, f.detail) for f in flags] if not financial else
              [(lv, t_, d_) for lv, t_, d_ in (_fv or {}).get("checks", [])]),
    "financial": _kind if financial else None,
    "numbers": _pdf_fin_numbers() if financial and _fv and _fv.get("rows") else [(lab, val_) for lab, val_ in (
        ("Revenue, latest year", fx.fmt_money(_last.get("revenue"), cur)),
        ("Net income, latest year", fx.fmt_money(_last.get("net_income"), cur)),
        ("Owner earnings, latest year", None if financial else fx.fmt_money(_last.get("owner_earnings"), cur)),
        ("Owner earnings ÷ net income, all years", None if financial or cum_ratio is None or pd.isna(cum_ratio)
         else f"{cum_ratio:.0%}"),
        ("Operating cash flow, latest year", fx.fmt_money(_last.get("ocf"), cur)),
        ("Free cash flow, latest year", fx.fmt_money(_last.get("fcf"), cur)),
        ("Accruals ratio, latest year", None if pd.isna(_last.get("accruals_ratio", float("nan")))
         else f"{_last['accruals_ratio']:.1%}"),
        ("CapEx ÷ operating cash flow", None if not _last.get("ocf") or pd.isna(_last.get("capex", float("nan")))
         or _last["ocf"] <= 0 else f"{_last['capex'] / _last['ocf']:.0%}"),
        ("Stock comp ÷ revenue", None if not _last.get("revenue") or pd.isna(_last.get("sbc", float("nan")))
         else f"{_last['sbc'] / _last['revenue']:.1%}"),
        ("Owner-earnings yield", f"{val['oe_yield']:.1%}" if val and pd.notna(val.get("oe_yield")) else None),
        ("Price ÷ owner earnings", f"{val['p_oe']:.1f}x" if val and pd.notna(val.get("p_oe")) else None),
        ("10-year Treasury", f"{mkt['treasury_10y']:.1%}" if mkt.get("treasury_10y") else None),
    ) if val_ and val_ not in ("n/a", "–")],
    "classic": [] if financial else [
        ("Beneish M-Score", f"{mscore['score']:.2f}" if mscore else None,
         f"{_zone_word.get(mscore['zone'], '')}: was profit dressed up?" if mscore else ""),
        ("Altman Z-Score", f"{zscore['score']:.1f}" if zscore else None,
         f"{_zone_word.get(zscore['zone'], '')}: how close to distress?" if zscore else ""),
        ("Piotroski F-Score", f"{fscore['score']} / {fscore['out_of']}" if fscore else None,
         f"{_zone_word.get(fscore['zone'], '')}: is the business getting stronger?" if fscore else "")],
    "yoy": fx.yoy_changes(m, financial=financial),
    "cur_sym": cur,
    "bars": [] if financial else [
        (fx.fy_label(i_), float(r_["net_income"]) if pd.notna(r_["net_income"]) else None,
         float(r_["owner_earnings"]) if pd.notna(r_["owner_earnings"]) else None) for i_, r_ in m.iterrows()],
    "ttm": (f"Latest 12 months (to {ttm['end']:%-d %b %Y}, from the 10-Qs): owner earnings "
            f"{fx.fmt_money(ttm['owner_earnings'], cur)} ({fx.fmt_x(ttm['oe_to_ni'])} net income), free cash flow "
            f"{fx.fmt_money(ttm['fcf'], cur)}." if ttm else None),
})
show(ui.how_it_works() + ui.methodology() + ui.footer())
send_search_list()
if st.query_params.get("timing"):
    _prev = 0.0
    st.caption("Server timing: " + " · ".join(f"{k} {v - _prev:.2f}s" for (k, v), _prev in
                                              zip(_MARKS, [0.0] + [v for _, v in _MARKS[:-1]]))
               + f" · total {time.perf_counter() - _T0:.2f}s")
    _st_sec = fx.SEC_TIMING.get(ticker.upper()) if ticker else None
    if _st_sec:  # where the SEC part went, when this server loaded the company's filings since it started
        st.caption(f"SEC load: lookup {_st_sec['lookup']:.2f}s · download {_st_sec['download']:.2f}s "
                   f"({_st_sec['mb']:.1f} MB) · JSON {_st_sec['json']:.2f}s · statements {_st_sec['build']:.2f}s")
