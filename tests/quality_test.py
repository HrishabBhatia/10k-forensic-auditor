"""Scoring and filing-reader checks (no network). Run: python tests/quality_test.py

Covers the verdict wording, flag severity, 20-F support, the HTML-to-text fix for words split across tags,
and the filter that keeps accounting-standard boilerplate out of the MD&A evidence.
"""
import os, sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import filing_analyzer as fa  # noqa: E402
import forensics as fx  # noqa: E402
from forensics import Flag  # noqa: E402

FAILS = []


def ok(c, msg):
    print(("PASS " if c else "FAIL ") + msg)
    if not c:
        FAILS.append(msg)


# --- verdict ---------------------------------------------------------------------------------------------
G = lambda check, title="ok": Flag("green", check, title, "")  # noqa: E731
base = [G("Accruals ratio"), G("Owner earnings"), G("CapEx intensity"), G("Stock-based comp")]

lvl, head, sub = fx.verdict(base + [G("Working capital bloat"), G("Working capital bloat")])
ok(lvl == "green" and head == "Earnings look cash-backed", "all clear -> green")

lvl, head, sub = fx.verdict(base + [Flag("amber", "CapEx intensity", "CapEx at 60%", "")])
ok(lvl == "green" and "One minor warning (CapEx)" in sub, f"one minor non-cash warning stays green: {sub}")

apple_like = base + [Flag("red", "Working capital bloat", "Inventory piling up faster than sales", ""),
                     Flag("amber", "Working capital bloat", "Receivables piling up faster than sales", "")]
lvl, head, sub = fx.verdict(apple_like)
ok(lvl == "amber" and head == "Cash-backed, with warnings" and "inventory and receivables" in sub,
   f"cash tests pass, working capital flagged -> 'Cash-backed, with warnings': {sub}")

nvda_like = [Flag("red", "Accruals ratio", "Accruals above 5% in 2 of 4 years", ""), G("Owner earnings"),
             Flag("red", "Working capital bloat", "Inventory piling up faster than sales", "")]
lvl, head, sub = fx.verdict(nvda_like)
ok(lvl == "red" and head == "Earnings-quality concerns" and "accruals" in sub and "inventory points the same way" in sub,
   f"cash test red + another red -> red, naming both: {sub}")

lvl, head, sub = fx.verdict([Flag("amber", "Owner earnings", "Owner earnings only 59% of GAAP net income", ""),
                             G("Accruals ratio")])
ok(lvl == "amber" and head == "Mixed signals" and "Owner earnings only 59%" in sub, f"weak cash conversion -> mixed: {sub}")

three = base[:2] + [Flag("red", "Working capital bloat", "Receivables piling up faster than sales", ""),
                    Flag("red", "CapEx intensity", "CapEx eats 90%", ""),
                    Flag("red", "Stock-based comp", "Much of the 'cash flow' is paid in stock", "")]
lvl, head, sub = fx.verdict(three)
ok(lvl == "red" and "3 serious warnings" in sub, f"three non-cash reds -> red: {sub}")

lvl, head, sub = fx.verdict([Flag("red", "Owner earnings", "Negative owner earnings", ""), G("Accruals ratio")])
ok(lvl == "amber" and sub.startswith("Negative owner earnings."), f"mixed verdict names the actual problem: {sub}")

# Ford-like: profit nets to ~zero over four years, so owner earnings / net income isn't a meaningful percentage
ford = pd.DataFrame({"net_income": [-2.0, 4.3, 5.9, -8.137], "owner_earnings": [1.0, 2.0, 3.0, 3.09],
                     "ocf": [6.8, 14.9, 15.4, 18.0]}, index=pd.to_datetime(["2022", "2023", "2024", "2025"]))
ok(pd.isna(fx.cumulative_oe_ratio(ford)), "owner earnings / net income is 'n/a' when profit nets to about zero")
pe = fx.plain_english(ford, [], "Ford Motor Company")
ok("%" not in pe.split(".")[0] and "nearly netted out" in pe, f"summary skips the meaningless percentage: {pe[:120]}")

loss = pd.DataFrame({"net_income": [-5.0, -3.0], "owner_earnings": [-6.0, -4.0]})
ok(fx.verdict([], loss)[1] == "Loss-making business", "loss-makers keep their own verdict")


# --- flag severity -------------------------------------------------------------------------------------------
def frame(acc, ar, inv, rev_g=(0.0, 0.05, 0.05, 0.05)):
    idx = pd.to_datetime(["2023-09-30", "2024-09-30", "2025-09-30", "2026-09-30"])
    rev = pd.Series([100.0, 105.0, 110.25, 115.76], index=idx)
    df = pd.DataFrame(index=idx)
    df["revenue"] = rev
    df["rev_growth"] = list(rev_g)
    df["rev_growth"] = df["rev_growth"].where(df.index != idx[0])
    df["receivables"], df["inventory"] = 10.0, 10.0
    df["ar_growth"], df["inv_growth"] = list(ar), list(inv)
    df["accruals_ratio"] = list(acc)
    df["net_income"], df["ocf"], df["owner_earnings"] = 10.0, 12.0, 9.5
    df["capex_intensity"], df["capex"] = 0.1, 1.2
    df["sbc_to_ocf"], df["fcf_after_sbc"] = 0.05, 10.0
    return df


def flag(m, check, word=""):
    return next((f for f in fx.detect_flags(m) if f.check == check and word in f.title), None)


f = flag(frame([0.07, 0.01, 0.0, -0.02], [None, 0, 0, 0], [None, 0, 0, 0]), "Accruals ratio")
ok(f.level == "amber" and "back under the limit" in f.detail, "one old accruals spike -> amber, says it reversed")
f = flag(frame([0.01, 0.0, 0.0, 0.08], [None, 0, 0, 0], [None, 0, 0, 0]), "Accruals ratio")
ok(f.level == "red", "accruals spike in the latest year -> red")
f = flag(frame([0.07, 0.06, 0.0, 0.01], [None, 0, 0, 0], [None, 0, 0, 0]), "Accruals ratio")
ok(f.level == "red", "two accruals breaches -> red")

f = flag(frame([0, 0, 0, 0], [None, 0.15, 0.20, 0.0], [None, 0, 0, 0]), "Working capital bloat", "Receivables")
ok(f is not None and f.level == "amber", "receivables build in older years only -> amber")
f = flag(frame([0, 0, 0, 0], [None, 0.0, 0.15, 0.20], [None, 0, 0, 0]), "Working capital bloat", "Receivables")
ok(f is not None and f.level == "red", "repeated build that's still happening -> red")

# --- HTML to text: words split across tags stay whole ----------------------------------------------------------
html = ("<html><body><p><span>ITEM 5.</span><span>OPERATING AND FINA</span><span>NCIAL REVIEW</span></p>"
        "<p>Revenue rose.</p><table><tr><td>Cash</td><td>12</td></tr></table>"
        "<div><ix:header>hidden xbrl</ix:header>Visible</div></body></html>")
t = fx.normalize(fx.html_to_text(html))
ok("FINANCIAL REVIEW" in t and "FINA NCIAL" not in t, f"split words rejoined: {t[:60]}")
ok("REVIEW Revenue rose." in t and "Cash 12" in t, "blocks and table cells still separated")
ok("hidden xbrl" not in t and "Visible" in t, "hidden XBRL header still removed")

# --- 20-F sections -------------------------------------------------------------------------------------------------
filler = lambda word, n: " ".join(f"{word} sentence number {i} explains the business in plain words." for i in range(n))  # noqa: E731
doc_20f = (
    "Table of Contents ITEM 3. KEY INFORMATION 4 ITEM 4. INFORMATION ON THE COMPANY 30 "
    "ITEM 5. OPERATING AND FINANCIAL REVIEW AND PROSPECTS 40 ITEM 6. DIRECTORS, SENIOR MANAGEMENT 60 "
    "Forward-looking statements are discussed in “Item 3. Key Information — D. Risk Factors.” "
    + filler("Intro", 20) +
    " ITEM 3. KEY INFORMATION A. [Reserved] B. Capitalization and Indebtedness Not applicable. "
    + filler("Holding structure", 30) + " See “— D. Risk Factors — Risks Related to Our Structure” for more. "
    " D. Risk Factors Investing in our shares involves significant risk. " + filler("Risk", 60) +
    " ITEM 4. INFORMATION ON THE COMPANY " + filler("Company", 40) +
    " ITEM 5.OPERATING AND FINANCIAL REVIEWS AND PROSPECTS Revenue increased 12% due to higher demand. "
    + filler("Review", 60) + " ITEM 6. DIRECTORS, SENIOR MANAGEMENT AND EMPLOYEES " + filler("Board", 10)
)
sec = fx.extract_sections(doc_20f, "20-F")
ok(sec["risk_factors"].startswith("D. Risk Factors Investing"),
   f"20-F risk factors start at the real 'D. Risk Factors' heading: {sec['risk_factors'][:40]!r}")
ok("Holding structure" not in sec["risk_factors"] and "Company sentence" not in sec["risk_factors"],
   "20-F risk factors skip parts A-C and stop at Item 4")
ok(sec["mdna"].startswith("ITEM 5.OPERATING") and "Revenue increased 12%" in sec["mdna"]
   and "DIRECTORS" not in sec["mdna"], "20-F Item 5 found (also 'REVIEWS', no space after the dot) and stops at Item 6")
auto = fx.extract_sections(doc_20f, None)
ok(auto["mdna"] == sec["mdna"], "an uploaded PDF falls back to 20-F headings when 10-K ones aren't there")

doc_10k = ("ITEM 1A. RISK FACTORS " + filler("Risk", 40) + " ITEM 1B. UNRESOLVED STAFF COMMENTS None. "
           "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS " + filler("MDA", 40) +
           " ITEM 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES")
sec10 = fx.extract_sections(doc_10k)
ok(sec10["risk_factors"].startswith("ITEM 1A") and sec10["mdna"].startswith("ITEM 7."), "10-K sections still found")


# --- EDGAR fetch: 10-K, 20-F, 40-F -------------------------------------------------------------------------------
class R:
    def __init__(self, j=None, text=""): self._j, self.text = j, text
    def json(self): return self._j


def fake_edgar(forms):
    def get(url, ua, timeout=30):
        if "submissions" in url:
            n = len(forms)
            return R({"name": "TEST CO", "filings": {"recent": {
                "form": forms, "accessionNumber": [f"0000-00-{i}" for i in range(n)],
                "primaryDocument": [f"doc{i}.htm" for i in range(n)], "filingDate": ["2026-04-16"] * n,
                "reportDate": ["2025-12-31"] * n}}})
        return R(text="<p>ITEM 5. OPERATING</p>")
    return get


orig_get, orig_cik = fx._sec_get, fx.sec_cik
fx.sec_cik = lambda t, ua=None: 1046179
try:
    fx._sec_get = fake_edgar(["6-K", "20-F", "10-Q"])
    ok(fx.edgar_latest_annual("TSM")["form"] == "20-F", "a foreign filer's latest 20-F is fetched")
    fx._sec_get = fake_edgar(["10-Q", "10-K"]); fx._TTL_CACHE.clear()  # same fake CIK: drop the cached feed
    ok(fx.edgar_latest_10k("AAPL")["form"] == "10-K", "US 10-K still fetched (old function name kept)")
    fx._sec_get = fake_edgar(["6-K", "40-F"]); fx._TTL_CACHE.clear()
    try:
        fx.edgar_latest_annual("RY")
        ok(False, "40-F should explain itself")
    except ValueError as e:
        ok("40-F" in str(e) and "Upload PDF" in str(e), "a 40-F filer gets a clear 'upload or paste' message")
finally:
    fx._sec_get, fx.sec_cik = orig_get, orig_cik
    fx._TTL_CACHE.clear()

# --- MD&A evidence filter --------------------------------------------------------------------------------------------
ok(bool(fa._NOISE.search("ASU 2024-03 will require the Company to disclose the amounts of purchases of inventory.")),
   "accounting-standard boilerplate isn't counted as explaining an inventory build")
ok(not fa._NOISE.search("Inventory increased 40% due to component purchases ahead of new product launches."),
   "a real inventory explanation still counts")

# --- working-capital flags need a sentence about what changed ---------------------------------------------------------
inv = [Flag("red", "Working capital bloat", "Inventory piling up faster than sales", "")]
policy = ["Inventories are stated at the lower of cost or net realizable value for finished goods, work-in-progress "
          "and raw materials, and the Company reviews them for obsolescence every quarter."]
lines, _cov = fa.numbers_vs_narrative(mm := pd.DataFrame({"ocf": [12.0], "net_income": [10.0]},
                                                          index=pd.to_datetime(["2026-09-30"])), inv, policy, "$")
ok(not any("does address it" in x for x in lines), "an inventory valuation-policy sentence isn't an explanation")
policy2 = ["We evaluate our ending inventory based on standard cost under normal capacity utilization, and reduce the "
           "carrying value of our inventory when the actual capacity utilization is lower."]
lines, _cov = fa.numbers_vs_narrative(mm, inv, policy2, "$")
ok(not any("does address it" in x for x in lines), "a write-down policy sentence isn't an explanation either")
causal = ["Inventory increased primarily because we built stock ahead of new product launches."]
lines, _cov = fa.numbers_vs_narrative(mm, inv, causal, "$")
ok(any("MD&A does address it" in x for x in lines), "a stated cause without figures still counts")
real = ["Inventory increased to $15.2 billion as we built stock ahead of new product launches."]
lines, _cov = fa.numbers_vs_narrative(mm, inv, real, "$")
ok(any("MD&A does address it" in x for x in lines), "a sentence about the inventory build counts as an explanation")

nomd = fa.analyze("ASML Holding N.V.", "ASML", mm, inv, {"mdna": "", "risk_factors": "", "footnotes": ""}, "test",
                  "EUR ", "20-F")
ok("MD&A is silent" not in nomd and "wasn't found in this filing" in nomd and "doesn't discuss" not in nomd,
   "no MD&A found: says so instead of calling management silent")

# --- bottom line counts red and amber correctly ------------------------------------------------------------------------
idx2 = pd.to_datetime(["2025-09-30", "2026-09-30"])
mm = pd.DataFrame({"ocf": [10.0, 12.0], "net_income": [9.0, 10.0], "revenue": [100.0, 110.0],
                   "gross_profit": [40.0, 45.0]}, index=idx2)
two = [Flag("red", "Working capital bloat", "Inventory piling up faster than sales", ""),
       Flag("amber", "Working capital bloat", "Receivables piling up faster than sales", "")]
mdna_txt = ("Total net sales increased 6% compared with the prior year, driven by higher sales of iPhone and Services. "
            "Gross margin percentage rose because of a more favorable mix and cost savings across the product line.")
first = fa.analyze("Apple Inc.", "AAPL", mm, two, {"mdna": mdna_txt, "risk_factors": "", "footnotes": ""},
                   "test", "$", "20-F").split("\n")[0]
ok("1 red flag and 1 amber warning, and MD&A doesn't discuss any of them" in first and "copied from the 20-F" in first,
   f"bottom line counts both flags and names the form: {first[:110]}")

# --- reporting currency from SEC revenue ------------------------------------------------------------------------------
rev = pd.Series([275e9, 254e9, 242e9], index=pd.to_datetime(["2025-08-31", "2024-09-01", "2023-09-03"]))
by = {"EUR": {"2025-08-29": 275.5e9, "2024-09-01": 254e9, "2023-09-03": 241e9},  # dates a couple of days apart
      "USD": {"2025-08-31": 300e9, "2024-09-01": 280e9}}
ok(fx.match_currency(by, rev) == "EUR", "currency picked by matching revenue, not by most entries")
ok(fx.match_currency({"USD": {"2025-08-31": 400e9}}, rev) is None, "no matching revenue -> no guess")
ok(fx.match_currency({}, rev) is None, "no SEC data -> no guess")


def fake_concepts(url, ua, timeout=30):
    if "ifrs-full/Revenue.json" in url:
        return R({"units": {
            "TWD": [{"fp": "FY", "form": "20-F", "start": "2025-01-01", "end": "2025-12-31", "val": 3.8e12},
                    {"fp": "FY", "form": "20-F", "start": "2025-10-01", "end": "2025-12-31", "val": 1.0e12},
                    {"fp": "Q2", "form": "6-K", "start": "2025-04-01", "end": "2025-06-30", "val": 0.9e12}],
            "USD/shares": [{"fp": "FY", "form": "20-F", "end": "2025-12-31", "val": 2.1}]}})
    raise RuntimeError("404 Not Found")


orig_get, orig_cik = fx._sec_get, fx.sec_cik
fx.sec_cik = lambda t, ua=None: 1046179
fx._sec_get = fake_concepts
try:
    got = fx.sec_revenue_by_currency("TSM")
finally:
    fx._sec_get, fx.sec_cik = orig_get, orig_cik
ok(got == {"TWD": {"2025-12-31": 3.8e12}}, f"SEC revenue: full years only, currencies only: {got}")

# --- SEC ticker list is downloaded once, not on every lookup ----------------------------------------------------------
calls = {"n": 0}


def fake_tickers(url, ua, timeout=30):
    calls["n"] += 1
    return R({"0": {"cik_str": 320193, "ticker": "AAPL"}, "1": {"cik_str": 1067983, "ticker": "BRK-B"}})


fx._TICKER_MAP.update(map=None, at=0.0)
fx._sec_get = fake_tickers
try:
    a, b = fx.sec_cik("AAPL"), fx.sec_cik("brk.b")
finally:
    fx._sec_get = orig_get
    fx._TICKER_MAP.update(map=None, at=0.0)
ok(a == 320193 and b == 1067983 and calls["n"] == 1, f"two lookups, one download ({calls['n']}); BRK.B finds BRK-B")

# --- CSV export -------------------------------------------------------------------------------------------------------
csv_m = pd.DataFrame({"revenue": [100.0, 110.0], "net_income": [10.0, 12.0], "accruals_ratio": [0.02, -0.01]},
                     index=pd.to_datetime(["2025-09-30", "2026-09-30"]))
csv = fx.metrics_csv(csv_m, "EUR")
ok(csv.startswith("Metric,FY2025,FY2026") and "Revenue (EUR),100,110" in csv and "Accruals ratio (fraction),0.02,-0.01" in csv,
   "CSV has plain numbers, currency in the row name, one column per year")

# --- round 3: classic scores, dilution, reverse DCF, filing record ------------------------------------------------------
import fixtures as FX  # noqa: E402
fm = fx.compute_metrics(fx.build_financials(FX.inc, FX.bal, FX.cf))
ms = fx.beneish_m(fm)
hand = (-4.84 + 0.920 * (3.2 / 275) / (2.7 / 254) + 0.528 * (31.2 / 254) / (34.6 / 275)
        + 0.404 * (1 - (38 + 31) / 77) / (1 - (34 + 29) / 69) + 0.892 * 275 / 254
        + 0.115 * (2.2 / (2.2 + 29)) / (2.4 / (2.4 + 31)) - 0.172 * (24.0 / 275) / (22.4 / 254)
        + 4.679 * (8.1 - 13.3) / 77 - 0.327 * ((35 + 5.8) / 77) / ((31 + 5.8) / 69))
ok(ms is not None and abs(ms["score"] - hand) < 1e-9 and ms["zone"] == "green" and not ms["imputed"],
   f"Beneish M-Score matches the hand calculation ({ms and round(ms['score'], 4)} vs {hand:.4f})")
nosga = fm.drop(columns=["sga"])
ms2 = fx.beneish_m(nosga)
ok(ms2 is not None and ms2["imputed"] == ["SGAI"] and ms2["parts"]["SGAI"] == 1.0, "missing SG&A is set to neutral and listed")
ok(fx.beneish_m(fm.drop(columns=["receivables"])) is None, "no receivables -> no M-Score (a core input)")
_fm9 = fm.copy()
_fm9.iloc[-1, _fm9.columns.get_loc("gross_profit")] = _fm9["revenue"].iloc[-1] * (_fm9["gross_profit"].iloc[-2]
                                                                                  / _fm9["revenue"].iloc[-2]) / 9.3
_ms9 = fx.beneish_m(_fm9)
ok(_ms9 is not None and _ms9["parts"]["GMI"] == 3.0 and abs(_ms9["capped"]["GMI"] - 9.3) < 0.01
   and abs(_ms9["score"] - (ms["score"] + 0.528 * (3.0 - ms["parts"]["GMI"]))) < 1e-9,
   "an index far outside the model's range (Ford's gross margin index 9.3) counts as 3, raw value kept")
_fm10 = fm.copy()
_fm10.iloc[-1, _fm10.columns.get_loc("gross_profit")] = -1e9
ok(fx.beneish_m(_fm10)["parts"]["GMI"] == 3.0, "a gross margin turning negative counts as the worst case, not an improvement")
ok(not ms["capped"], "ordinary indices are not capped")
zs = fx.altman_z(fm, 430e9)
hand_z = 1.2 * (38 - 35) / 77 + 1.4 * 20 / 77 + 3.3 * 10.6 / 77 + 0.6 * 430 / 52 + 1.0 * 275 / 77
ok(zs is not None and abs(zs["score"] - hand_z) < 1e-9 and zs["zone"] == "green", f"Altman Z matches by hand ({hand_z:.3f})")
ok(fx.altman_z(fm, None) is None, "no market cap -> no Z-Score")
ok(fx.altman_z(fm, 1e9)["score"] < zs["score"] - 4.9, "a lower market value lowers the Z-Score (X4 = market value / liabilities)")
fs = fx.piotroski_f(fm)
ok(fs["score"] == 7 and fs["out_of"] == 9 and dict(fs["tests"])["Current ratio improved"] is False,
   "Piotroski: 7 of 9, current ratio test fails as it should (38/35 < 34/31)")

dil = fm.copy()
dil["shares"] = [100e6, 107e6, 114e6, 122e6, 130e6][-len(dil):]
f_dil = next(f for f in fx.detect_flags(dil) if f.check == "Share count")
ok(f_dil.level == "red" and "Heavy dilution" in f_dil.title, f"7%-a-year dilution -> red: {f_dil.title}")
buy = fm.copy()
buy["shares"] = [130e6, 125e6, 120e6, 115e6, 110e6][-len(buy):]
f_buy = next(f for f in fx.detect_flags(buy) if f.check == "Share count")
ok(f_buy.level == "green" and "buybacks" in f_buy.title, "falling share count -> green, credited to buybacks")
ok(fx.fmt_count(15.43e9) == "15.43B" and fx.fmt_count(450000) == "450K" and fx.fmt_count(812.3e6) == "812.3M",
   "share counts format as 15.43B / 812.3M / 450K")

g = fx.implied_growth(6.2e9, 430e9, 0.09)
ok(g is not None and abs(fx.dcf_value(6.2e9, g, 0.09) / 430e9 - 1) < 1e-9, f"reverse DCF round-trips ({g:.4f})")
ok(fx.implied_growth(-1e9, 430e9, 0.09) is None and fx.implied_growth(1e9, 1e15, 0.09) is None,
   "negative owner earnings or an absurd price -> no implied growth")
ok(abs(fx.dcf_value(100, 0.0, 0.10, 0.0, 10) - 1000) < 1e-6, "zero growth, no terminal growth = perpetuity (100 / 10%)")

ev = lambda k, d: {"kind": k, "form": "x", "date": d, "url": ""}  # noqa: E731
old_d, new_d = "2022-05-01", pd.Timestamp.today().strftime("%Y-%m-%d")
lv = {f.title.split(" ")[0]: f.level for f in fx.filing_record_flags(
    {"since": "2021-12-21", "events": [ev("restate", old_d), ev("late", new_d), ev("auditor", old_d)]})}
ok(lv == {"Restated": "red", "Filed": "red", "Changed": "amber"}, f"restatement red, recent late filing red, one auditor change amber: {lv}")
smci = fx.filing_record_flags({"since": "2021-12-21", "events": [
    ev("auditor", "2023-03-15"), ev("auditor", "2024-10-30"), ev("auditor", "2024-11-18")]})
ok(smci[0].title == "Changed auditor 2× since 2021" and smci[0].level == "red",
   f"old auditor leaving + new one appointed (two 8-Ks, 19 days apart) count as one change: {smci[0].title}")
ok([f.level for f in fx.filing_record_flags({"since": "2021-12-21", "events": [ev("late", old_d)]})] == ["amber"],
   "a late filing more than two years ago is amber")
one_amend = fx.filing_record_flags({"since": "2021-12-21", "events": [ev("amend", old_d)]})
ok(len(one_amend) == 1 and one_amend[0].level == "green" and "routine" in one_amend[0].detail,
   "a single amended 10-K counts as routine")
md = fx.scores_markdown(ms, zs, fs, one_amend)
ok(md.startswith("\n## Second opinion") and "Beneish M-Score (FY2025): -2.57" in md and "failed: current ratio improved; "
   "asset turnover improved" in md, "report section lists each score and the failed Piotroski tests")

# --- statements dated a day apart are one fiscal year (52/53-week years, e.g. Costco) -------------------------------
shifted = FX.inc.copy()
shifted.columns = [c + pd.Timedelta(days=1) if i == 0 else c for i, c in enumerate(shifted.columns)]
fin_s = fx.build_financials(shifted, FX.bal, FX.cf)
ms_s = fx.audit(shifted, FX.bal, FX.cf)
ok(len(fin_s) == 5 and fin_s["revenue"].iloc[-1] == 275e9 and fin_s.index[-1] == pd.Timestamp("2025-09-01"),
   f"income statement dated a day later merges into the same fiscal year ({len(fin_s)} rows)")
ok(pd.notna(ms_s["revenue"].iloc[-1]) and fx.beneish_m(ms_s) is not None and fx.piotroski_f(ms_s)["out_of"] == 9,
   "so the latest year keeps its revenue, and the M-Score and all nine Piotroski tests can run")

# --- Yahoo's half-filled newest year (Costco, Dec 2026): Total Revenue and diluted shares not in yet --------------
half = FX.inc.copy()
half.loc["Operating Revenue"] = half.loc["Total Revenue"]
half.loc["Total Revenue", half.columns[0]] = np.nan
half.loc["Diluted Average Shares", half.columns[0]] = np.nan
bal_sh = FX.bal.copy()
bal_sh.loc["Ordinary Shares Number"] = [443.3e6, 443.2e6, 443.1e6, 442.8e6, 442.6e6]
fin_h = fx.build_financials(half, bal_sh, FX.cf)
ok(fin_h["revenue"].iloc[-1] == 275e9, "a gap in Total Revenue is filled from Operating Revenue when the two agree")
ok(fin_h["shares"].iloc[-1] == 443.3e6 and fin_h["shares"].iloc[-2] == 443.2e6,
   "share counts come from one label that reaches the newest year, not a mix of average and period-end counts")
ms_h = fx.compute_metrics(fin_h)
pf_h = fx.piotroski_f(ms_h)
ok(fx.beneish_m(ms_h) is not None and pf_h["out_of"] == 9, f"so the M-Score runs and Piotroski has all 9 tests ({pf_h['out_of']})")
odd = FX.inc.copy()
odd.loc["Operating Revenue"] = odd.loc["Total Revenue"] * 0.6      # a different concept (e.g. a bank's)
odd.loc["Total Revenue", odd.columns[0]] = np.nan
ok(pd.isna(fx.build_financials(odd, FX.bal, FX.cf)["revenue"].iloc[-1]),
   "a fallback label that disagrees by more than 2% is never used to fill the gap")
ok(fx.build_financials(FX.inc, FX.bal, FX.cf)["shares"].iloc[-1] == 444e6, "complete data still uses diluted average shares")

# --- round 5: cross-check against the SEC filings ------------------------------------------------------------------
idx = pd.DatetimeIndex(["2023-12-31", "2024-12-31", "2025-12-31"])
y = pd.DataFrame({"revenue": [100e9, 110e9, np.nan], "net_income": [10e9, 11e9, 12e9], "ocf": [14e9, 15e9, 16e9],
                  "capex": [-5e9, -5.5e9, -6e9], "total_assets": [200e9, 210e9, 220e9],
                  "gross_profit": [40e9, 44e9, np.nan], "change_wc": [1e9, np.nan, 2e9]}, index=idx)
sidx = pd.DatetimeIndex(["2023-12-30", "2024-12-28", "2025-12-27", "2026-12-26"])  # 52/53-week dates, a newer year
sec = pd.DataFrame({"revenue": [100.5e9, 110e9, 121e9, 130e9], "net_income": [10e9, 11e9, 12.6e9, 13e9],
                    "ocf": [14e9, 15e9, 16e9, 17e9], "capex": [5e9, 5.5e9, 6e9, 6.5e9],
                    "total_assets": [200e9, 210e9, 220e9, 230e9], "gross_profit": [30e9, 33e9, 36e9, 39e9],
                    "change_wc": [9e9, 9e9, 9e9, 9e9]}, index=sidx)
filled, rp = fx.reconcile(y, sec)
ok(filled.at[idx[2], "revenue"] == 121e9 and rp["years"][idx[2]]["revenue"] == "filled",
   "a revenue gap is filled from the SEC filing when the two sources agree in the other years")
ok(pd.isna(filled.at[idx[2], "gross_profit"]), "a line the sources define differently (25% apart) is never used to fill")
ok(pd.isna(filled.at[idx[1], "change_wc"]), "working-capital change is never filled from the SEC (different concept)")
ok(rp["years"][idx[2]]["net_income"] == "differs" and abs(rp["diffs"][0]["gap"] + 0.0476) < 1e-3,
   "a 5% difference in net income is reported, with its size")
ok(rp["years"][idx[0]]["capex"] == "match" and rp["years"][idx[0]]["revenue"] == "match",
   "CapEx signs (negative at Yahoo, positive at the SEC) and a 0.5% gap still count as a match")
ok(rp["sec_newer"] == sidx[3], "a fiscal year the SEC has and Yahoo doesn't is noticed")
lvl, line = fx.data_check_summary(rp, list(idx))
ok(lvl == "amber" and "1 of 14 key figures differ" in line and "net income" in line and "1 gap" in line,
   f"summary line counts differences and fills: {line}")
lvl2, line2 = fx.data_check_summary(fx.reconcile(y.iloc[:2], sec)[1], list(idx[:2]))
ok(lvl2 == "green" and line2.startswith("All 10 key figures"), f"clean years read as all matching: {line2}")
ok(fx.data_check_summary({}, None)[0] == "gray", "no SEC data: the line says it wasn't checked")
m5 = fx.audit(FX.inc, FX.bal, FX.cf, backup=(FX.inc, FX.bal, FX.cf))
ok(m5.attrs.get("data_check", {}).get("checked") and not m5.attrs["data_check"]["diffs"],
   "audit() runs the check when given the SEC statements and keeps the report on the result")

# --- round 5: peers by SEC industry code ---------------------------------------------------------------------------
fx._TTL_CACHE.clear()
_tick = {"0": {"cik_str": 1, "ticker": "AAA", "title": "AAA CORP"}, "1": {"cik_str": 2, "ticker": "BBB", "title": "BBB INC"},
         "2": {"cik_str": 3, "ticker": "CCC", "title": "CCC CO"}, "3": {"cik_str": 4, "ticker": "DDD", "title": "DDD"},
         "4": {"cik_str": 5, "ticker": "EEE-WT", "title": "EEE WARRANTS"}}
def fake_sic_get(url, ua=None, timeout=30):
    class R:
        def __init__(s, j=None, t=""): s._j, s.text = j, t
        def json(s): return s._j
    if "company_tickers" in url: return R(_tick)
    if "submissions" in url: return R({"sic": "5331"})
    if "browse-edgar" in url:
        return R(t="".join(f"<a href='/cgi-bin/browse-edgar?action=getcompany&CIK={c:010d}'>x</a>" for c in (1, 2, 3, 4, 5, 99)))
    if "frames" in url and "/Revenues/" in url:
        return R({"data": [{"cik": 1, "val": 100e9}, {"cik": 2, "val": 90e9}, {"cik": 3, "val": 5e9},
                           {"cik": 4, "val": 300e9}, {"cik": 5, "val": 95e9}]})
    return R({"data": []})
orig_get = fx._sec_get
fx._sec_get = fake_sic_get; fx._TICKER_MAP.update(map=None, at=0.0)
try:
    peers = fx.sec_sic_peers("AAA", n=3)
    ok([t for t, _ in peers] == ["BBB", "DDD", "CCC"],
       f"SEC peers: same industry code, closest revenue first, warrants and unlisted CIKs skipped ({peers})")
    ok(peers[0][1] == "Bbb Inc", "peer names are tidied from the SEC's capitals")
finally:
    fx._sec_get = orig_get; fx._TICKER_MAP.update(map=None, at=0.0); fx._TTL_CACHE.clear()
ok(fx._session() is fx._session(), "one pooled HTTP session is reused for SEC requests")


# --- round 6: foreign filers, alternate lines, discontinued operations, paired working capital, fee businesses ------
def _fact(vals, unit="JPY", form="20-F"):
    return {"units": {unit: [dict(v, form=v.get("form", form)) for v in vals]}}
def _yr(y, val, filed=None, dur=True):
    d = {"end": f"{y}-03-31", "val": val, "filed": filed or f"{y}-06-20"}
    if dur: d["start"] = f"{y - 1}-04-01"
    return d
ifrs = {
    "ProfitLossAttributableToOwnersOfParent": _fact([_yr(2023, 1.0e12), _yr(2024, 0.97e12), _yr(2025, 1.14e12)]),
    "Revenue": _fact([_yr(2023, 11.5e12), _yr(2024, 13.0e12), _yr(2025, 12.9e12)]),
    "CashFlowsFromUsedInOperatingActivities": _fact([_yr(2023, 0.3e12), _yr(2024, 1.4e12), _yr(2025, 2.3e12)]),
    "Assets": _fact([_yr(2023, 33e12, dur=False), _yr(2024, 35e12, dur=False), _yr(2025, 36e12, dur=False)]),
    "AdjustedWeightedAverageShares": {"units": {"shares": [dict(_yr(2025, 6.1e9), form="20-F")]}},
}
ifrs["ProfitLossAttributableToOwnersOfParent"]["units"]["USD"] = [dict(_yr(2025, 7.6e9), form="20-F")]  # convenience
old_gaap = {"NetIncomeLoss": _fact([_yr(2019, 0.9e12), _yr(2020, 1.1e12)]),
            "NetCashProvidedByUsedInOperatingActivities": _fact([_yr(2019, 1.3e12), _yr(2020, 1.1e12)])}
inc6, bal6, cf6 = fx.statements_from_companyfacts({"facts": {"ifrs-full": ifrs, "us-gaap": old_gaap}})
ok(inc6.attrs["taxonomy"] == "ifrs-full" and inc6.attrs["currency"] == "JPY",
   f"a 20-F filer under IFRS is read from the IFRS taxonomy in its own currency ({inc6.attrs.get('currency')})")
ok(list(inc6.columns.year) == [2025, 2024, 2023] and inc6.loc["Net Income"].iloc[0] == 1.14e12,
   "the newest IFRS years win over the old US-GAAP filings, and a dollar convenience translation is ignored")
ok(inc6.loc["Diluted Average Shares"].iloc[0] == 6.1e9, "share counts are read in shares, not currency")
eur = {"NetIncomeLoss": _fact([_yr(2024, 7.6e9), _yr(2025, 7.5e9)], unit="EUR"),
       "NetCashProvidedByUsedInOperatingActivities": _fact([_yr(2024, 11e9), _yr(2025, 12e9)], unit="EUR")}
inc7 = fx.statements_from_companyfacts({"facts": {"us-gaap": eur}})[0]
ok(inc7.attrs["currency"] == "EUR" and inc7.loc["Net Income"].iloc[0] == 7.5e9,
   "a 20-F under US GAAP in euros (ASML) is read too")

gaap8 = {"Revenues": _fact([_yr(2024, 246e9, dur=True), _yr(2025, 203e9)], unit="USD", form="10-K"),
         "RevenueFromContractWithCustomerExcludingAssessedTax": _fact([_yr(2024, 235.7e9), _yr(2025, 193.4e9)],
                                                                      unit="USD", form="10-K"),
         "NetIncomeLoss": _fact([_yr(2024, 35e9), _yr(2025, 21e9)], unit="USD", form="10-K"),
         "NetCashProvidedByUsedInOperatingActivities": _fact([_yr(2024, 49e9), _yr(2025, 35e9)], unit="USD", form="10-K"),
         "PaymentsToAcquirePropertyPlantAndEquipment": _fact([_yr(2024, 25e6), _yr(2025, 35e6)], unit="USD", form="10-K"),
         "PaymentsToDevelopSoftware": _fact([_yr(2024, 24.8e6), _yr(2025, 63e6)], unit="USD", form="10-K")}
i8, b8, c8 = fx.statements_from_companyfacts({"facts": {"us-gaap": gaap8}})
alts8 = i8.attrs["alts"]
ok(any("contract revenue" in lab for lab, _ in alts8["revenue"]) and any("software" in lab for lab, _ in alts8["capex"]),
   "alternate lines are collected for revenue and for CapEx including capitalised software")
sec8 = fx.build_financials(i8, b8, c8)
y8 = pd.DataFrame({"revenue": [235.7e9, 193.4e9], "net_income": [35e9, 21e9], "ocf": [49e9, 35e9],
                   "capex": [-49.8e6, -98e6]}, index=pd.DatetimeIndex(["2024-03-31", "2025-03-31"]))
_, rp8 = fx.reconcile(y8, sec8, alts=alts8)
ok(rp8["years"][y8.index[0]]["revenue"] == "alt" and not [d for d in rp8["diffs"] if d["item"] == "revenue"],
   "Yahoo revenue that equals the filing's contract-revenue line counts as the same number, not a difference")
ok(rp8["years"][y8.index[0]]["capex"] == "alt" and rp8["years"][y8.index[1]]["capex"] == "alt",
   "CapEx including capitalised software matches the filing's PP&E + software lines")
lvl8, line8 = fx.data_check_summary(rp8, list(y8.index))
ok(lvl8 == "green" and "differently named line" in line8, f"alternate matches read as agreement: {line8}")
_, rp8b = fx.reconcile(y8, sec8)
ok(rp8b["years"][y8.index[0]]["revenue"] == "differs" and not rp8b["corrected"],
   "without the alternate lines half the figures disagree, so they're flagged rather than swapped")


def _fin(**cols):
    n = len(next(iter(cols.values())))
    idx = pd.date_range("2022-12-31", periods=n, freq="YE")
    base = {k: [np.nan] * n for k in fx.LABELS}
    base.update(cols)
    return pd.DataFrame(base, index=idx)
# Visa-like: big client-incentive payments in working capital, amortised back as a non-cash charge every year
visa = _fin(revenue=[29e9, 32e9, 36e9, 40e9], net_income=[15e9, 17e9, 19.7e9, 23e9],
            net_income_cont=[15e9, 17e9, 19.7e9, 23e9], da=[0.9e9, 1.0e9, 1.0e9, 1.1e9], sbc=[0.8e9, 0.85e9, 0.9e9, 0.93e9],
            capex=[-1.1e9, -1.3e9, -1.5e9, -1.7e9], change_wc=[-10e9, -15.4e9, -15.2e9, -19.9e9],
            ocf=[20.7e9, 20e9, 23e9, 23.7e9], total_assets=[85e9, 90e9, 94e9, 100e9])
mv = fx.compute_metrics(visa)
ok(mv.attrs["wc_netted"] and abs(mv["owner_earnings"].iloc[-1] - (23.7e9 - 0.93e9 - 1.7e9)) < 1e6,
   f"paired working capital is netted, so Visa-like owner earnings track cash ({mv['owner_earnings'].iloc[-1] / 1e9:.1f}B)")
one_off = visa.copy(); one_off["ocf"] = [10.7e9, 4.6e9, 7.8e9, 23.7e9]  # only the last year pairs up
ok(not fx.compute_metrics(one_off).attrs["wc_netted"], "a one-year coincidence is not netted")
plain = fx.compute_metrics(fx.build_financials(FX.inc, FX.bal, FX.cf))
ok(not plain.attrs["wc_netted"] and (plain["wc_netted"] == 0).all(), "ordinary companies are untouched")
# Sony-like: a spin-off loss in discontinued operations
sony = visa.copy(); sony["net_income"] = [1.0e12, 0.97e12, 1.14e12, -0.327e12]
sony["net_income_cont"] = [1.0e12, 0.97e12, 1.14e12, 1.03e12]
sony["net_income_disc"] = [0.0, 0.0, 0.0, -1.357e12]
ms = fx.compute_metrics(sony)
ok(ms["net_income"].iloc[-1] == 1.03e12 and ms["net_income_reported"].iloc[-1] == -0.327e12
   and len(ms.attrs["disc_ops"]) == 1, "a year swamped by discontinued operations uses continuing profit")
odd = sony.copy(); odd["net_income_disc"] = np.nan
ok(fx.compute_metrics(odd)["net_income"].iloc[-1] == -0.327e12,
   "without a discontinued-operations line explaining the gap, reported profit is kept")

ok(not fx.is_financial(visa_m := fx.compute_metrics(visa), "Financial Services", "Credit Services"),
   "a payment network (assets about 2.5x revenue) is audited like any other business")
axp = visa.copy(); axp["total_assets"] = [230e9, 260e9, 270e9, 280e9]
ok(fx.is_financial(fx.compute_metrics(axp), "Financial Services", "Credit Services"), "a card lender stays a financial")
cme = visa.copy(); cme["total_assets"] = [130e9, 150e9, 160e9, 170e9]; cme["revenue"] = [5e9, 5.5e9, 6e9, 6.1e9]
ok(fx.is_financial(fx.compute_metrics(cme), "Financial Services", "Financial Data & Stock Exchanges"),
   "an exchange holding clearing collateral stays a financial")
spgi = visa.copy(); spgi["total_assets"] = [60e9] * 4; spgi["revenue"] = [11e9, 12.5e9, 13e9, 14e9]
ok(not fx.is_financial(fx.compute_metrics(spgi), "Financial Services", "Financial Data & Stock Exchanges"),
   "a ratings and data business (S&P Global) is audited normally")
ok(fx.is_financial(visa_m, "Financial Services", "Banks - Diversified") and fx.is_financial(visa_m, None, "REIT - Retail"),
   "banks and REITs are always financials")


# --- round 7: newest-year fills, write-downs, CapEx lines, currency switches, widespread differences ---------------
def _u(vals, unit="USD", form="10-K"):
    return {"units": {unit: [dict(v, form=v.get("form", form)) for v in vals]}}
def _y(y, val, dur=True):
    d = {"end": f"{y}-11-01", "val": val, "filed": f"{y}-12-18"}
    if dur: d["start"] = f"{y - 1}-11-02"
    return d
avgo = {  # Broadcom-like: working capital itemised, D&A split in two
    "NetIncomeLoss": _u([_y(2023, 14.08e9), _y(2024, 5.89e9), _y(2025, 23.13e9), _y(2026, 45.47e9)]),
    "NetCashProvidedByUsedInOperatingActivities": _u([_y(2023, 18.09e9), _y(2024, 19.96e9), _y(2025, 27.54e9), _y(2026, 47.24e9)]),
    "Depreciation": _u([_y(2023, 0.50e9), _y(2024, 0.59e9), _y(2025, 0.57e9), _y(2026, 0.67e9)]),
    "AmortizationOfIntangibleAssets": _u([_y(2023, 3.25e9), _y(2024, 9.27e9), _y(2025, 8.06e9), _y(2026, 7.95e9)]),
    "IncreaseDecreaseInAccountsReceivable": _u([_y(2023, 0.19e9), _y(2024, -2.33e9), _y(2025, 2.72e9), _y(2026, 12.74e9)]),
    "IncreaseDecreaseInInventories": _u([_y(2023, -0.03e9), _y(2024, -0.15e9), _y(2025, 0.51e9), _y(2026, 3.46e9)]),
    "IncreaseDecreaseInAccountsPayable": _u([_y(2023, 0.21e9), _y(2024, 0.12e9), _y(2025, -0.12e9), _y(2026, 4.47e9)]),
    "IncreaseDecreaseInEmployeeRelatedLiabilities": _u([_y(2023, -0.28e9), _y(2024, 0.08e9), _y(2025, 0.30e9), _y(2026, -0.39e9)]),
    "IncreaseDecreaseInOtherCurrentAssetsAndLiabilitiesNet": _u([_y(2023, 0.63e9), _y(2024, 5.32e9), _y(2025, 1.84e9), _y(2026, 4.16e9)]),
    "IncreaseDecreaseInOtherNoncurrentAssetsAndLiabilitiesNet": _u([_y(2023, 0.79e9), _y(2024, 1.99e9), _y(2025, 3.62e9), _y(2026, -1.07e9)]),
    "IncreaseDecreaseInDeferredIncomeTaxes": _u([_y(2023, 9e9), _y(2024, 9e9), _y(2025, 9e9), _y(2026, 9e9)]),  # not WC
}
ia, ba, ca = fx.statements_from_companyfacts({"facts": {"us-gaap": avgo}})
seca = fx.build_financials(ia, ba, ca)
ok(abs(seca["change_wc"].iloc[-2] - (-8.51e9)) < 2e7 and abs(seca["change_wc"].iloc[-1] - (-15.21e9)) < 2e7,
   f"working capital is rebuilt from the filing's itemised lines ({seca['change_wc'].iloc[-2] / 1e9:.2f}B), deferred taxes left out")
ok(abs(seca["da"].iloc[-2] - 8.63e9) < 1e7, "D&A split into depreciation and amortisation is added up")
yah = seca.copy()
yah[["change_wc", "da"]] = [[-1.64e9, 3.83e9], [-4.64e9, 10.01e9], [-8.50e9, 8.78e9], [np.nan, np.nan]]
filled_a, rep_a = fx.reconcile(yah, seca)
ok(pd.notna(filled_a["change_wc"].iloc[-1]) and pd.notna(filled_a["da"].iloc[-1]),
   "a newest year Yahoo has only half loaded gets working capital and D&A from the filing when they agree")
one = yah.iloc[-2:].copy()
_, rep_one = fx.reconcile(one, seca)
ok(not any(f["item"] == "change_wc" for f in rep_one["filled"]), "one overlapping year isn't enough to trust a sum")
bsd = seca.copy(); bsd.attrs["wc_source"] = "derived from the balance sheet (no cash-flow line available)"
_, rep_bs = fx.reconcile(yah, bsd)
ok(not any(f["item"] == "change_wc" for f in rep_bs["filled"]), "balance-sheet working capital never fills Yahoo's line")

ifrs_wc = {"ProfitLossAttributableToOwnersOfParent": _u([_y(2024, 5e9), _y(2025, 6e9)], "EUR", "20-F"),
           "CashFlowsFromUsedInOperatingActivities": _u([_y(2024, 7e9), _y(2025, 8e9)], "EUR", "20-F"),
           "AdjustmentsForDecreaseIncreaseInTradeAndOtherReceivables": _u([_y(2024, -0.4e9), _y(2025, -0.6e9)], "EUR", "20-F"),
           "AdjustmentsForIncreaseDecreaseInTradeAndOtherPayables": _u([_y(2024, 0.1e9), _y(2025, 0.3e9)], "EUR", "20-F")}
iw = fx.build_financials(*fx.statements_from_companyfacts({"facts": {"ifrs-full": ifrs_wc}}))
ok(abs(iw["change_wc"].iloc[-1] - (-0.3e9)) < 1e6, "IFRS working-capital adjustments are summed in cash terms")

deo = {"ProfitLossAttributableToOwnersOfParent": {"units": {
          "GBP": [dict(_y(y, 3e9), form="20-F") for y in (2019, 2020, 2021, 2022, 2023)],
          "USD": [dict(_y(y, 4e9), form="20-F") for y in (2024, 2025)]}},
       "CashFlowsFromUsedInOperatingActivities": {"units": {
          "GBP": [dict(_y(y, 3e9), form="20-F") for y in (2019, 2020, 2021, 2022, 2023)],
          "USD": [dict(_y(y, 5e9), form="20-F") for y in (2024, 2025)]}}}
ok(fx.statements_from_companyfacts({"facts": {"ifrs-full": deo}})[0].attrs["currency"] == "USD",
   "a filer that switched to dollars (Diageo) is read in its newest currency, not its most common one")

cat = {"NetIncomeLoss": _u([_y(2024, 10e9), _y(2025, 9e9)]),
       "NetCashProvidedByUsedInOperatingActivities": _u([_y(2024, 12e9), _y(2025, 13e9)]),
       "PaymentsToAcquirePropertyPlantAndEquipment": _u([_y(2024, 1.30e9), _y(2025, 1.60e9)]),
       "PaymentsToAcquireEquipmentOnLease": _u([_y(2024, 1.30e9), _y(2025, 1.50e9)]),
       "PaymentsToAcquireIntangibleAssets": _u([_y(2024, 0.06e9), _y(2025, 0.03e9)])}
ic = fx.statements_from_companyfacts({"facts": {"us-gaap": cat}})[0]
yc = pd.DataFrame({"capex": [-2.60e9, -0.03e9]}, index=pd.DatetimeIndex(["2024-11-01", "2025-11-01"]))
_, rc = fx.reconcile(yc, fx.build_financials(*fx.statements_from_companyfacts({"facts": {"us-gaap": cat}})),
                     alts=ic.attrs["alts"])
ok([rc["years"][d]["capex"] for d in yc.index] == ["alt", "alt"],
   "CapEx including equipment leased to customers (Caterpillar), or one combined intangibles line, counts as a match")

lvl_w, line_w = fx.data_check_summary({"years": {pd.Timestamp(f"{y}-03-31"): {m: "differs" for m, _ in fx.CHECK_ITEMS}
                                                for y in (2024, 2025)}, "filled": [], "alt": [], "checked": True})
ok(lvl_w == "amber" and "different accounting standard" in line_w, "when nearly everything differs, the line says why")

crox = _fin(revenue=[3.5e9, 4.0e9, 4.1e9, 4.0e9], net_income=[0.54e9, 0.79e9, 0.95e9, -0.08e9],
            da=[0.05e9, 0.06e9, 0.07e9, 0.08e9], impairment=[0, 0, 0, 0.74e9], capex=[-0.1e9, -0.1e9, -0.07e9, -0.06e9],
            change_wc=[-0.1e9, 0.05e9, -0.05e9, -0.02e9], ocf=[0.6e9, 0.93e9, 0.99e9, 0.70e9],
            total_assets=[4.5e9, 4.6e9, 4.8e9, 4.2e9])
mc = fx.compute_metrics(crox)
ok(abs(mc["owner_earnings"].iloc[-1] - (-0.08e9 + 0.08e9 + 0.74e9 - 0.06e9 - 0.02e9)) < 1e6,
   f"a non-cash write-down is added back like depreciation ({mc['owner_earnings'].iloc[-1] / 1e9:.2f}B, not negative)")
ok(abs(mc["owner_earnings"].iloc[0] - (0.54e9 + 0.05e9 - 0.1e9 - 0.1e9)) < 1e6, "years without write-downs are unchanged")

cbre = visa.copy(); cbre["total_assets"] = [22e9, 23e9, 24e9, 25e9]; cbre["revenue"] = [30e9, 32e9, 35e9, 38e9]
ok(not fx.is_financial(fx.compute_metrics(cbre), "Real Estate", "Real Estate Services"),
   "a property broker (CBRE, Opendoor) isn't treated as a balance-sheet business")
ok(fx.is_financial(fx.compute_metrics(cbre), "Real Estate", "REIT - Industrial"), "REITs still are")


# --- round 7b: half-loaded newest year, EBIT stand-in, liabilities after fills ---------------------------------------
part = _fin(revenue=[10e9, 11e9, 12e9, 13e9], net_income=[1e9, 1.1e9, 1.2e9, 1.3e9], da=[0.2e9, 0.2e9, 0.2e9, np.nan],
            capex=[-0.3e9] * 4, change_wc=[-0.1e9, -0.1e9, -0.1e9, np.nan], ocf=[1.2e9, 1.3e9, 1.4e9, 1.5e9],
            total_assets=[20e9] * 4, equity=[8e9] * 4, ebit=[1.5e9, 1.6e9, np.nan, np.nan],
            operating_income=[1.4e9, 1.5e9, 1.7e9, 1.8e9])
pi, pb, pc = (pd.DataFrame(index=[]),) * 3
mp = fx.compute_metrics(part)
ok(mp["ebit"].iloc[2] == 1.7e9 and mp["ebit"].iloc[0] == 1.5e9, "a missing EBIT falls back to operating income only")
ok(mp["total_liabilities"].iloc[-1] == 12e9, "total liabilities come from assets minus equity when not given")
# audit() works on statements, so trim by hand the way it does
cut = mp.dropna(subset=["net_income", "ocf"])
ok(pd.isna(cut["owner_earnings"].iloc[-1]) and cut["owner_earnings"].iloc[:-1].notna().all(),
   "the fixture's newest year is half-loaded")
def _stmts(frame):
    out = {"income": {}, "balance": {}, "cashflow": {}}
    for col in frame.columns:
        if frame[col].notna().any():
            out[fx.XBRL_STATEMENT.get(col, "balance") if col != "change_wc" else "cashflow"][fx.LABELS[col][0]] = frame[col]
    return [pd.DataFrame(out[k]).T for k in ("income", "balance", "cashflow")]
ma = fx.audit(*_stmts(part), years=4)
ok(ma.attrs["partial_year"] == part.index[-1] and len(ma) == 3 and ma["owner_earnings"].notna().all(),
   "audit() ends the report at the last complete year and records the half-loaded one")
mfull = fx.audit(*_stmts(part.iloc[:-1]), years=4)
ok(mfull.attrs["partial_year"] is None and len(mfull) == 3, "complete data drops nothing")

nke = {"NetIncomeLoss": _u([_y(2025, 3.2e9), _y(2026, 3.0e9)]),
       "NetCashProvidedByUsedInOperatingActivities": _u([_y(2025, 3.7e9), _y(2026, 3.5e9)]),
       "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": _u([_y(2025, 4.0e9), _y(2026, 3.8e9)]),
       "InterestExpense": _u([_y(2025, 0.3e9), _y(2026, 0.25e9)])}
ok(fx.build_financials(*fx.statements_from_companyfacts({"facts": {"us-gaap": nke}}))["ebit"].iloc[-1] == 4.05e9,
   "without an operating-income line, EBIT is pre-tax profit plus interest expense (so Altman still works)")


# --- round 8: capital allocation ----------------------------------------------------------------------------------
mca = fx.compute_metrics(fx.build_financials(FX.inc, FX.bal, FX.cf)).dropna(subset=["net_income", "ocf"]).tail(4)
ca = fx.capital_allocation(mca, 460e9)
ok(ca is not None and abs(ca["dividends"] - 14.0e9) < 1e6 and abs(ca["net_buybacks"] - 2.72e9) < 1e6,
   "dividends and net buybacks are summed over the shown years, as positive amounts")
ok("returned" in ca["line"] and "dividends" in ca["line"] and "shareholder yield" in ca["line"]
   and "paid down" in ca["line"], f"the summary reads naturally: {ca['line']}")
ok(abs(ca["yield"] - (2.2e9 + 0.9e9) / 460e9) < 1e-9, "shareholder yield uses the latest year over market cap")
borrow = mca.copy(); borrow["dividends"] = borrow["owner_earnings"] * 1.5; borrow["debt_net"] = 3e9
ok("borrowed" in (fx.capital_allocation(borrow) or {}).get("warning", ""),
   "payouts above owner earnings while debt rises are called out")
dil = mca.copy(); dil["shares"] = [440e6, 445e6, 450e6, 455e6]; dil["dividends"] = 0.0
ok("didn't shrink" in (fx.capital_allocation(dil) or {}).get("warning", ""),
   "buybacks that only offset stock pay are called out")
neg = mca.copy(); neg["owner_earnings"] = -3e9
ok("owner earnings added up to -$12.00B" in fx.capital_allocation(neg)["line"] and "yet it returned" in fx.capital_allocation(neg)["line"],
   f"negative owner earnings read sensibly: {fx.capital_allocation(neg)['line'][:110]}")
tiny = dil.copy(); tiny["dividends"] = 5e9; tiny["net_buybacks"] = 0.01e9
ok(not (fx.capital_allocation(tiny) or {}).get("warning"), "token buybacks next to big dividends (TSMC) don't trigger the warning")
none = mca.copy(); none[["dividends", "net_buybacks"]] = np.nan
ok(fx.capital_allocation(none) is None, "no payout data, no section")
ok(any(r[1] == "net_buybacks" for r in fx.TABLE_ROWS) and "Dividends paid" in fx.metrics_csv(mca),
   "the full table and the CSV export carry the payout rows")


# --- round 9: latest twelve months from the 10-Qs -----------------------------------------------------------------
def _f(rows):  # (start, end, value, form, filed)
    return {"units": {"USD": [{"start": a, "end": b, "val": v, "form": f, "filed": d} for a, b, v, f, d in rows]}}
def _qrows(fy, q3_prior, q3_now, q_only=None):
    r = [("2025-01-01", "2025-12-31", fy, "10-K", "2026-02-20"),
         ("2025-01-01", "2025-09-26", q3_prior, "10-Q", "2025-10-23"),
         ("2025-01-01", "2025-09-26", q3_prior, "10-Q", "2026-10-28"),   # repeated as the comparative
         ("2026-01-01", "2026-10-02", q3_now, "10-Q", "2026-10-28"),
         ("2024-01-01", "2024-12-31", fy * 0.9, "10-K", "2025-02-20")]
    if q_only is not None:
        r.append(("2026-07-04", "2026-10-02", q_only, "10-Q", "2026-10-28"))  # three months alone: not the YTD
    return _f(r)
ko = {"NetIncomeLoss": _qrows(13.107e9, 10.836e9, 12.358e9, 4.009e9),
      "Revenues": _qrows(47.9e9, 36.4e9, 38.6e9, 13.0e9),
      "NetCashProvidedByUsedInOperatingActivities": _qrows(7.4e9, 3.6e9, 6.1e9),
      "PaymentsToAcquirePropertyPlantAndEquipment": _qrows(2.1e9, 1.3e9, 1.4e9),
      "DepreciationDepletionAndAmortization": _qrows(1.0e9, 0.75e9, 0.8e9),
      "IncreaseDecreaseInAccountsReceivable": _qrows(0.3e9, 0.9e9, 0.7e9),
      "IncreaseDecreaseInAccountsPayableAndAccruedLiabilities": _qrows(0.2e9, -0.4e9, -0.1e9),
      "Assets": {"units": {"USD": [{"end": "2025-12-31", "val": 100e9, "form": "10-K", "filed": "2026-02-20"}]}}}
tk = fx.statements_from_companyfacts({"facts": {"us-gaap": ko}})[0].attrs["ttm"]
ok(tk is not None and abs(tk["net_income"] - 14.629e9) < 1e6 and tk["end"] == pd.Timestamp("2026-10-02"),
   f"latest 12 months = last year + this year so far - same months last year ({tk and tk['net_income'] / 1e9:.3f}B)")
exp_wc = (0.3e9 + 0.7e9 - 0.9e9) - (0.2e9 - 0.1e9 + 0.4e9)
exp_oe = 14.629e9 + (1.0e9 + 0.8e9 - 0.75e9) - (2.1e9 + 1.4e9 - 1.3e9) - exp_wc
ok(abs(tk["wc_investment"] - exp_wc) < 1e6 and abs(tk["owner_earnings"] - exp_oe) < 1e6,
   "owner earnings use the same formula over the trailing twelve months, itemised working capital included")
ok(abs(tk["ytd_revenue_growth"] - (38.6 / 36.4 - 1)) < 1e-9, "revenue growth compares this year so far with the same months")
annual_only = {k: {"units": {"USD": [x for x in v["units"]["USD"] if x["form"] == "10-K"]}} for k, v in ko.items()}
ok(fx.statements_from_companyfacts({"facts": {"us-gaap": annual_only}})[0].attrs["ttm"] is None,
   "no 10-Q after the annual report, no trailing view")
gap = dict(ko); gap["NetIncomeLoss"] = _f([r for r in [("2025-01-01", "2025-12-31", 13.1e9, "10-K", "2026-02-20"),
                                                     ("2026-01-01", "2026-10-02", 12.3e9, "10-Q", "2026-10-28")]])
ok(fx.statements_from_companyfacts({"facts": {"us-gaap": gap}})[0].attrs["ttm"] is None,
   "a missing comparative period means no trailing figure rather than a wrong one")


# --- round 10: one score out of 10 for every company --------------------------------------------------------------
mq = fx.audit(FX.inc, FX.bal, FX.cf)
fq = fx.detect_flags(mq)
lv = fx.verdict(fq, mq)[0]
b, z, f9 = fx.beneish_m(mq), fx.altman_z(mq, 460e9), fx.piotroski_f(mq)
q = fx.quality_score(mq, fq, b, z, f9, lv)
ok(q is not None and 0 <= q["score"] <= 10 and abs(sum(p["max"] for p in q["parts"]) - 10) < 0.05,
   f"every part present: the parts' maximums add up to exactly 10 (score {q and q['score']})")
q2 = fx.quality_score(mq, fq, b, None, f9, lv)
ok(abs(sum(p["max"] for p in q2["parts"]) - 10) < 0.05 and any("Altman" in x for x in q2["missing"]),
   "a part that can't be measured (no market cap for Altman) is left out and the rest scaled to keep it out of 10")
red_q = fx.quality_score(mq, fq, b, z, f9, "red")
ok(red_q["score"] <= 4.9 and (red_q["capped"] or red_q["raw"] <= 4.9), "a red verdict caps the score below 5")
ok(fx.quality_score(mq, fq, b, z, f9, lv)["score"] == q["score"], "the same inputs always give the same score")
great = [fx.Flag("green", c, "", "") for c in ("a", "b", "c", "d", "e", "f")]
ok(fx._lin(1.2, 0.3, 1.0) == 1.0 and fx._lin(0.3, 0.3, 1.0) == 0.0 and abs(fx._lin(0.65, 0.3, 1.0) - 0.5) < 1e-9
   and fx._lin(-2.5, -1.78, -2.22) == 1.0, "each part scales linearly between its worst and best point")
loss = mq.copy(); loss["net_income"] = -abs(loss["net_income"]); loss["owner_earnings"] = -1e9
ql = fx.quality_score(loss, great, None, None, None, "red")
ok(ql["parts"][0]["points"] == 0 and ql["score"] <= 4.9, "a loss-maker burning cash gets nothing for cash backing")


# --- round 11: a soft cap (no 22-way ties at 7.9) and Netflix-style upfront payments -------------------------------
def _sq(raw_level):
    raw, level = raw_level
    lo, cap = fx.SCORE_CAP.get(level, (10.0, 10.0))
    return round(min(raw if raw <= lo else lo + (raw - lo) * (cap - lo) / (10 - lo), cap), 1)
ok(_sq((10.0, "amber")) == 7.9 and _sq((9.0, "amber")) == 7.4 and _sq((5.5, "amber")) == 5.5
   and _sq((10.0, "red")) == 4.9 and _sq((2.5, "red")) == 2.5, "the soft cap keeps amber under 7.9 and red under 4.9")
hi_q = fx.quality_score(mq, great, b, z, f9, "amber")
ok(hi_q["score"] <= 7.9 and hi_q["capped"] and hi_q["cap"] == 7.9 and hi_q["soft_from"] == 6.0,
   f"an amber verdict compresses a high score instead of cutting it off ({hi_q['raw']} -> {hi_q['score']})")
some = [fx.Flag("green", c, "", "") for c in ("a", "b", "c", "d")] + [fx.Flag("amber", c, "", "") for c in ("e", "f")]
lo_q = fx.quality_score(mq, some, b, z, f9, "amber")
ok(lo_q["raw"] < hi_q["raw"] and lo_q["score"] < hi_q["score"],
   f"two amber companies with different raw scores still rank apart ({lo_q['score']} < {hi_q['score']})")

_ni = FX.inc.loc["Net Income"]
nf = FX.cf.copy()
_da = _ni * 1.5  # content amortisation filed as D&A, paid for upfront inside operating cash flow
nf.loc["Depreciation And Amortization"] = _da
nf.loc["Operating Cash Flow"] = (_ni + _da + nf.loc["Stock Based Compensation"].fillna(0)
                                 + nf.loc["Change In Working Capital"].fillna(0) - 1.05 * _da)
mn = fx.audit(FX.inc, FX.bal, nf)
ok(mn.attrs.get("da_netted") and (mn["da_netted_paid"] > 0).all(),
   "upfront payments sitting beside D&A every year are recognised (Netflix's content)")
ok(((mn["owner_earnings"] - (mn["net_income"] - mn["capex"] - mn["wc_investment"])).abs() < 1e3).all(),
   "the payments are netted against D&A up to its full amount, so owner earnings stop counting the amortisation")
ok(mn["oe_to_ni"].max() < 1.2, f"owner earnings no longer run at 2-3x profit ({mn['oe_to_ni'].round(2).tolist()})")
ok("− Upfront payments netted against D&A" in fx.metrics_table(mn).index
   and "− Upfront payments netted against D&A" not in fx.metrics_table(mq).index,
   "the netting row appears only for companies it applies to")
ok(not fx.audit(FX.inc, FX.bal, FX.cf).attrs.get("da_netted"), "an ordinary company isn't touched")
one = FX.cf.copy()
_y0 = one.columns[0]
one.loc["Operating Cash Flow", _y0] = one.loc["Operating Cash Flow", _y0] - 1.2 * _ni[_y0]  # one-off: a single year
ok(not fx.audit(FX.inc, FX.bal, one).attrs.get("da_netted"), "a one-off negative adjustment in one year isn't netted")


# --- round 12: a new holding company with no annual report yet still counts as a US filer -------------------------
_cik0, _sub0 = fx.sec_cik, fx.sec_submissions
fx.sec_cik = lambda t, ua=None: "0000000001"
for _forms, _want, _why in ((["8-K", "8-K12B", "S-4"], "10-K", "a new holding company filing 8-Ks counts as a US filer"),
                            (["6-K", "F-4"], None, "a foreign company with no annual report yet stays unknown"),
                            (["6-K", "20-F"], "20-F", "a 20-F filer is still a 20-F filer"),
                            (["10-Q", "10-K"], "10-K", "an ordinary 10-K filer is unchanged")):
    fx.sec_submissions = lambda cik, ua=None, _f=_forms: {"name": "X", "sic": "2911", "sicDescription": "Petroleum Refining",
                                                          "filings": {"recent": {"form": _f}}}
    ok(fx.sec_profile("XOM").get("form") == _want, _why)
fx.sec_cik, fx.sec_submissions = _cik0, _sub0


# --- round 13: white logos get a dark tile instead of vanishing on a white one -----------------------------------
import io as _io
from PIL import Image as _Image
import ui as _ui
def _png(fill, bg):
    im = _Image.new("RGBA", (64, 64), bg)
    for _x in range(16, 48):
        for _yy in range(24, 40):
            im.putpixel((_x, _yy), fill)
    b = _io.BytesIO(); im.save(b, "PNG"); return b.getvalue()
ok(_ui.is_light_logo(_png((255, 255, 255, 255), (0, 0, 0, 0))), "a white logo on a transparent background is light")
ok(not _ui.is_light_logo(_png((220, 20, 30, 255), (0, 0, 0, 0))), "a coloured logo isn't")
ok(not _ui.is_light_logo(_png((0, 0, 0, 255), (255, 255, 255, 255))), "a dark logo on its own white square isn't")
ok(not _ui.is_light_logo(b"not an image"), "a broken download counts as not light")
ok(" dark" in _ui.logo_tag("https://x/KO.png", "Coca-Cola", "logo", True) and "#0F172A" in _ui.logo_tag("https://x/KO.png", "Coca-Cola", "logo", True)
   and " dark" not in _ui.logo_tag("https://x/AAPL.png", "Apple", "logo"), "light logos get a dark tile, others stay white")
ok("linear-gradient(#0F172A,#0F172A)" in _ui.chip_logo_css({"KO": "https://x/KO.png", "MSFT": "https://x/M.png"}, "c", {"KO"})
   and _ui.chip_logo_css({"KO": "https://x/KO.png", "MSFT": "https://x/M.png"}, "c", {"KO"}).count("#0F172A") == 2,
   "the home page chips give only the white logo a dark tile")


# --- round 14: the shareable score card ----------------------------------------------------------------------
import sharecard as _sc
_png_card = _sc.render("Test Wholesale Corporation With A Very Long Legal Name Incorporated", "USCO",
                       "USCO · Discount Stores · FY2022–FY2025", 7.4, "Solid", "Cash-backed, with warnings", "amber",
                       [("99%", "of profit backed by owner cash"), ("1 / 1", "red / amber flags"),
                        ("2.9%", "owner-earnings yield")], "Ranks #12 of 200 big S&P 500 companies", "29 Dec 2026")
_im = _Image.open(_io.BytesIO(_png_card))
ok(_im.size == (1080, 1350) and _im.format == "PNG", "the score card is a 1080 x 1350 PNG")
ok(isinstance(_sc._font("ExtraBold", 40), _sc.ImageFont.FreeTypeFont) and "Inter" in _sc._font("ExtraBold", 40).getname()[0],
   "the card uses the bundled Inter font, not Pillow's fallback")
_d = _sc.ImageDraw.Draw(_Image.new("RGB", (10, 10)))
_ln, _f = _sc._fit(_d, "Test Wholesale Corporation With A Very Long Legal Name Incorporated", "ExtraBold", 56, 700, 34)
ok(len(_ln) <= 2 and all(_d.textlength(x, font=_f) <= 700 * _sc.S for x in _ln), "long company names wrap or shrink to fit")
_px = _im.convert("RGB").getpixel((540, 560 - 196 + 15))
ok(_px[2] > 200 and _px[0] < 100, f"the ring is drawn in the band's colour from the top ({_px})")
_weak = _Image.open(_io.BytesIO(_sc.render("X", "X", "X", 0.0, "Weak", "Earnings-quality concerns", "red",
                                            [("n/a", "a"), ("4 / 2", "b"), ("n/a", "c")], None, "29 Dec 2026")))
ok(_weak.size == (1080, 1350), "a zero score and missing numbers still draw a card")
_story = _Image.open(_io.BytesIO(_sc.render("Test Wholesale Corporation", "USCO", "USCO · Discount Stores", 7.4, "Solid",
                                             "Cash-backed, with warnings", "amber", [("99%", "a"), ("1 / 1", "b"),
                                             ("2.9%", "c")], None, "30 Dec 2026", story=True)))
ok(_story.size == (1080, 1920), "the story version is a full-screen 1080 x 1920")
_sp = _story.convert("RGB").getpixel((540, 1920 // 2 - 40 - 1350 // 2 + 560 - 196 + 15))
ok(_sp[2] > 200 and _sp[0] < 100, f"the story centres the same card, ring included ({_sp})")



# --- Round 15: leaderboard saved copy (lbsnap) ---
import json as _js, time as _tm
import lbsnap
_rows = [{"ticker": "AAA", "score": 7.5, "head": "Profit backed by cash", "level": "green", "oe_ni": float("nan"),
          "red": 0, "amber": 1, "mcap": np.float64(3e11), "m": None},
         {"ticker": "BBB", "score": 5.0, "head": "Mixed", "level": "amber", "oe_ni": 0.9, "red": 1, "amber": 0},
         {"ticker": "CCC", "error": "rate limited"}]
_txt = lbsnap.export(_rows, "v1", _tm.time() - 60, 3)
_d = _js.loads(_txt)
ok(_d["complete"] and len(_d["rows"]) == 2 and _d["rows"][0]["oe_ni"] is None and _d["rows"][0]["mcap"] == 3e11,
   "the saved copy keeps only scored companies and writes NaN as null (strict JSON)")
ok(_js.loads(lbsnap.export(None, "v1", 0, 3))["complete"] is False, "no copy is marked complete before a full run")
_got = lbsnap.load(_txt, "v1", {"AAA", "BBB", "CCC"})
ok(_got is not None and [r["ticker"] for r in _got[0]] == ["AAA", "BBB"], "a fresh copy for this model loads")
ok(lbsnap.load(_txt, "v2", {"AAA", "BBB", "CCC"}) is None, "a copy from another score model is ignored")
ok(lbsnap.load(_txt, "v1", {"AAA", "BBB", "CCC"}, now=_tm.time() + 4 * 86400) is None, "a copy over 3 days old is ignored")
ok(lbsnap.load(_txt, "v1", {"AAA", "XXX", "YYY", "ZZZ", "QQQ"}) is None,
   "a copy covering under half of today's list is ignored")
_g2 = lbsnap.load(_txt, "v1", {"AAA", "BBB"})
ok(_g2 is not None and {r["ticker"] for r in _g2[0]} == {"AAA", "BBB"}, "companies no longer listed are dropped")
ok(lbsnap.load("not json", "v1", {"AAA"}) is None and lbsnap.load('{"version": "v1"}', "v1", {"AAA"}) is None,
   "a broken copy is ignored")
_bad = _js.dumps({**_d, "rows": [{**_d["rows"][0], "score": 42}, _d["rows"][1]]})
ok(lbsnap.load(_bad, "v1", {"AAA", "BBB"}) is not None and len(lbsnap.load(_bad, "v1", {"AAA", "BBB"})[0]) == 1,
   "rows with an impossible score are dropped")


# --- Round 16: the fast SEC fact reader keeps the old rules ---
_f = {"units": {"USD": [
    {"start": "2023-01-01", "end": "2023-12-31", "val": 100, "form": "10-K", "filed": "2024-02-10"},
    {"start": "2023-01-01", "end": "2023-12-31", "val": 110, "form": "10-K", "filed": "2025-02-10"},  # restated
    {"start": "2024-01-01", "end": "2024-12-29", "val": 200, "form": "10-K", "filed": "2025-02-10"},  # 52-week year
    {"start": "2024-07-01", "end": "2024-12-29", "val": 90, "form": "10-K", "filed": "2025-02-10"},   # half year
    {"start": "2024-01-01", "end": "2024-09-30", "val": 150, "form": "10-Q", "filed": "2024-10-30"},  # not annual
    {"start": "2022-01-01", "end": "2022-12-31", "val": 70, "form": "20-F", "filed": "2023-04-01"}]},
    }
_f["units"]["EUR"] = [{"start": "2024-01-01", "end": "2024-12-31", "val": 999, "form": "10-K", "filed": "2025-02-10"}]
_a = fx._xbrl_annual(_f, True, "USD")
ok(_a is not None and list(_a.index.strftime("%Y-%m-%d")) == ["2022-12-31", "2023-12-31", "2024-12-29"]
   and list(_a.values) == [70.0, 110.0, 200.0] and _a.dtype == float,
   "annual facts: 12-month periods only, the latest filing wins, 20-F counts, 10-Q doesn't")
ok(fx._xbrl_annual(_f, True, "JPY") is None, "a currency the company didn't use gives nothing")
_d = fx._durations(_f, "USD")
ok(_d is not None and len(_d) == 5 and _d[(pd.Timestamp("2023-01-01"), pd.Timestamp("2023-12-31"))] == 110.0,
   "every reported period kept for the latest twelve months, restatements winning")

# Round 17: a sector from the SEC's industry code, for companies Yahoo has no profile for
ok([fx.sic_sector(c) for c in (3674, 2834, 4813, 1311, 6798, 6021, 5331, 4911, 2080, None, 9999)] ==
   ["Tech", "Healthcare", "Communication", "Energy", "Real estate", "Financials", "Consumer cyclical", "Utilities",
    "Consumer staples", None, None], "SEC industry codes map to the leaderboard's sectors")

ok(not fx.sic_is_financial(6324) and fx.sic_is_financial(6331) and fx.sic_is_financial(6021)
   and fx.sic_sector(6324) == "Healthcare",
   "health plans (UnitedHealth, SIC 6324) are scored like other healthcare companies, not as insurers")

ok(fx.financial_kind(None, None, 6311) == "Life insurer" and fx.financial_kind("Financial Services", "Insurance - Life")
   == "Life insurer" and fx.financial_kind(None, None, 6331) == "Insurer",
   "life insurers are told apart from car and home insurers (the claims test doesn't fit them)")

# Round 18: a score out of 10 for banks and REITs, from their own numbers
_ix = pd.to_datetime(["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"])
_bm = pd.DataFrame({"net_income": [10e9, 12e9, 14e9, 15e9], "equity": [100e9, 105e9, 110e9, 115e9],
                    "total_assets": [1200e9, 1250e9, 1300e9, 1350e9], "dividends": [-3e9, -3.5e9, -4e9, -4.5e9],
                    "revenue": [40e9, 44e9, 48e9, 50e9], "da": [1e9] * 4, "shares": [3e9] * 4}, index=_ix)
_ex = {"net_interest_income": pd.Series([25e9, 28e9, 30e9, 31e9], index=_ix),
       "noninterest_expense": pd.Series([24e9, 25e9, 26e9, 27e9], index=_ix),
       "noninterest_income": pd.Series([15e9, 16e9, 18e9, 19e9], index=_ix),
       "provision": pd.Series([2e9, 2e9, 2.2e9, 2.1e9], index=_ix),
       "loans": pd.Series([600e9, 620e9, 640e9, 660e9], index=_ix),
       "deposits": pd.Series([900e9, 920e9, 940e9, 960e9], index=_ix)}
_fs = fx.financial_score(_bm, fx.financial_view(_bm, "Bank", _ex), "Bank")
ok(_fs is not None and 5 <= _fs["score"] <= 10 and abs(sum(p["max"] for p in _fs["parts"]) - 10) < 0.05,
   f"a healthy bank scores out of 10 from its own numbers ({_fs and _fs['score']})")
_weak = _bm.assign(net_income=[1e9, 0.5e9, -2e9, 0.3e9])
_ws = fx.financial_score(_weak, fx.financial_view(_weak, "Bank", {**_ex, "provision": _ex["provision"] * [1, 1, 3, 3]}),
                         "Bank")
ok(_ws is not None and _ws["score"] < _fs["score"] - 2, "a bank with thin returns and rising credit losses scores lower")
ok(fx.financial_score(_bm, fx.financial_view(_bm, "Financial", None), "Financial") is None
   and fx.financial_score(_bm, fx.financial_view(_bm, "Bank", None), "Bank") is None,
   "no score from returns and capital alone (a broker, or a bank whose filings lack its own lines)")
ok(fx.financial_score(_bm, fx.financial_view(_bm, "Life insurer", {"premiums": _ex["loans"] / 10,
                                                                   "claims": _ex["loans"] / 9}), "Life insurer") is None,
   "a life insurer gets no score rather than one from the car-insurance claims test")
ok(fx.financial_score(_bm.iloc[:1], {"rows": [], "checks": []}, "Bank") is None,
   "no score when there's too little to measure")

# Round 19: the one-page PDF
import pdfsummary  # noqa: E402
_pdf = pdfsummary.one_pager({"company": "Test Co", "ticker": "TST", "url": "https://x", "score": 7.2, "band": "Solid",
                             "level": "green", "head": "Cash-backed", "sub": "Profit turns into cash.",
                             "flags": [("red", "Receivables", "Rising faster than sales.")],
                             "numbers": [("Revenue, latest year", "$1.0B")], "classic": [("Altman Z-Score", "3.1", "Safe")]})
ok(_pdf[:5] == b"%PDF-" and _pdf.count(b"/Type /Page\n") + _pdf.count(b"/Type /Page ") + _pdf.count(b"/Type /Page>") >= 1
   and len(_pdf) < 200_000, f"the one-page PDF builds ({len(_pdf):,} bytes)")
ok(b"/FontFile2" in _pdf and b"CIDFontType2" in _pdf, "the PDF embeds TrueType fonts (no font-type mismatch)")

# Year-over-year pills: losses and sign flips described in words, quiet lines left out
_yy = pd.DataFrame({"revenue": [100.0, 110.0], "net_income": [-5.0, 8.0], "owner_earnings": [6.0, -2.0],
                    "receivables": [10.0, 14.0], "inventory": [20.0, 20.02], "shares": [100.0, 95.0],
                    "gross_margin": [0.40, 0.42], "long_term_debt": [50.0, 70.0]},
                   index=pd.to_datetime(["2024-12-31", "2025-12-31"]))
_y = fx.yoy_changes(_yy)
_d = {n: (t, tone) for n, t, tone in _y["items"]}
ok(_y["label"] == "FY2025 vs FY2024" and _d["Net income"] == ("turned positive", "good")
   and _d["Owner earnings"] == ("turned negative", "bad") and "faster than sales" in _d["Receivables"][0]
   and "Inventory" not in _d and _d["Share count"][1] == "good" and _d["Long-term debt"][1] == "bad"
   and _d["Gross margin"] == ("+2.0 pts", "good"), f"year-over-year changes read right ({_y})")
ok(fx.yoy_changes(_yy.iloc[:1]) is None, "no year-over-year line with a single year")

# PDF: crowded page stays on one page, chart and minimal data both build
_many = pdfsummary.one_pager({"ticker": "T", "score": 4.0, "band": "Mixed", "level": "amber", "head": "h", "sub": "s",
                              "flags": [("red", "Flag " * 10, "Detail " * 40)] * 6,
                              "numbers": [("n", "$1B")] * 12, "bars": [("FY24", 5e9, -1e9), ("FY25", -2e9, 3e9)]})
ok(_many.count(b"/Type /Page\n") + _many.count(b"/Type /Page ") + _many.count(b"/Type /Page>") <= 1,
   "a crowded PDF still fits one page")
ok(len(pdfsummary.one_pager({"ticker": "X"})) > 5000, "the PDF builds from almost nothing")

# --- January 2027 accuracy round: the filing's figure replaces Yahoo's where they differ unexplained ------------
ci = pd.DatetimeIndex(["2023-12-31", "2024-12-31", "2025-12-31"])
yc2 = pd.DataFrame({"revenue": [100e9, 110e9, 120e9], "net_income": [10e9, 11e9, 12e9], "ocf": [14e9, 15e9, 16e9],
                    "capex": [-5e9, -9.2e9, -6e9], "total_assets": [200e9, 210e9, 220e9],
                    "shares": [2.0e9, 1.98e9, 1.96e9]}, index=ci)  # 2024 CapEx includes a $3.7B acquisition
sc2 = pd.DataFrame({"revenue": [100e9, 110e9, 120e9], "net_income": [10e9, 11e9, 12e9], "ocf": [14e9, 15e9, 17e9],
                    "capex": [5e9, 5.5e9, 6e9], "total_assets": [200e9, 210e9, 220e9],
                    "shares": [1.0e9, 0.99e9, 0.98e9], "net_income_disc": [np.nan, np.nan, 0.8e9]}, index=ci)
f2, r2 = fx.reconcile(yc2, sc2)
ok(f2.at[ci[1], "capex"] == -5.5e9 and r2["years"][ci[1]]["capex"] == "corrected",
   "Yahoo CapEx that folds in an acquisition is replaced by the filing's property spending")
ok(f2.at[ci[2], "ocf"] == 16e9 and r2["years"][ci[2]]["ocf"] == "differs",
   "in a divestiture year the operating cash flow is compared but not replaced")
ok(list(f2["shares"]) == [1.0e9, 0.99e9, 0.98e9], "a share count off by a split factor in every year takes the filing's row")
ok(any(x["item"] == "shares" for x in r2["corrected"]), "the share correction is recorded")
lv2, ln2 = fx.data_check_summary(r2, list(ci))
ok(lv2 == "amber" and "now use the filing's" in ln2 and "capex" in ln2 and "share count" in ln2
   and "1 of 15 key figures differ" in ln2, f"summary line reports corrections and what still differs: {ln2}")
m2 = fx.compute_metrics(f2.assign(**{c: np.nan for c in ("da", "sbc", "change_wc") if c not in f2}), "total") \
    if False else None
yc3 = yc2.copy(); yc3.loc[ci[1], "capex"] = -5.52e9  # within 2%: untouched
f3, r3 = fx.reconcile(yc3, sc2.assign(shares=[2.0e9, 1.98e9, 1.96e9]))
ok(f3.at[ci[1], "capex"] == -5.52e9 and not any(x["item"] == "capex" for x in r3["corrected"]),
   "a figure within 2% of the filing keeps Yahoo's number")
ok(list(f3["shares"]) == [2.0e9, 1.98e9, 1.96e9], "matching share counts are left alone")
ok(fx.data_check_summary(r3, list(ci))[0] == "amber" or "now use" not in fx.data_check_summary(r3, list(ci))[1],
   "no correction, no correction wording")

_f4, _r4 = fx.reconcile(yc2.assign(shares=[741e6, 732e6, 722e6]), sc2.assign(shares=[741.0, 732.0, 722.0]))
ok(list(_f4["shares"]) == [741e6, 732e6, 722e6], "a filing that tags shares in millions never replaces the real count")
_f5, _ = fx.reconcile(yc2.assign(shares=[4.5e9, 4.4e9, 4.3e9]), sc2.assign(shares=[0.45e9, 4.4e9, 4.3e9]))
ok(list(_f5["shares"]) == [4.5e9, 4.4e9, 4.3e9], "one old pre-split year in the filing doesn't replace the row")

_f7, _r7 = fx.reconcile(yc2, sc2.assign(capex=[5e9, 5.5e9, np.nan]))
ok(_f7.at[ci[1], "capex"] == -9.2e9 and not any(x["item"] == "capex" for x in _r7["corrected"]),
   "an item the filing lacks for one year isn't corrected in the others (no mixed definitions in one trend)")
_other = sc2.assign(revenue=[60e9, 64e9, 70e9], net_income=[4e9, 5e9, 6e9], ocf=[7e9, 8e9, 9e9], capex=[2e9, 2e9, 3e9],
                    total_assets=[90e9, 95e9, 99e9])
_f6, _r6 = fx.reconcile(yc2, _other)
ok(_f6.at[ci[1], "capex"] == -9.2e9 and not _r6["corrected"] and list(_f6["shares"]) == list(yc2["shares"]),
   "when most figures disagree (another registrant or accounting basis) nothing is swapped")

# SEC D&A: the fullest total per year, not the first tag found (Valero tags $45M under DepreciationAndAmortization)
def _facts(tag_vals):
    g = {}
    for tag, vals in tag_vals.items():
        g[tag] = {"units": {"USD": [{"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K",
                                     "fy": y, "fp": "FY", "filed": f"{y}-02-20", "accn": f"0000-{y}"}
                                    for y, v in vals.items()]}}
    return {"facts": {"us-gaap": g}}
_base = {"NetIncomeLoss": {2024: 8e9, 2025: 9e9, 2026: 10e9},
         "NetCashProvidedByUsedInOperatingActivities": {2024: 11e9, 2025: 12e9, 2026: 13e9},
         "Revenues": {2024: 100e9, 2025: 110e9, 2026: 120e9}}
_vi, _vb, _vc = fx.statements_from_companyfacts(_facts({**_base, "DepreciationAndAmortization": {2024: 45e6, 2025: 43e6, 2026: 45e6},
                                                        "DepreciationAmortizationAndAccretionNet": {2024: 2.47e9, 2025: 2.70e9, 2026: 2.77e9}}))
_vf = fx.build_financials(_vi, _vb, _vc)
ok(abs(_vf["da"].iloc[-1] - 2.77e9) < 1e6 and abs(_vf["da"].iloc[0] - 2.47e9) < 1e6,
   f"SEC D&A takes the cash-flow total, not a narrow piece tagged with a broad name ({list(_vf['da'])})")
_ai, _ab, _ac = fx.statements_from_companyfacts(_facts({**_base, "Depreciation": {2024: 1e9, 2025: 1.1e9, 2026: 1.2e9},
                                                        "AmortizationOfIntangibleAssets": {2024: 3e9, 2025: 3e9, 2026: 3e9}}))
ok(abs(fx.build_financials(_ai, _ab, _ac)["da"].iloc[-1] - 4.2e9) < 1e6,
   "depreciation plus intangible amortisation still adds up when there's no total (Broadcom)")

_mfacts = _facts(_base)
_mfacts["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [
    {"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY",
     "filed": f"{y}-02-20", "accn": f"0000-{y}"} for y, v in {2024: 741.0, 2025: 732.0, 2026: 722.0}.items()]}}
_mi, _mb, _mc = fx.statements_from_companyfacts(_mfacts)
_mf = fx.build_financials(_mi, _mb, _mc)
ok(abs(_mf["shares"].iloc[-1] - 722e6) < 1, f"a share count tagged in millions is scaled to shares ({list(_mf['shares'])})")

# Share count in thousands, caught through reported EPS (Vale); a genuinely small count is left alone (NVR)
def _eps_facts(shares, eps, ni):
    f = _facts({**_base, "NetIncomeLoss": ni})
    g = f["facts"]["us-gaap"]
    g["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [
        {"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY",
         "filed": f"{y}-02-20", "accn": f"0000-{y}"} for y, v in shares.items()]}}
    g["EarningsPerShareDiluted"] = {"units": {"USD/shares": [
        {"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY",
         "filed": f"{y}-02-20", "accn": f"0000-{y}"} for y, v in eps.items()]}}
    return fx.build_financials(*fx.statements_from_companyfacts(f))
_vt = _eps_facts({2024: 4_300_000, 2025: 4_280_000, 2026: 4_270_000}, {2024: 1.86, 2025: 2.10, 2026: 2.34},
                 {2024: 8e9, 2025: 9e9, 2026: 10e9})
ok(abs(_vt["shares"].iloc[-1] - 4.27e9) < 1e3, f"a share count tagged in thousands is scaled ({list(_vt['shares'])})")
_nv = _eps_facts({2024: 3_300_000, 2025: 3_250_000, 2026: 3_200_000}, {2024: 484.8, 2025: 553.8, 2026: 625.0},
                 {2024: 1.6e9, 2025: 1.8e9, 2026: 2.0e9})
ok(abs(_nv["shares"].iloc[-1] - 3.2e6) < 1, "a genuinely small share count (NVR, ~3 million) is left alone")

# Currency from revenue: a single loose hit in an old currency doesn't win (Diageo moved from GBP to USD)
_rv = pd.Series([20.555e9, 20.269e9, 20.245e9], index=pd.to_datetime(["2023-06-30", "2024-06-30", "2025-06-30"]))
ok(fx.match_currency({"GBP": {"2022-06-30": 22.448e9, "2023-06-30": 23.515e9},
                      "USD": {"2023-06-30": 28.27e9, "2024-06-30": 27.891e9, "2025-06-30": 27.964e9}}, _rv) is None,
   "one loose revenue hit in a currency the filer dropped doesn't set the currency")
ok(fx.match_currency({"TWD": {"2024-12-31": 2.894e12, "2025-12-31": 3.809e12}, "USD": {"2025-12-31": 1.2e11}},
                     pd.Series([2.89e12, 3.81e12], index=pd.to_datetime(["2024-12-31", "2025-12-31"]))) == "TWD",
   "a close revenue match picks the currency")

# ADRs: a whole-number share gap for a foreign filer is the depositary ratio, not a split error (TSMC: 1 ADR = 5)
_adr = yc2.assign(shares=[5.186e9, 5.186e9, 5.187e9])
_fa, _ra = fx.reconcile(_adr, sc2.assign(shares=[25.93e9, 25.93e9, 25.93e9]), foreign=True)
ok(list(_fa["shares"]) == [5.186e9, 5.186e9, 5.187e9], "a foreign filer's ADR share count is kept")
# A split error fixed from the filing also rescales a year the filing doesn't cover, so no fake buyback appears
_yx = pd.concat([yc2, yc2.iloc[[-1]].set_axis([yc2.index[-1] + pd.Timedelta(days=365)])]).assign(
    shares=[2.08e9, 2.06e9, 2.04e9, 2.03e9])
_fb, _ = fx.reconcile(_yx, sc2.assign(shares=[1.04e9, 1.03e9, 1.02e9]))
ok(abs(_fb["shares"].iloc[-1] - 1.015e9) < 1e7, f"an uncovered year gets the same split factor ({list(_fb['shares'])})")

# Mixed history: real counts in older years, millions in recent ones (McDonald's from 2021)
_mx = _facts({**_base, "NetIncomeLoss": {2022: 7.5e9, 2023: 6.2e9, 2024: 8.5e9, 2025: 8.2e9, 2026: 8.6e9},
              "Revenues": {2022: 23e9, 2023: 23e9, 2024: 25e9, 2025: 26e9, 2026: 26e9},
              "NetCashProvidedByUsedInOperatingActivities": {y: 9e9 for y in range(2022, 2027)}})
_g = _mx["facts"]["us-gaap"]
_g["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [
    {"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY",
     "filed": f"{y}-02-20", "accn": f"0000-{y}"} for y, v in {2022: 750_100_000, 2023: 741.3, 2024: 732.3,
                                                             2025: 721.9, 2026: 716.4}.items()]}}
_g["EarningsPerShareDiluted"] = {"units": {"USD/shares": [
    {"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY",
     "filed": f"{y}-02-20", "accn": f"0000-{y}"} for y, v in {2022: 10.0, 2023: 8.33, 2024: 11.56,
                                                             2025: 11.39, 2026: 11.95}.items()]}}
_mi, _mb, _mc = fx.statements_from_companyfacts(_mx)
_msh = [float(v) for v in pd.to_numeric(_mi.loc[[i for i in _mi.index if "hare" in i][0]], errors="coerce").dropna()]
ok(all(7e8 < v < 8e8 for v in _msh), f"a share count that switches to millions partway is scaled year by year ({_msh})")

# No EPS: the year-end shares outstanding show the count is in thousands (Vale)
_vf = _facts({**_base, "NetIncomeLoss": {2024: 8e9, 2025: 9e9, 2026: 10e9}})
_g = _vf["facts"]["us-gaap"]
_g["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [
    {"start": f"{y - 1}-01-01", "end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY",
     "filed": f"{y}-02-20", "accn": f"0000-{y}"} for y, v in {2024: 4_300_000, 2025: 4_280_000, 2026: 4_270_000}.items()]}}
_g["CommonStockSharesOutstanding"] = {"units": {"shares": [
    {"end": f"{y - 1}-12-31", "val": v, "form": "10-K", "fy": y, "fp": "FY", "filed": f"{y}-02-20"}
    for y, v in {2025: 4_279_000_000, 2026: 4_268_000_000}.items()]}}
_vo = fx.build_financials(*fx.statements_from_companyfacts(_vf))
ok(abs(_vo["shares"].iloc[-1] - 4.27e9) < 1e3, f"shares in thousands caught from year-end shares outstanding ({list(_vo['shares'])})")

# Receivables several times the filing's trade receivables (PayPal counts customer funds and loans)
_rc = yc2.assign(receivables=[37e9, 40e9, 39e9], shares=[1.0e9, 0.99e9, 0.98e9])
_f8, _r8 = fx.reconcile(_rc, sc2.assign(receivables=[0.96e9, 1.07e9, 0.84e9]))
ok(list(_f8["receivables"]) == [0.96e9, 1.07e9, 0.84e9] and any(x["item"] == "receivables" for x in _r8["corrected"]),
   "receivables inflated by customer funds take the filing's trade receivables")
_f9, _ = fx.reconcile(_rc.assign(receivables=[1.5e9, 1.6e9, 1.7e9]), sc2.assign(receivables=[1.0e9, 1.1e9, 1.2e9]))
ok(list(_f9["receivables"]) == [1.5e9, 1.6e9, 1.7e9], "an ordinary definition gap in receivables is left alone")
_fc, _ = fx.reconcile(_rc.assign(receivables=[17.9e9, 18.8e9, 18.9e9]), sc2.assign(receivables=[8.9e9, 9.3e9, 9.3e9]))
ok(list(_fc["receivables"]) == [8.9e9, 9.3e9, 9.3e9], "a finance arm's loans (Caterpillar, 2x trade receivables) are dropped")
_fv, _ = fx.reconcile(_rc.assign(receivables=[11.7e9, 15.6e9, 14.6e9]), sc2.assign(receivables=[27.3e9, 35.2e9, 36.5e9]))
ok(list(_fv["receivables"]) == [27.3e9, 35.2e9, 36.5e9], "a receivables line Yahoo splits (CVS) takes the filing's total")
_fd, _ = fx.reconcile(_rc.assign(receivables=[4.4e9, 4.1e9, 4.6e9]), sc2.assign(receivables=[3.1e9, 3.0e9, 1.9e9]))
ok(list(_fd["receivables"]) == [4.4e9, 4.1e9, 4.6e9], "a gap that swings from year to year (a filing tag change) is left alone")
# Revenue is compared but never replaced
_f10, _r10 = fx.reconcile(yc2.assign(revenue=[20e9, 20.3e9, 20.2e9]), sc2.assign(revenue=[27.9e9, 28.3e9, 28.0e9]))
ok(list(_f10["revenue"]) == [20e9, 20.3e9, 20.2e9] and not any(x["item"] == "revenue" for x in _r10["corrected"]),
   "revenue that differs from the filing (excise duties) is flagged, not replaced")

# Foreign filers: checked when revenue shows the same currency, even without Yahoo's currency
_yi = pd.DataFrame({pd.Timestamp("2024-12-31"): [2.89e12], pd.Timestamp("2025-12-31"): [3.81e12]}, index=["Total Revenue"])
_si = pd.DataFrame({pd.Timestamp("2024-12-31"): [2.894e12], pd.Timestamp("2025-12-31"): [3.809e12]}, index=["Total Revenue"])
ok(fx.same_basis(_yi, _si, "TWD", None), "TSMC-like: TWD filing checked when revenue matches and Yahoo's currency is unknown")
ok(not fx.same_basis(_yi / 32, _si, "TWD", None), "a dollar-vs-TWD pair is not treated as the same basis")
ok(fx.same_basis(_yi, _si, "USD", None) and not fx.same_basis(_yi, _si, "TWD", "USD"),
   "known currencies are compared directly")

# A new holding company with no XBRL of its own: its predecessor's filings (ExxonMobil Holdings -> Exxon Mobil)
_calls = []
_orig_get, _orig_cik = fx._sec_get, fx.sec_cik
class _R:
    def __init__(s, j): s._j, s.content = j, b"{}"
    def json(s): return s._j
def _fake_get(url, ua=None, timeout=30):
    _calls.append(url)
    if "CIK0002115436" in url:
        raise RuntimeError("404 no XBRL yet")
    return _R(_facts({**_base, "DepreciationDepletionAndAmortization": {2024: 1e9, 2025: 1e9, 2026: 1e9}}))
fx._sec_get, fx.sec_cik = _fake_get, lambda t, ua=None: 2115436
try:
    _xi = fx.sec_statements("XOM", "test")[0]
    ok(len(_xi.columns) == 3 and any("CIK0000034088" in u for u in _calls),
       "a new holding company's statements come from its predecessor's filings")
finally:
    fx._sec_get, fx.sec_cik = _orig_get, _orig_cik

print(f"\n{len(FAILS)} failed" if FAILS else "\nall quality checks passed")
sys.exit(1 if FAILS else 0)
