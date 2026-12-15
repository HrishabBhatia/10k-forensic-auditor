"""
10-K Forensic & Owner Earnings Auditor (Streamlit front end).

Run locally:  streamlit run app.py
"""
from __future__ import annotations

import html
import re
import time

import anthropic
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

import filing_analyzer as fa
import forensics as fx

st.set_page_config(page_title="10-K Forensic & Owner Earnings Auditor", page_icon="🔎", layout="wide",
                   menu_items={"About": "Tests whether a company's profits are backed by real cash. "
                                        "Educational research tool, not investment advice."})

APP_URL = "https://10k-forensic-auditor.streamlit.app"


def secret(key: str, default: str = "") -> str:
    try:
        return st.secrets.get(key, default)
    except Exception:  # no secrets file locally
        return default


DEFAULT_MODEL = secret("CLAUDE_MODEL", "claude-sonnet-5-5")
QUICK_PICKS = ["NVDA", "COST", "AAPL", "MSFT", "KO", "AMZN"]
# Colour is never the only signal: every badge, bar and verdict also carries text or an icon.
C = {
    "ni": "#8C9BB0", "oe": "#3DDC97", "oe2": "#1F8A5B", "ocf": "#5AA9E6", "ar": "#FFB547", "inv": "#C792EA",
    "red": "#FF6B6B", "amber": "#FFB547", "green": "#3DDC97",
}
HELP = {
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

st.markdown(
    """
<style>
.block-container {padding-top: 2.2rem;}
.hero-kicker {font-size:.78rem;letter-spacing:.14em;text-transform:uppercase;color:#3DDC97;font-weight:700;}
.verdict {border-radius:12px;padding:16px 20px;margin:8px 0 12px;display:flex;gap:16px;align-items:center;
          border:1px solid rgba(255,255,255,.1);}
.verdict-green {background:linear-gradient(90deg,rgba(61,220,151,.16),rgba(61,220,151,.03));}
.verdict-amber {background:linear-gradient(90deg,rgba(255,181,71,.16),rgba(255,181,71,.03));}
.verdict-red   {background:linear-gradient(90deg,rgba(255,107,107,.18),rgba(255,107,107,.03));}
.verdict-gray  {background:linear-gradient(90deg,rgba(140,155,176,.18),rgba(140,155,176,.03));}
.verdict-gray .verdict-icon {background:#8C9BB0;}
.verdict-icon {width:34px;height:34px;border-radius:50%;flex:none;display:flex;align-items:center;justify-content:center;
               font-weight:900;font-size:1.05rem;color:#0E1117;}
.verdict-green .verdict-icon {background:#3DDC97;} .verdict-amber .verdict-icon {background:#FFB547;}
.verdict-red .verdict-icon {background:#FF6B6B;animation:pulse 1.4s ease-in-out infinite;}
.verdict-head {font-size:1.2rem;font-weight:700;}
.verdict-sub {font-size:.95rem;opacity:.85;}
.plain {font-size:1.02rem;line-height:1.6;padding:14px 18px;border-radius:10px;background:rgba(255,255,255,.04);
        border:1px solid rgba(255,255,255,.08);margin-bottom:16px;}
.plain b {color:#E6EDF3;}
.flag {border-radius:10px;padding:14px 16px;margin-bottom:12px;border:1px solid rgba(255,255,255,.08);border-left:6px solid;}
.flag-red   {border-left-color:#FF6B6B;background:rgba(255,107,107,.08);}
.flag-amber {border-left-color:#FFB547;background:rgba(255,181,71,.07);}
.flag-green {border-left-color:#3DDC97;background:rgba(61,220,151,.06);}
.flag-check {font-size:.74rem;text-transform:uppercase;letter-spacing:.07em;opacity:.75;}
.flag-title {font-weight:650;font-size:1.04rem;margin:6px 0 4px;}
.flag-detail{font-size:.92rem;opacity:.9;line-height:1.5;}
.pill {display:inline-block;font-size:.7rem;font-weight:800;letter-spacing:.08em;padding:2px 9px;border-radius:999px;margin-right:8px;color:#0E1117;}
.flag-red .pill   {background:#FF6B6B;animation:pulse 1.4s ease-in-out infinite;}
.flag-amber .pill {background:#FFB547;}
.flag-green .pill {background:#3DDC97;}
.src {font-size:.74rem;padding:2px 9px;border-radius:999px;border:1px solid rgba(255,255,255,.22);opacity:.9;}
@keyframes pulse {0%,100%{box-shadow:0 0 0 0 rgba(255,107,107,.7);}50%{box-shadow:0 0 0 7px rgba(255,107,107,0);}}
@media (prefers-reduced-motion: reduce) {.flag-red .pill, .verdict-red .verdict-icon {animation:none;}}
</style>
""",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Data loaders (cached)
# ---------------------------------------------------------------------------

def _yahoo_statements(ticker: str):
    """Yahoo rate-limits shared cloud IPs in bursts, so retry with backoff."""
    last_err: Exception = ValueError("no data")
    for wait in (0, 2, 5):
        if wait:
            time.sleep(wait)
        try:
            t = yf.Ticker(ticker)
            inc, bal, cf = t.income_stmt, t.balance_sheet, t.cashflow
            if any(df is not None and not df.empty for df in (inc, bal, cf)):
                return inc, bal, cf
            raise LookupError("Yahoo has no financial statements for this ticker")
        except LookupError:
            raise
        except Exception as e:  # YFRateLimitError, network errors: worth a retry
            last_err = e
    raise last_err


@st.cache_data(ttl=3600, show_spinner=False)
def load_financials(ticker: str, source: str, ua: str) -> dict:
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
        inc, bal, cf, name = fx.sec_statements(ticker, ua)
        return {"inc": inc, "bal": bal, "cf": cf, "name": name.title() if name.isupper() else name,
                "source": "SEC EDGAR XBRL (as filed in 10-Ks)"}
    except Exception as e:
        errors.append(f"SEC EDGAR: {e}")
        raise RuntimeError(" · ".join(errors)) from e


@st.cache_data(ttl=900, show_spinner=False)
def load_market(ticker: str) -> dict:
    out: dict = {}
    try:
        fi = yf.Ticker(ticker).fast_info
        out.update(price=fi.last_price, market_cap=fi.market_cap, price_currency=fi.currency)
    except Exception:
        pass
    try:
        info = yf.Ticker(ticker).get_info()
        out.update(name=info.get("longName") or info.get("shortName"), sector=info.get("sector"),
                   industry=info.get("industry"), fin_currency=info.get("financialCurrency"))
    except Exception:
        pass
    if not out.get("name"):
        try:
            meta = yf.Ticker(ticker).get_history_metadata()
            out["name"] = meta.get("longName") or meta.get("shortName")
        except Exception:
            pass
    try:
        out["treasury_10y"] = yf.Ticker("^TNX").fast_info.last_price / 100
    except Exception:
        pass
    pc, fc = out.get("price_currency"), out.get("fin_currency")
    if pc and fc and pc != fc:
        try:
            out["fx_to_fin"] = yf.Ticker(f"{pc}{fc}=X").fast_info.last_price
        except Exception:
            pass
    return out


@st.cache_data(ttl=86400, show_spinner=False)
def instrument_type(ticker: str) -> str | None:
    try:
        return yf.Ticker(ticker).get_history_metadata().get("instrumentType")
    except Exception:
        return None


@st.cache_data(ttl=86400, show_spinner=False)
def annual_form(ticker: str, ua: str) -> str | None:
    return fx.sec_annual_form(ticker, ua)


@st.cache_data(ttl=86400, show_spinner=False)
def search_company(query: str) -> list[tuple[str, str]]:
    """Company-name search, so people can type 'costco' instead of knowing COST."""
    try:
        quotes = yf.Search(query, max_results=8).quotes
        return [(q["symbol"], q.get("longname") or q.get("shortname") or q["symbol"])
                for q in quotes if q.get("quoteType") == "EQUITY" and "." not in q["symbol"]][:4]
    except Exception:
        return []


@st.cache_data(ttl=86400, show_spinner=False)
def load_edgar(ticker: str, ua: str) -> dict:
    return fx.edgar_latest_10k(ticker, ua)


@st.cache_data(show_spinner=False)
def load_pdf(data: bytes) -> str:
    return fx.pdf_to_text(data)


@st.cache_data(show_spinner=False)
def split_sections(text: str, parser_version: str = fx.PARSER_VERSION) -> dict:
    return fx.extract_sections(text)


def stream_memo(api_key: str, model: str, system: str, user: str):
    client = anthropic.Anthropic(api_key=api_key)
    with client.messages.stream(
        model=model, max_tokens=4000, system=system,
        messages=[{"role": "user", "content": user}],
    ) as s:
        yield from s.text_stream


def looks_like_ticker(q: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z]{1,5}([.\-][A-Za-z]{1,2})?", q.strip()))


# ---------------------------------------------------------------------------
# Chart helpers
# ---------------------------------------------------------------------------

def scale_for(values) -> tuple[float, str]:
    mx = max((abs(v) for v in values if v == v), default=0)
    return (1e9, "bn") if mx >= 1e9 else (1e6, "m")


def style(fig: go.Figure, title: str, ytitle: str = "", pct: bool = False, h: int = 400) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0, font=dict(size=16)),
        template="plotly_dark", height=h, font=dict(size=13),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=10, r=10, t=50, b=10),
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0),
        hovermode="x unified",
    )
    fig.update_yaxes(title=ytitle, gridcolor="rgba(255,255,255,.07)", zerolinecolor="rgba(255,255,255,.3)",
                     tickformat=".0%" if pct else None)
    fig.update_xaxes(showgrid=False, type="category")
    return fig


def badge(f: fx.Flag) -> str:
    label = {"red": "✕ RED FLAG", "amber": "! WATCH", "green": "✓ PASS"}[f.level]
    return (
        f'<div class="flag flag-{f.level}" role="note"><div class="flag-check"><span class="pill">{label}</span>'
        f"{html.escape(f.check)}</div><div class='flag-title'>{html.escape(f.title)}</div>"
        f"<div class='flag-detail'>{html.escape(f.detail)}</div></div>"
    )


def set_ticker(t: str):
    st.session_state["ticker"] = t


# ---------------------------------------------------------------------------
# State: ?ticker=NVDA in the URL makes every audit shareable
# ---------------------------------------------------------------------------

if "ticker" not in st.session_state:
    qp = st.query_params.get("ticker", "COST")
    st.session_state["ticker"] = re.sub(r"[^A-Za-z.\-]", "", qp).upper()[:10] or "COST"

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.header("🔎 Audit setup")
    with st.form("ticker_form"):
        t_in = st.text_input("Ticker or company name", value=st.session_state["ticker"],
                             placeholder="e.g. NVDA or costco").strip()
        if st.form_submit_button("Run audit", type="primary") and t_in:
            if looks_like_ticker(t_in):
                st.session_state["ticker"] = t_in.upper()
                st.session_state.pop("search_q", None)
            else:
                st.session_state["search_q"] = t_in
    q = st.session_state.get("search_q")
    if q:
        hits = search_company(q)
        if hits:
            st.caption(f"Matches for “{q}”:")
            for sym, name in hits:
                st.button(f"{sym} · {name}", key=f"hit_{sym}", on_click=set_ticker, args=(sym,))
        else:
            st.warning(f"No US-listed company found for “{q}”. Try the ticker symbol.")

    st.caption("Quick picks")
    qcols = st.columns(3)
    for i, qp_ in enumerate(QUICK_PICKS):
        qcols[i % 3].button(qp_, key=f"q_{qp_}", on_click=set_ticker, args=(qp_,))

    source = st.radio(
        "Financial data source", ["Auto", "Yahoo Finance", "SEC EDGAR XBRL"],
        help="Auto tries live Yahoo Finance first and falls back to the SEC's XBRL data (the numbers exactly "
             "as filed in each 10-K). SEC data goes back about 15 years.",
    )
    years = st.slider("Years of history", 3, 10, 4,
                      help="Yahoo provides 4 fiscal years. Pick SEC EDGAR XBRL for up to 10.")
    basis_label = st.radio(
        "CapEx in owner earnings",
        ["Total CapEx (conservative)", "Maintenance CapEx (Greenwald estimate)"],
        help="Buffett subtracts only the CapEx needed to stay in place. Companies don't disclose it, so the "
             "default subtracts all CapEx. The Greenwald option strips out growth CapEx "
             "(PP&E-to-sales × the increase in sales), which is fairer to fast-growing companies.",
    )
    capex_basis = "maintenance" if basis_label.startswith("Maintenance") else "total"

    with st.expander("Red-flag thresholds"):
        accrual_limit = st.slider("Accruals ratio warning (%)", 1, 20, 5) / 100
        bloat_margin = st.slider("Receivables / inventory growth above revenue (pts)", 1, 25, 5) / 100
        materiality = st.slider("…only if the excess build is at least (% of revenue)", 0.1, 3.0, 0.5, 0.1) / 100
        capex_limit = st.slider("CapEx / operating cash flow red line (%)", 30, 100, 80) / 100

    owner_key, owner_ua = secret("ANTHROPIC_API_KEY"), secret("SEC_USER_AGENT")
    with st.expander("Claude & SEC settings"):
        api_key = st.text_input("Anthropic API key (optional)", type="password",
                                help="Optional. The 10-K analysis is free without it; a key lets Claude write the "
                                     "memo instead. Used for this session only, never stored.") \
            or owner_key
        if owner_key:
            st.caption("✓ The app owner's Claude key is active.")
        ua_in = st.text_input("SEC contact (name + email)", value="",
                              help="The SEC requires a contact email on every request.")
        if owner_ua:
            st.caption("✓ SEC contact provided by the app owner.")
        model = st.text_input("Claude model", value=DEFAULT_MODEL)
    sec_ua = ua_in.strip() or owner_ua

    st.divider()
    st.caption("Data: Yahoo Finance & SEC EDGAR · Analysis: Claude\n\nEducational research tool. Not investment advice.")

thresholds = dict(accrual_limit=accrual_limit, bloat_margin=bloat_margin, capex_limit=capex_limit,
                  materiality=materiality)
ticker = st.session_state["ticker"]
src_key = {"Auto": "Auto", "Yahoo Finance": "Yahoo Finance", "SEC EDGAR XBRL": "SEC"}[source]

# ---------------------------------------------------------------------------
# Header + data
# ---------------------------------------------------------------------------

st.markdown('<div class="hero-kicker">Buy-side forensic toolkit</div>', unsafe_allow_html=True)
st.title("10-K Forensic & Owner Earnings Auditor")
st.caption("Is this company generating real cash for shareholders, or do its GAAP earnings and 10-K "
           "footnotes hide rising capital needs and business risk?")

with st.expander("👋 New here? How to read this page in 30 seconds"):
    st.markdown(
        "1. **Pick a company** in the sidebar: type a ticker (NVDA) or a name (costco), or tap a quick pick.\n"
        "2. **Read the verdict and the plain-English summary.** Green means reported profit is backed by real "
        "cash; amber means mixed signals; red means several tests say profit is running ahead of cash.\n"
        "3. **Check the valuation row.** Owner-earnings yield is what the business earns for you at today's "
        "price. Compare it with the 10-year Treasury.\n"
        "4. **Dig in with the tabs:** A shows the profit-to-cash bridge, B explains every red flag, C "
        "cross-examines the company's latest 10-K for free, D exports a one-page memo.\n\n"
        "Hover the **?** next to any number for a definition."
    )

load_error = None
with st.spinner(f"Pulling annual statements for {ticker}…"):
    try:
        data = load_financials(ticker, src_key, sec_ua)
        m = fx.audit(data["inc"], data["bal"], data["cf"], years=years, capex_basis=capex_basis)
        mkt = load_market(ticker)
    except Exception as e:
        load_error = e

if load_error is not None:
    kind = instrument_type(ticker)
    if kind in ("ETF", "MUTUALFUND", "INDEX", "CRYPTOCURRENCY", "CURRENCY", "FUTURE"):
        label = {"ETF": "an ETF", "MUTUALFUND": "a mutual fund", "INDEX": "an index",
                 "CRYPTOCURRENCY": "a cryptocurrency", "CURRENCY": "a currency", "FUTURE": "a futures contract"}[kind]
        st.warning(f"**{ticker} is {label}, not a company.** This tool audits a single company's financial "
                   "statements and 10-K. Try one of its biggest holdings instead.")
    else:
        st.error(f"Couldn't build the financials for **{ticker}**.")
        hits = search_company(ticker)
        if hits and hits[0][0] != ticker:
            st.markdown("Did you mean:")
            cols = st.columns(len(hits))
            for c, (sym, name) in zip(cols, hits):
                c.button(f"{sym} · {name}", key=f"dym_{sym}", on_click=set_ticker, args=(sym,))
        st.info("This tool needs a US-listed company with at least three years of annual reports. If Yahoo is "
                "rate-limiting, switch the data source to **SEC EDGAR XBRL** in the sidebar.")
    with st.expander("Technical details"):
        st.code(str(load_error)[:800])
    st.stop()

st.query_params["ticker"] = ticker
currency, ccy_verified = mkt.get("fin_currency"), True
if not currency:
    form = annual_form(ticker, sec_ua)
    currency = "USD" if form == "10-K" else (mkt.get("price_currency") or "USD")
    ccy_verified = form == "10-K"
cur = fx.currency_prefix(currency)
company = mkt.get("name") or data.get("name") or ticker
fy = fx.fy_labels(m)
flags = fx.detect_flags(m, **thresholds)
last = m.iloc[-1]
cum_ratio = fx.cumulative_oe_ratio(m)
n_red = sum(f.level == "red" for f in flags)
n_amber = sum(f.level == "amber" for f in flags)
price_ccy = mkt.get("price_currency") or "USD"
mcap_fin = None
if mkt.get("market_cap") and ccy_verified:
    mcap_fin = mkt["market_cap"] if price_ccy == currency else (
        mkt["market_cap"] * mkt["fx_to_fin"] if mkt.get("fx_to_fin") else None)
financial = fx.is_financial(m, mkt.get("sector"), mkt.get("industry"))
val = {} if financial else fx.valuation(m, mcap_fin, mkt.get("treasury_10y"))

st.subheader(f"{company} ({ticker})")
meta = " · ".join(x for x in (mkt.get("sector"), mkt.get("industry")) if x)
basis_note = "maintenance CapEx (Greenwald)" if capex_basis == "maintenance" else "total CapEx"
st.markdown(
    f"{html.escape(meta) + ' · ' if meta else ''}Fiscal years {fy[0]}–{fy[-1]} · {currency} · {basis_note} · "
    f"<span class='src'>Source: {html.escape(data['source'])}</span>",
    unsafe_allow_html=True,
)
if years > len(m):
    st.caption(f"Only {len(m)} fiscal years available from this source. "
               "Switch to SEC EDGAR XBRL in the sidebar for a longer record.")
if capex_basis == "maintenance" and not m.attrs.get("has_ppe"):
    st.caption("No PP&E data for this company, so maintenance CapEx falls back to total CapEx.")

if financial:
    v_level, v_head, v_sub = ("gray", "Not a fit for this framework",
                              "Banks, insurers, brokers and REITs earn money on their balance sheet, so operating cash "
                              "flow, CapEx and working capital don't mean what they mean elsewhere. Treat the flags "
                              "below as noise, not warnings.")
else:
    v_level, v_head, v_sub = fx.verdict(flags, m)
v_icon = {"green": "✓", "amber": "!", "red": "✕", "gray": "i"}[v_level]
st.markdown(
    f"<div class='verdict verdict-{v_level}' role='status'><div class='verdict-icon' aria-hidden='true'>{v_icon}</div>"
    f"<div><div class='verdict-head'>Verdict: {v_head}</div><div class='verdict-sub'>{v_sub}</div></div></div>",
    unsafe_allow_html=True,
)
if not financial:
    st.markdown(f"<div class='plain'><b>In plain English.</b> "
                f"{html.escape(fx.plain_english(m, flags, company, val, cur))}</div>", unsafe_allow_html=True)
if not ccy_verified:
    st.caption(f"⚠ Couldn't confirm the reporting currency, so figures are assumed to be in {currency} and the "
               "valuation row is hidden.")

k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Owner earnings {fy[-1]}", fx.fmt_money(last["owner_earnings"], cur),
          f"{fx.fmt_x(last['oe_to_ni'])} net income", delta_color="off", help=HELP["oe"])
k2.metric(f"Owner earnings / NI ({len(m)} yrs)", fx.fmt_pct(cum_ratio), help=HELP["oe_ni"])
k3.metric(f"Accruals ratio {fy[-1]}", fx.fmt_pct(last["accruals_ratio"]),
          "above limit" if last["accruals_ratio"] > accrual_limit else "within limit",
          delta_color="inverse" if last["accruals_ratio"] > accrual_limit else "off", help=HELP["acc"])
k4.metric("Red / amber flags", f"{n_red} / {n_amber}",
          f"{len(flags) - n_red - n_amber} checks pass", delta_color="off", help=HELP["flags"])

if val:
    v1, v2, v3, v4 = st.columns(4)
    v1.metric("Share price", f"{fx.currency_prefix(price_ccy)}{mkt['price']:,.2f}" if mkt.get("price") else "n/a",
              help=HELP["price"])
    v2.metric("Market cap", fx.fmt_money(val["market_cap"], cur), help=HELP["mcap"])
    v3.metric(
        "Owner-earnings yield", fx.fmt_pct(val["oe_yield"]),
        (f"{val['spread'] * 100:+.1f} pts vs 10-yr Treasury ({fx.fmt_pct(val['treasury_10y'])})"
         if val.get("treasury_10y") else None),
        delta_color="normal", help=HELP["yield"],
    )
    v4.metric("Price / owner earnings", "n/a" if pd.isna(val["p_oe"]) else f"{val['p_oe']:.1f}x",
              f"FCF yield {fx.fmt_pct(val['fcf_yield'])}", delta_color="off", help=HELP["poe"])
if val and price_ccy != currency:
    st.caption(f"Market cap converted from {price_ccy} to {currency} at today's exchange rate so it lines up with the "
               "financial statements.")

st.caption(f"🔗 Share this audit: {APP_URL}/?ticker={ticker}")

tab_a, tab_b, tab_c, tab_d = st.tabs(
    ["A · Owner Earnings", "B · Red-Flag Dashboard", "C · 10-K Cross-Examiner", "D · Export Memo"]
)

# ---------------------------------------------------------------------------
# Module A: Owner earnings
# ---------------------------------------------------------------------------

with tab_a:
    st.latex(r"\text{Owner Earnings} = \text{Net Income} + \text{D\&A} - \text{CapEx} - \Delta\text{Working Capital}")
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
                        line=dict(color=C["ocf"], width=2, dash="dot"), hovertemplate="%{y:,.2f}" + unit)
        fig.update_layout(barmode="group", bargap=0.2)
        top = max([v for v in list(m["net_income"] / div) + list(m["owner_earnings_maint"] / div) +
                   list(m["ocf"] / div) if v == v] + [0])
        low = min([v for v in list(m["owner_earnings_total"] / div) if v == v] + [0])
        fig.update_yaxes(range=[low * 1.15, top * 1.12])
        st.plotly_chart(style(fig, "Reported profit vs cash owners could actually take out", ytitle), width="stretch")
    with right:
        steps = [last["net_income"], last["da"], -last["capex_used"], -last["wc_investment"]]
        steps = [0 if v != v else v for v in steps]
        wf = go.Figure(go.Waterfall(
            x=["Net income", "+ D&A", "− CapEx", "− ΔWC", "= Owner<br>earnings"],
            measure=["absolute", "relative", "relative", "relative", "total"],
            y=[v / div for v in steps] + [0],
            text=[fx.fmt_money(v, cur) for v in steps] + [fx.fmt_money(sum(steps), cur)],
            textposition="outside",
            increasing=dict(marker_color=C["oe"]), decreasing=dict(marker_color=C["red"]),
            totals=dict(marker_color=C["ocf"]), connector=dict(line=dict(color="rgba(255,255,255,.3)")),
        ))
        wf_fig = style(wf, f"{fy[-1]} bridge: GAAP profit → owner earnings", ytitle)
        wf_fig.update_xaxes(tickangle=0)
        st.plotly_chart(wf_fig, width="stretch")

    a_rows = [r for r in fx.TABLE_ROWS if r[1] in
              ("net_income", "da", "capex_used", "wc_investment", "owner_earnings", "ocf", "fcf", "sbc",
               "fcf_after_sbc", "oe_to_ni")]
    st.dataframe(fx.metrics_table(m, cur, a_rows), width="stretch")
    st.caption("Stock-based compensation is already deducted in net income, so owner earnings account for it. "
               "Operating cash flow adds it back, which is why 'FCF after stock comp' is the fairer cash figure "
               "for tech companies.")

# ---------------------------------------------------------------------------
# Module B: Red flags
# ---------------------------------------------------------------------------

with tab_b:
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
        st.plotly_chart(style(fig, "Accruals ratio: (NI − OCF) / avg. total assets", pct=True, h=360), width="stretch")
    with c2:
        ci = m["capex_intensity"]
        fig = go.Figure(go.Scatter(x=fy, y=ci, mode="lines+markers+text", text=[fx.fmt_pct(v) for v in ci],
                                   textposition="top center", line=dict(color=C["ocf"], width=3),
                                   hovertemplate="%{y:.1%}", name="CapEx / OCF"))
        fig.add_hline(y=0.5, line_dash="dot", line_color=C["amber"], annotation_text="50%")
        fig.add_hline(y=capex_limit, line_dash="dash", line_color=C["red"], annotation_text=f"{capex_limit:.0%}")
        fig.update_yaxes(rangemode="tozero")
        st.plotly_chart(style(fig, "CapEx intensity: share of operating cash flow reinvested", pct=True, h=360),
                        width="stretch")

    fig = go.Figure()
    for col, name, color in (("rev_growth", "Revenue", C["ni"]), ("ar_growth", "Receivables", C["ar"]),
                             ("inv_growth", "Inventory", C["inv"])):
        if m[col].notna().any():
            fig.add_bar(name=name, x=fy, y=m[col], marker_color=color, hovertemplate="%{y:+.1%}",
                        text=[fx.fmt_pct(v, signed=True) for v in m[col]], textposition="outside")
    fig.update_layout(barmode="group")
    st.plotly_chart(style(fig, "Working-capital bloat: are receivables or inventory outrunning sales?",
                          pct=True, h=380), width="stretch")

    with st.expander("Full metrics table (screen-reader friendly view of every chart)"):
        st.dataframe(fx.metrics_table(m, cur), width="stretch")

# ---------------------------------------------------------------------------
# Module C: 10-K cross-examiner
# ---------------------------------------------------------------------------

filing_key, memo_key = f"filing_{ticker}", f"memo_{ticker}"

with tab_c:
    st.markdown("Pull the company's latest 10-K and cross-examine it against the numbers above: numbers vs "
                "narrative, hidden footnote risks, a moat verdict and a management candor score. **Free, no "
                "account or API key needed.** Every quote is copied word for word from the filing.")
    src = st.radio("10-K source", ["Auto-fetch from SEC EDGAR", "Upload 10-K PDF", "Paste sections"],
                   horizontal=True)

    if src == "Auto-fetch from SEC EDGAR":
        if st.button(f"Fetch and analyze {ticker}'s latest 10-K", type="primary"):
            with st.spinner("Downloading from SEC EDGAR and reading the filing…"):
                try:
                    res = load_edgar(ticker, sec_ua)
                    st.session_state[filing_key] = {
                        "sections": split_sections(res["text"], fx.PARSER_VERSION),
                        "note": f"Form 10-K for period ending {res['period']}, filed {res['filed']} ({res['url']})",
                    }
                    st.session_state.pop(memo_key, None)
                except Exception as e:
                    st.error(f"EDGAR fetch failed: {e}")

    elif src == "Upload 10-K PDF":
        up = st.file_uploader("10-K PDF", type="pdf")
        if up is not None:
            with st.spinner("Reading PDF…"):
                text = load_pdf(up.getvalue())
            if len(text.strip()) < 2000:
                st.error("Almost no text came out of that PDF. It's probably a scan; "
                         "use Auto-fetch or paste the sections instead.")
            else:
                st.session_state[filing_key] = {"sections": split_sections(text, fx.PARSER_VERSION),
                                                "note": f"Uploaded PDF: {up.name}"}

    else:
        rf = st.text_area("Item 1A: Risk Factors", height=180)
        md = st.text_area("Item 7: Management's Discussion & Analysis", height=180)
        fn = st.text_area("Optional: notes to the financial statements (leases, commitments, segments)", height=120)
        if st.button("Analyze pasted text", type="primary") and (rf.strip() or md.strip()):
            st.session_state[filing_key] = {"sections": fx.sections_from_paste(rf, md, fn),
                                            "note": "Excerpts pasted by user"}
            st.session_state.pop(memo_key, None)

    filing = st.session_state.get(filing_key)
    if filing:
        sec = filing["sections"]
        st.success(f"Loaded: {filing['note']}")
        if not sec["mdna"]:
            st.warning("Couldn't locate Item 7 (MD&A). Some companies incorporate it by reference to a separate "
                       "annual report; paste it under **Paste sections** for a full read.")
        if not sec["risk_factors"]:
            st.warning("Couldn't locate Item 1A. Paste it under **Paste sections** if you need it.")

        free_memo = fa.analyze(company, ticker, m, flags, sec, filing["note"], cur)
        claude_memo = st.session_state.get(memo_key, {}).get("text")
        with st.container(border=True):
            st.markdown(claude_memo or free_memo)
        st.session_state["export_memo"] = {"ticker": ticker, "text": claude_memo or free_memo, "note": filing["note"]}

        with st.expander("What the analysis read"):
            s1, s2, s3 = st.columns(3)
            s1.metric("Risk factors", f"{len(sec['risk_factors']):,} chars")
            s2.metric("MD&A", f"{len(sec['mdna']):,} chars")
            s3.metric("Footnote snippets", f"{len(sec['footnotes']):,} chars")
            for k, lab in (("risk_factors", "Item 1A"), ("mdna", "Item 7"), ("footnotes", "Footnote snippets")):
                st.markdown(f"**{lab}**")
                st.text((sec[k][:1500] + " …") if sec[k] else "(empty)")

        with st.expander("Optional: have Claude write the memo instead (needs your own Anthropic API key)"):
            st.caption("The free analysis above uses transparent rules. Claude reads the same sections and writes a "
                       "narrative memo. Paste a key under **Claude & SEC settings** in the sidebar to enable it.")
            if st.button("Write the memo with Claude", disabled=not api_key):
                system, user = fx.build_memo_prompt(ticker, company, m, flags, sec, filing["note"], cur)
                try:
                    with st.container(border=True):
                        memo = st.write_stream(stream_memo(api_key, model, system, user))
                    st.session_state[memo_key] = {"text": memo, "note": filing["note"]}
                    st.rerun()
                except anthropic.AuthenticationError:
                    st.error("Anthropic rejected the API key.")
                except anthropic.NotFoundError:
                    st.error(f"Model `{model}` wasn't found. Check the model name in the sidebar.")
                except anthropic.APIError as e:
                    st.error(f"Claude API error: {e}")
            if claude_memo and st.button("Switch back to the free analysis"):
                st.session_state.pop(memo_key, None)
                st.rerun()

# ---------------------------------------------------------------------------
# Module D: Export
# ---------------------------------------------------------------------------

with tab_d:
    exp = st.session_state.get("export_memo") or {}
    memo_state = exp if exp.get("ticker") == ticker else {}
    report = fx.build_report(ticker, company, m, flags, memo_state.get("text"), memo_state.get("note"),
                             cur, thresholds, data["source"], val, financial)
    d1, d2, _ = st.columns([1, 1, 2])
    d1.download_button("⬇ Download audit report (.md)", report, file_name=f"{ticker}_forensic_audit.md",
                       mime="text/markdown", type="primary")
    d2.download_button("⬇ Download (.txt)", report, file_name=f"{ticker}_forensic_audit.txt", mime="text/plain")
    if not memo_state:
        st.caption("Load the 10-K in Module C first if you want the filing analysis in the export.")
    with st.container(border=True):
        st.markdown(report)

with st.expander("How the tests work"):
    st.markdown(
        "**Owner earnings** = net income + D&A − CapEx − increase in working capital (Buffett, 1986). The "
        "Greenwald option subtracts only maintenance CapEx, estimating growth CapEx as average PP&E/sales × the "
        "increase in sales.\n\n"
        "**Accruals ratio** = (net income − operating cash flow) / average total assets; above 5% means profit is "
        "outrunning cash (Sloan, 1996).\n\n"
        "**Working-capital bloat** flags receivables or inventory growing more than 5 points faster than revenue, "
        "but only when the excess build is material (at least 0.5% of revenue).\n\n"
        "**CapEx intensity** = CapEx / operating cash flow. **Stock-based comp** is flagged when it exceeds 15% "
        "of operating cash flow, because cash flow adds it back while owners pay for it through dilution.\n\n"
        "**Owner-earnings yield** = owner earnings / market cap, compared with the 10-year Treasury the way "
        "Buffett compares a business to a bond. Full write-up in the "
        "[GitHub README](https://github.com/HrishabBhatia/10k-forensic-auditor)."
    )
