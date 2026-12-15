"""
10-K Forensic & Owner Earnings Auditor (Streamlit front end).

Run locally:  streamlit run app.py
"""
from __future__ import annotations

import html
import time

import anthropic
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

import forensics as fx

st.set_page_config(page_title="10-K Forensic & Owner Earnings Auditor", page_icon="🔎", layout="wide")


def secret(key: str, default: str = "") -> str:
    try:
        return st.secrets.get(key, default)
    except Exception:  # no secrets file locally
        return default


DEFAULT_MODEL = secret("CLAUDE_MODEL", "claude-sonnet-5-5")
QUICK_PICKS = ["NVDA", "COST", "AAPL", "MSFT", "KO", "AMZN"]
C = {
    "ni": "#8C9BB0", "oe": "#3DDC97", "ocf": "#5AA9E6", "ar": "#FFB547", "inv": "#C792EA",
    "red": "#FF5C5C", "amber": "#FFB547", "green": "#3DDC97",
}

st.markdown(
    """
<style>
.block-container {padding-top: 2.2rem;}
.hero-kicker {font-size:.78rem;letter-spacing:.14em;text-transform:uppercase;color:#3DDC97;font-weight:700;}
.verdict {border-radius:12px;padding:16px 20px;margin:8px 0 18px;display:flex;gap:16px;align-items:center;
          border:1px solid rgba(255,255,255,.08);}
.verdict-green {background:linear-gradient(90deg,rgba(61,220,151,.16),rgba(61,220,151,.03));}
.verdict-amber {background:linear-gradient(90deg,rgba(255,181,71,.16),rgba(255,181,71,.03));}
.verdict-red   {background:linear-gradient(90deg,rgba(255,92,92,.18),rgba(255,92,92,.03));}
.verdict-dot {width:14px;height:14px;border-radius:50%;flex:none;}
.verdict-green .verdict-dot {background:#3DDC97;} .verdict-amber .verdict-dot {background:#FFB547;}
.verdict-red .verdict-dot {background:#FF5C5C;animation:pulse 1.4s ease-in-out infinite;}
.verdict-head {font-size:1.15rem;font-weight:700;}
.verdict-sub {font-size:.9rem;opacity:.8;}
.flag {border-radius:10px;padding:14px 16px;margin-bottom:12px;border:1px solid rgba(255,255,255,.07);border-left:5px solid;}
.flag-red   {border-left-color:#FF5C5C;background:rgba(255,92,92,.08);}
.flag-amber {border-left-color:#FFB547;background:rgba(255,181,71,.07);}
.flag-green {border-left-color:#3DDC97;background:rgba(61,220,151,.06);}
.flag-check {font-size:.72rem;text-transform:uppercase;letter-spacing:.07em;opacity:.65;}
.flag-title {font-weight:600;font-size:1.02rem;margin:6px 0 4px;}
.flag-detail{font-size:.88rem;opacity:.85;line-height:1.45;}
.pill {display:inline-block;font-size:.66rem;font-weight:800;letter-spacing:.08em;padding:2px 9px;border-radius:999px;margin-right:8px;color:#0E1117;}
.flag-red .pill   {background:#FF5C5C;animation:pulse 1.4s ease-in-out infinite;}
.flag-amber .pill {background:#FFB547;}
.flag-green .pill {background:#3DDC97;}
.src {font-size:.72rem;padding:2px 9px;border-radius:999px;border:1px solid rgba(255,255,255,.18);opacity:.85;}
@keyframes pulse {0%,100%{box-shadow:0 0 0 0 rgba(255,92,92,.7);}50%{box-shadow:0 0 0 7px rgba(255,92,92,0);}}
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
            last_err = ValueError("Yahoo returned empty statements")
        except Exception as e:  # YFRateLimitError, network errors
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
    return out


@st.cache_data(ttl=86400, show_spinner=False)
def load_edgar(ticker: str, ua: str) -> dict:
    return fx.edgar_latest_10k(ticker, ua)


@st.cache_data(show_spinner=False)
def load_pdf(data: bytes) -> str:
    return fx.pdf_to_text(data)


@st.cache_data(show_spinner=False)
def split_sections(text: str) -> dict:
    return fx.extract_sections(text)


def stream_memo(api_key: str, model: str, system: str, user: str):
    client = anthropic.Anthropic(api_key=api_key)
    with client.messages.stream(
        model=model, max_tokens=4000, system=system,
        messages=[{"role": "user", "content": user}],
    ) as s:
        yield from s.text_stream


# ---------------------------------------------------------------------------
# Chart helpers
# ---------------------------------------------------------------------------

def scale_for(values) -> tuple[float, str]:
    mx = max((abs(v) for v in values if v == v), default=0)
    return (1e9, "bn") if mx >= 1e9 else (1e6, "m")


def style(fig: go.Figure, title: str, ytitle: str = "", pct: bool = False, h: int = 380) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0, font=dict(size=15)),
        template="plotly_dark", height=h,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=10, r=10, t=50, b=10),
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0),
        hovermode="x unified",
    )
    fig.update_yaxes(title=ytitle, gridcolor="rgba(255,255,255,.07)", zerolinecolor="rgba(255,255,255,.25)",
                     tickformat=".0%" if pct else None)
    fig.update_xaxes(showgrid=False, type="category")
    return fig


def badge(f: fx.Flag) -> str:
    label = {"red": "RED FLAG", "amber": "WATCH", "green": "PASS"}[f.level]
    return (
        f'<div class="flag flag-{f.level}"><div class="flag-check"><span class="pill">{label}</span>'
        f"{html.escape(f.check)}</div><div class='flag-title'>{html.escape(f.title)}</div>"
        f"<div class='flag-detail'>{html.escape(f.detail)}</div></div>"
    )


def set_ticker(t: str):
    st.session_state["ticker"] = t


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

st.session_state.setdefault("ticker", "COST")

with st.sidebar:
    st.header("🔎 Audit setup")
    with st.form("ticker_form"):
        t_in = st.text_input("Ticker (US-listed)", value=st.session_state["ticker"]).strip().upper()
        if st.form_submit_button("Run audit", type="primary") and t_in:
            st.session_state["ticker"] = t_in
    st.caption("Quick picks")
    qcols = st.columns(3)
    for i, q in enumerate(QUICK_PICKS):
        qcols[i % 3].button(q, key=f"q_{q}", on_click=set_ticker, args=(q,))

    source = st.radio(
        "Financial data source", ["Auto", "Yahoo Finance", "SEC EDGAR XBRL"],
        help="Auto tries live Yahoo Finance first and falls back to the SEC's XBRL data (the numbers exactly "
             "as filed in each 10-K). SEC data goes back about 15 years.",
    )
    years = st.slider("Years of history", 3, 10, 4,
                      help="Yahoo provides 4 fiscal years. Pick SEC EDGAR XBRL for up to 10.")

    with st.expander("Red-flag thresholds"):
        accrual_limit = st.slider("Accruals ratio warning (%)", 1, 20, 5) / 100
        bloat_margin = st.slider("Receivables / inventory growth above revenue (pts)", 1, 25, 5) / 100
        materiality = st.slider("…only if the excess build is at least (% of revenue)", 0.1, 3.0, 0.5, 0.1) / 100
        capex_limit = st.slider("CapEx / operating cash flow red line (%)", 30, 100, 80) / 100

    with st.expander("Claude & SEC settings"):
        api_key = st.text_input("Anthropic API key", type="password",
                                help="Only needed for Module C. Leave blank if the app owner set one.") \
            or secret("ANTHROPIC_API_KEY")
        if secret("ANTHROPIC_API_KEY"):
            st.caption("✓ The app owner's key is active.")
        sec_ua = st.text_input("SEC contact (name + email)", value=secret("SEC_USER_AGENT"),
                               help="The SEC requires a contact email on every request. The app owner's is used "
                                    "if set; otherwise enter yours to use EDGAR features.")
        model = st.text_input("Claude model", value=DEFAULT_MODEL)

    st.divider()
    st.caption("Data: Yahoo Finance & SEC EDGAR · Analysis: Claude\n\nEducational research tool. Not investment advice.")

thresholds = dict(accrual_limit=accrual_limit, bloat_margin=bloat_margin, capex_limit=capex_limit,
                  materiality=materiality)
ticker = st.session_state["ticker"]
src_key = {"Auto": "Auto", "Yahoo Finance": "Yahoo Finance", "SEC EDGAR XBRL": "SEC"}[source]

# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

st.markdown('<div class="hero-kicker">Buy-side forensic toolkit</div>', unsafe_allow_html=True)
st.title("10-K Forensic & Owner Earnings Auditor")
st.caption("Is this company generating real cash for shareholders, or do its GAAP earnings and 10-K "
           "footnotes hide rising capital needs and business risk?")

with st.spinner(f"Pulling annual statements for {ticker}…"):
    try:
        data = load_financials(ticker, src_key, sec_ua)
        m = fx.audit(data["inc"], data["bal"], data["cf"], years=years)
    except Exception as e:
        st.error(f"Couldn't build the financials for **{ticker}**. {e}")
        st.info("Check the ticker is a US-listed company that files 10-Ks. If Yahoo is rate-limiting, "
                "switch the data source to **SEC EDGAR XBRL** in the sidebar.")
        st.stop()
    mkt = load_market(ticker)

currency = mkt.get("fin_currency") or "USD"
cur = fx.currency_prefix(currency)
company = mkt.get("name") or data.get("name") or ticker
fy = fx.fy_labels(m)
flags = fx.detect_flags(m, **thresholds)
last = m.iloc[-1]
cum_ratio = fx.cumulative_oe_ratio(m)
n_red = sum(f.level == "red" for f in flags)
n_amber = sum(f.level == "amber" for f in flags)
same_ccy = (mkt.get("price_currency") or "USD") == currency
val = fx.valuation(m, mkt.get("market_cap") if same_ccy else None, mkt.get("treasury_10y"))

st.subheader(f"{company} ({ticker})")
meta = " · ".join(x for x in (mkt.get("sector"), mkt.get("industry")) if x)
st.markdown(
    f"{meta + ' · ' if meta else ''}Fiscal years {fy[0]}–{fy[-1]} · {currency} · "
    f"<span class='src'>Source: {html.escape(data['source'])}</span>",
    unsafe_allow_html=True,
)
if years > len(m):
    st.caption(f"Only {len(m)} fiscal years available from this source. "
               "Switch to SEC EDGAR XBRL in the sidebar for a longer record.")

v_level, v_head, v_sub = fx.verdict(flags)
st.markdown(
    f"<div class='verdict verdict-{v_level}'><div class='verdict-dot'></div><div>"
    f"<div class='verdict-head'>{v_head}</div><div class='verdict-sub'>{v_sub}</div></div></div>",
    unsafe_allow_html=True,
)

k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Owner earnings {fy[-1]}", fx.fmt_money(last["owner_earnings"], cur),
          f"{fx.fmt_x(last['oe_to_ni'])} net income", delta_color="off")
k2.metric(f"Owner earnings / NI ({len(m)} yrs)", fx.fmt_pct(cum_ratio))
k3.metric(f"Accruals ratio {fy[-1]}", fx.fmt_pct(last["accruals_ratio"]),
          "above limit" if last["accruals_ratio"] > accrual_limit else "within limit",
          delta_color="inverse" if last["accruals_ratio"] > accrual_limit else "off")
k4.metric("Red / amber flags", f"{n_red} / {n_amber}",
          f"{len(flags) - n_red - n_amber} checks pass", delta_color="off")

if val:
    v1, v2, v3, v4 = st.columns(4)
    v1.metric("Share price", f"{cur}{mkt['price']:,.2f}" if mkt.get("price") else "n/a")
    v2.metric("Market cap", fx.fmt_money(val["market_cap"], cur))
    v3.metric(
        "Owner-earnings yield", fx.fmt_pct(val["oe_yield"]),
        (f"{val['spread'] * 100:+.1f} pts vs 10-yr Treasury ({fx.fmt_pct(val['treasury_10y'])})"
         if val.get("treasury_10y") else None),
        delta_color="normal",
    )
    v4.metric("Price / owner earnings", "n/a" if pd.isna(val["p_oe"]) else f"{val['p_oe']:.1f}x",
              f"FCF yield {fx.fmt_pct(val['fcf_yield'])}", delta_color="off")
    if val.get("treasury_10y") and val["spread"] < 0:
        st.caption("Buffett's test: at today's price an owner earns less than a risk-free Treasury bond. "
                   "Future growth has to close that gap for the stock to beat bonds.")
elif mkt.get("market_cap") and not same_ccy:
    st.caption("Valuation skipped: the share price and the financial statements are in different currencies.")

tab_a, tab_b, tab_c, tab_d = st.tabs(
    ["A · Owner Earnings", "B · Red-Flag Dashboard", "C · 10-K Cross-Examiner", "D · Export Memo"]
)

# ---------------------------------------------------------------------------
# Module A: Owner earnings
# ---------------------------------------------------------------------------

with tab_a:
    st.latex(r"\text{Owner Earnings} = \text{Net Income} + \text{D\&A} - \text{CapEx} - \Delta\text{Working Capital}")
    div, unit = scale_for(list(m["net_income"]) + list(m["owner_earnings"]))
    ytitle = f"{currency} {unit}"

    left, right = st.columns([3, 2])
    with left:
        fig = go.Figure()
        fig.add_bar(name="GAAP net income", x=fy, y=m["net_income"] / div, marker_color=C["ni"],
                    hovertemplate="%{y:,.2f}" + unit)
        fig.add_bar(name="Owner earnings", x=fy, y=m["owner_earnings"] / div, marker_color=C["oe"],
                    hovertemplate="%{y:,.2f}" + unit)
        fig.add_scatter(name="Operating cash flow", x=fy, y=m["ocf"] / div, mode="lines+markers",
                        line=dict(color=C["ocf"], width=2, dash="dot"), hovertemplate="%{y:,.2f}" + unit)
        fig.update_layout(barmode="group", bargap=0.25)
        st.plotly_chart(style(fig, "Reported profit vs cash owners could actually take out", ytitle), width="stretch")
    with right:
        steps = [last["net_income"], last["da"], -last["capex"], -last["wc_investment"]]
        steps = [0 if v != v else v for v in steps]
        wf = go.Figure(go.Waterfall(
            x=["Net income", "+ D&A", "− CapEx", "− ΔWC", "Owner earnings"],
            measure=["absolute", "relative", "relative", "relative", "total"],
            y=[v / div for v in steps] + [0],
            text=[fx.fmt_money(v, cur) for v in steps] + [fx.fmt_money(sum(steps), cur)],
            textposition="outside",
            increasing=dict(marker_color=C["oe"]), decreasing=dict(marker_color=C["red"]),
            totals=dict(marker_color=C["ocf"]), connector=dict(line=dict(color="rgba(255,255,255,.3)")),
        ))
        st.plotly_chart(style(wf, f"{fy[-1]} bridge: GAAP → owner earnings", ytitle), width="stretch")

    st.dataframe(fx.metrics_table(m, cur, fx.TABLE_ROWS[:9]), width="stretch")
    st.caption("Total CapEx stands in for Buffett's maintenance CapEx (companies don't split it out), so owner "
               "earnings read conservatively for businesses spending heavily on growth.")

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
            hovertemplate="%{y:.2%}", name="Accruals ratio",
        ))
        fig.add_hline(y=accrual_limit, line_dash="dash", line_color=C["red"],
                      annotation_text=f"{accrual_limit:.0%} warning", annotation_position="top left")
        st.plotly_chart(style(fig, "Accruals ratio: (NI − OCF) / total assets", pct=True, h=340), width="stretch")
    with c2:
        ci = m["capex_intensity"]
        fig = go.Figure(go.Scatter(x=fy, y=ci, mode="lines+markers+text", text=[fx.fmt_pct(v) for v in ci],
                                   textposition="top center", line=dict(color=C["ocf"], width=3),
                                   hovertemplate="%{y:.1%}", name="CapEx / OCF"))
        fig.add_hline(y=0.5, line_dash="dot", line_color=C["amber"], annotation_text="50%")
        fig.add_hline(y=capex_limit, line_dash="dash", line_color=C["red"], annotation_text=f"{capex_limit:.0%}")
        fig.update_yaxes(rangemode="tozero")
        st.plotly_chart(style(fig, "CapEx intensity: share of operating cash flow reinvested", pct=True, h=340),
                        width="stretch")

    fig = go.Figure()
    for col, name, color in (("rev_growth", "Revenue", C["ni"]), ("ar_growth", "Receivables", C["ar"]),
                             ("inv_growth", "Inventory", C["inv"])):
        if m[col].notna().any():
            fig.add_bar(name=name, x=fy, y=m[col], marker_color=color, hovertemplate="%{y:+.1%}")
    fig.update_layout(barmode="group")
    st.plotly_chart(style(fig, "Working-capital bloat: are receivables or inventory outrunning sales?",
                          pct=True, h=360), width="stretch")

    with st.expander("Full metrics table"):
        st.dataframe(fx.metrics_table(m, cur), width="stretch")

# ---------------------------------------------------------------------------
# Module C: 10-K cross-examiner
# ---------------------------------------------------------------------------

filing_key, memo_key = f"filing_{ticker}", f"memo_{ticker}"

with tab_c:
    st.markdown("Feed Claude the filing plus the numbers above. It writes a four-part memo: numbers vs "
                "narrative, footnote risks, moat verdict and a management candor score.")
    src = st.radio("10-K source", ["Auto-fetch from SEC EDGAR", "Upload 10-K PDF", "Paste sections"],
                   horizontal=True)

    if src == "Auto-fetch from SEC EDGAR":
        if st.button(f"Fetch {ticker}'s latest 10-K"):
            with st.spinner("Downloading from EDGAR…"):
                try:
                    res = load_edgar(ticker, sec_ua)
                    st.session_state[filing_key] = {
                        "sections": split_sections(res["text"]),
                        "note": f"Form 10-K for period ending {res['period']}, filed {res['filed']} ({res['url']})",
                    }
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
                st.session_state[filing_key] = {"sections": split_sections(text), "note": f"Uploaded PDF: {up.name}"}

    else:
        rf = st.text_area("Item 1A: Risk Factors", height=180)
        md = st.text_area("Item 7: Management's Discussion & Analysis", height=180)
        fn = st.text_area("Optional: notes to the financial statements (leases, commitments, segments)", height=120)
        if st.button("Use pasted text") and (rf.strip() or md.strip()):
            st.session_state[filing_key] = {"sections": fx.sections_from_paste(rf, md, fn),
                                            "note": "Excerpts pasted by user"}

    filing = st.session_state.get(filing_key)
    if filing:
        sec = filing["sections"]
        st.success(f"Loaded: {filing['note']}")
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Risk factors", f"{len(sec['risk_factors']):,} chars")
        s2.metric("MD&A", f"{len(sec['mdna']):,} chars")
        s3.metric("Footnote snippets", f"{len(sec['footnotes']):,} chars")
        s4.metric("≈ input tokens", f"{sum(len(v) for v in sec.values()) // 4 + 2500:,}")
        if not sec["mdna"]:
            st.warning("Couldn't locate Item 7. Some companies incorporate MD&A by reference to the annual "
                       "report; paste it under **Paste sections** for a full read.")
        if not sec["risk_factors"]:
            st.warning("Couldn't locate Item 1A. Paste it under **Paste sections** if you need it.")
        with st.expander("Preview what Claude will read"):
            for k, lab in (("risk_factors", "Item 1A"), ("mdna", "Item 7"), ("footnotes", "Footnote snippets")):
                st.markdown(f"**{lab}**")
                st.text((sec[k][:1500] + " …") if sec[k] else "(empty)")

    if not api_key:
        st.info("Module C needs an Anthropic API key: paste yours under **Claude & SEC settings** in the sidebar.")
    run = st.button("Run cross-examination with Claude", type="primary", disabled=not (filing and api_key))
    if run:
        system, user = fx.build_memo_prompt(ticker, company, m, flags, filing["sections"], filing["note"], cur)
        try:
            with st.container(border=True):
                memo = st.write_stream(stream_memo(api_key, model, system, user))
            st.session_state[memo_key] = {"text": memo, "note": filing["note"]}
        except anthropic.AuthenticationError:
            st.error("Anthropic rejected the API key.")
        except anthropic.NotFoundError:
            st.error(f"Model `{model}` wasn't found. Check the model name in the sidebar.")
        except anthropic.APIError as e:
            st.error(f"Claude API error: {e}")
    elif st.session_state.get(memo_key):
        with st.container(border=True):
            st.markdown(st.session_state[memo_key]["text"])

# ---------------------------------------------------------------------------
# Module D: Export
# ---------------------------------------------------------------------------

with tab_d:
    memo_state = st.session_state.get(memo_key) or {}
    report = fx.build_report(ticker, company, m, flags, memo_state.get("text"), memo_state.get("note"),
                             cur, thresholds, data["source"], val)
    d1, d2, _ = st.columns([1, 1, 2])
    d1.download_button("⬇ Download audit report (.md)", report, file_name=f"{ticker}_forensic_audit.md",
                       mime="text/markdown", type="primary")
    d2.download_button("⬇ Download (.txt)", report, file_name=f"{ticker}_forensic_audit.txt", mime="text/plain")
    if not memo_state:
        st.caption("Run Module C first if you want Claude's filing memo in the export.")
    with st.container(border=True):
        st.markdown(report)

with st.expander("How the tests work"):
    st.markdown(
        "**Owner earnings** = net income + D&A − CapEx − increase in working capital (Buffett, 1986). "
        "**Accruals ratio** = (net income − operating cash flow) / total assets; above 5% means profit is "
        "outrunning cash. **Working-capital bloat** flags receivables or inventory growing more than 5 points "
        "faster than revenue. **CapEx intensity** = CapEx / operating cash flow. **Owner-earnings yield** = "
        "owner earnings / market cap, compared with the 10-year Treasury the way Buffett compares a business "
        "to a bond. Full write-up in the GitHub README."
    )
