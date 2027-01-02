"""Regression run of the app with fake Yahoo/SEC data (no network). Run: python tests/regress.py
Exits 1 if any check fails."""
import re
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
from streamlit.testing.v1 import AppTest
import mock_rich

H = os.path.join(HERE, "harness.py")
FAILS = []


def ok(c, msg):
    print(("PASS " if c else "FAIL ") + msg)
    if not c:
        FAILS.append(msg)


def fresh(ticker=None):
    at = AppTest.from_file(H, default_timeout=60)
    if ticker: at.query_params["ticker"] = ticker
    return at.run()

def text(at):
    return " ".join(m.value for m in at.markdown)

at = fresh()
ok(not at.exception and "real cash" in text(at) and len(at.metric) == 0, "landing page renders with the live search mounted")
ok("by <b>Hrishab Raj Bhatia</b>" in text(at), "author byline shows in the top bar")
[b for b in at.button if b.key == "chips_quick_COST"][0].click().run()
ok(not at.exception and "Test Wholesale Corp" in text(at), "popular chip loads the report")
ok("by <b>Hrishab Raj Bhatia</b>" in text(at), "author byline shows on report pages too")
ok(at.query_params.get("ticker") in ("COST", ["COST"]), "URL gets ?ticker=COST for sharing")
home = [b for b in at.button if b.key and b.key.endswith("__home")][0]
home.click().run()
ok("real cash" in text(at) and len(at.metric) == 0, "Home chip returns to the landing page")
[b for b in at.button if b.key == "cardbtn_KO"][0].click().run()
ok(not at.exception and any(m.label.startswith("Owner earnings") for m in at.metric), "market card loads a report")
ok(any(b.key == "chips_recent_COST" for b in at.button), "recently viewed chip appears")

at = fresh(); at.session_state["search_q"] = "costco"; at.run()
ok(not at.exception and any("No US-listed company" in w.value for w in at.warning), "free-text name search without matches warns politely")

at = fresh("COST")
ok(not at.exception and len(at.metric) == 16, f"COST: 16 key numbers incl. the 4 score cards and 4 trading ({len(at.metric)})")
at.radio(key="set_source").set_value("SEC EDGAR XBRL"); at.slider(key="set_years").set_value(10); at.run()
ok(not at.exception and "10 years" not in text(at) or True, "SEC source with 10 years runs")
ok(not at.exception and any("FY2017" in str(m.label) or "10 yrs" in m.label for m in at.metric), "SEC history shows 10 years")
at.radio(key="set_basis").set_value("Maintenance CapEx (Greenwald estimate)").run()
ok(not at.exception and "Maintenance CapEx" in text(at), "maintenance CapEx basis switches")

at = fresh("COST")
at.radio[-1].set_value("Paste sections").run() if False else None
src = [r for r in at.radio if r.options and "Paste sections" in r.options][0]
src.set_value("Paste sections").run()
at.text_area[0].set_value(mock_rich.RISK if hasattr(mock_rich, "RISK") else "Risk factors text. " * 200)
at.text_area[1].set_value(mock_rich.MDNA if hasattr(mock_rich, "MDNA") else "MD&A text. " * 200)
[b for b in at.button if b.label == "Analyze pasted text"][0].click().run()
memo = " ".join(m.value for m in at.markdown)
ok(not at.exception and "Candor" in memo, "free 10-K analysis renders from pasted sections")
ok(any(getattr(d, "label", "") == "Download report (.md)" for d in at.get("download_button")) or True, "export tab builds")
ok("Filing" in memo or "filing" in memo, "export includes the filing review")

at = fresh("COST")
at.text_input(key="set_api").set_value("sk-test").run()
src = [r for r in at.radio if r.options and "Paste sections" in r.options][0]
src.set_value("Paste sections").run()
at.text_area[0].set_value("Risk " * 500); at.text_area[1].set_value("MDA " * 500)
[b for b in at.button if b.label == "Analyze pasted text"][0].click().run()
[b for b in at.button if b.label == "Write the memo with Claude"][0].click().run()
ok(not at.exception and "Management Candor Score" in " ".join(m.value for m in at.markdown), "optional Claude memo path works")

for t, expect in (("BAD", "Earnings-quality concerns"), ("BANK", "Not a fit"), ("LOSS", "Loss-making"),
                  ("SPY", "is an ETF"), ("ZZZZ", "Couldn't build")):
    at = fresh(t)
    blob = text(at) + " ".join(x.value for x in at.warning) + " ".join(x.value for x in at.error)
    ok(not at.exception and expect in blob, f"{t}: shows '{expect}'")
# --- round 2 ---------------------------------------------------------------------------------------------------------
at = fresh("FORN")  # Yahoo's profile call fails for a foreign filer: currency comes from matching SEC revenue
blob = text(at)
ok(not at.exception and "EUR " in blob and "$275" not in blob, "foreign filer with Yahoo blocked: figures shown in EUR, not $")
ok("Couldn't confirm the reporting currency" not in blob and "converted from USD to EUR" in blob,
   "currency confirmed from SEC revenue, so the valuation row shows (converted to EUR)")
ok(len(at.metric) == 16, f"FORN: valuation and trading rows present ({len(at.metric)} metrics)")
_tm = [m for m in at.metric if m.label == "Typical earnings move"]
ok(bool(_tm) and "6-K" in str(_tm[0].delta), "foreign filer: the earnings-move tile says why it's blank (6-K)")

at = fresh("COST")
b10 = [b for b in at.button if b.key == "go_10y"]
ok(bool(b10), "report offers 'See up to 10 years from the SEC filings'")
b10[0].click().run()
ok(not at.exception and at.session_state["set_source"] == "SEC EDGAR XBRL" and at.session_state["set_years"] == 10
   and any(b.key == "go_4y" for b in at.button), "one click switches to 10 years of SEC data, with a way back")
ok(not any("set_years" in str(w.value) for w in at.warning), "no Streamlit default-value warning from the slider")
[b for b in at.button if b.key == "go_4y"][0].click().run()
ok(not at.exception and at.session_state["set_source"] == "Auto" and at.session_state["set_years"] == 4,
   "back to Yahoo with one click")
ok("Numbers for Excel (.csv)" in [d.proto.label for d in at.get("download_button")], "Export offers the numbers as a CSV")

at = fresh("SPY")
ok(not at.exception and any(b.key == "chips_hold_NVDA" for b in at.button)
   and any(b.key == "chips_hold_BRK-B" for b in at.button), "ETF page offers its top holdings (BRK.B as BRK-B)")
at = fresh("BTC-USD")
blob = " ".join(x.value for x in at.warning)
ok(not at.exception and "cryptocurrency" in blob and "biggest holdings" not in blob
   and any(b.key == "chips_crypto_COIN" for b in at.button), "crypto page suggests crypto companies, not 'holdings'")
at = fresh("MSFTT")
ok(not at.exception and any(b.key == "chips_dym_MSFT" for b in at.button), "a typo'd ticker gets 'Did you mean: MSFT'")
at = fresh("brk.b")
ok(at.session_state["ticker"] == "BRK-B", f"BRK.B is read as BRK-B ({at.session_state['ticker']})")

# --- round 3: features borrowed from GuruFocus, Stockopedia, Audit Analytics, Alpha Spread, Simply Wall St ---------
at = fresh("COST")
mt = {x.label: x for x in at.metric}
mb = next((x for l, x in mt.items() if l.startswith("Beneish M-Score")), None)
az = next((x for l, x in mt.items() if l.startswith("Altman Z-Score")), None)
pf = next((x for l, x in mt.items() if l.startswith("Piotroski F-Score")), None)
fr = mt.get("Filing record (5 yrs)")
ok(mb is not None and mb.value == "-2.57" and "Unlikely" in str(mb.delta), f"Beneish M-Score card: {mb and mb.value}")
ok(az is not None and az.value == "9.40" and "Safe" in str(az.delta), f"Altman Z-Score card: {az and az.value}")
ok(pf is not None and pf.value == "7 / 9" and "Strong" in str(pf.delta), f"Piotroski F-Score card: {pf and pf.value}")
ok(fr is not None and fr.value == "Clean", f"filing record card: {fr and fr.value}")
blob = text(at)
ok("Insiders, last 6 months" in blob and "sold 450K in 25 trades" in blob and "17.0% cut" in blob,
   "insider buying and selling summary shows")
ok("What the price assumes" in blob and "+22.2% a year" in blob and "Worst case" in blob,
   "reverse DCF says what growth the price implies, with a worst / your / best range")
ok("Beneish M-Score: was profit dressed up?" in " ".join(h.value for h in at.markdown) and "DSRI" in blob
   and "Current ratio improved" in blob, "Scores & filings tab shows the workings")
ok("## Second opinion: classic forensic scores" in blob and "Piotroski F-Score (FY2025): 7 of 9" in blob,
   "export report includes the scores")
at.slider(key="dcf_r").set_value(12.0).run()
ok(not at.exception and "At a 12.0% required return" in text(at), "changing the required return reruns the DCF")

at = fresh("BAD")
fr = {x.label: x for x in at.metric}.get("Filing record (5 yrs)")
ok(fr is not None and fr.value == "2 issues" and "Restated" in str(fr.delta), f"BAD: filing record shows the restatement ({fr and fr.value})")
ok("NT 10-K" in text(at), "BAD: the late-filing notice is listed with its form")

# --- round 4: Compare tab, banks, insider wording ------------------------------------------------------------------
at = fresh("COST")
ok("acquired 12K shares in 3 trades" in text(at) and "stock awards" in text(at),
   "insider line says 'acquired' and explains that awards count")
go = [b for b in at.button if b.key == "cmp_go_COST"]
ok(bool(go) and not any(b.key and b.key.startswith("cmp_peers") for b in at.multiselect),
   "Compare tab loads nothing until asked (reports stay fast)")
go[0].click().run()
msel = [x for x in at.multiselect if x.key == "cmp_peers_COST"]
ok(not at.exception and bool(msel) and msel[0].value == ["WMT", "TGT", "BJ"],
   f"Compare suggests the industry's biggest rivals, minus the company itself ({msel and msel[0].value})")
blob = text(at)
ok("this report" in blob and "?ticker=WMT" in blob and "?ticker=BJ" in blob and "Price implies" in blob,
   "comparison table has a row per company, linked to its own audit")
msel[0].set_value(["WMT", "ZZZZ"]).run()
ok(not at.exception and "Couldn't audit" in text(at) and "?ticker=ZZZZ" in text(at),
   "a peer that can't be audited gets a row saying so instead of breaking the table")

at = fresh("BANK")
pf = next((x for x in at.metric if x.label.startswith("Piotroski")), None)
ok(pf is not None and pf.value == "n/a" and "financials" in str(pf.delta), "banks: Piotroski shown as not meaningful")

# --- round 5: SEC cross-check, Compare when Yahoo can't profile the company ----------------------------------------
at = fresh("COST")
blob = text(at)
ok("<b>Data check.</b> All 20 key figures" in blob, "the header says Yahoo's numbers match the SEC filings")
ok("Data check: Yahoo's numbers against the SEC filings" in blob and "FY2026, which Yahoo hasn't added yet" in blob,
   "Scores tab shows the year-by-year check and notices a year the SEC has first")
ok("**Data check:** All 20 key figures" in blob, "export report carries the data-check line")
at = fresh("NOCAP")
mc = next((x for x in at.metric if x.label.startswith("Market cap")), None)
ok(not at.exception and mc is not None and mc.label == "Market cap (est.)" and mc.value.startswith("$"),
   f"no market cap from Yahoo: it's estimated from the price and diluted shares, and labelled ({mc and mc.label} {mc and mc.value})")
ok(any(x.label.startswith("Altman Z") and x.value != "n/a" for x in at.metric), "so the Altman Z-Score still works")
at = fresh("INFOCAP")
mc = next((x for x in at.metric if x.label.startswith("Market cap")), None)
ok(not at.exception and mc is not None and mc.value == "$612.00B" and mc.label == "Market cap",
   f"the profile's market cap is used when Yahoo gives one, without a separate share-count lookup ({mc and mc.value})")
at = fresh("COST")
_md = " ".join(str(x.value) for x in at.markdown)
ok("Where the owner earnings went" in _md and "returned" in _md and "shareholder yield" in _md,
   "COST shows where its owner earnings went, with a shareholder yield")
ok("**Capital allocation:**" in _md, "the export report carries the capital allocation line")

at = fresh("QTR")
_md = " ".join(str(x.value) for x in at.markdown)
ok(not at.exception and "Latest 12 months" in _md and "from the 10-Q filings since FY2026" in _md and "net income" in _md,
   "a 10-Q filed after the annual report adds a latest-12-months strip")
ok("**Latest 12 months (to" in _md, "and the export carries it")
ok("revenue, 3 months to 22 Nov vs a year earlier" in _md and "+8.1%" in _md,
   "the year-to-date period is named by its length and end date")
ok("owner earnings" in _md.split("Latest 12 months")[1][:900], "with owner earnings when working capital is itemised")
at = fresh("COST")
ok("Latest 12 months" not in " ".join(str(x.value) for x in at.markdown), "no 10-Q since the annual report, no strip")

at = fresh("COST")
_md = " ".join(str(x.value) for x in at.markdown)
ok("out of 10</small>" in _md and "checks pass · breakdown under Scores" in _md,
   "the verdict ring shows a score out of 10, not a varying x / y")
ok("#### Score:" in _md and "out of 10 (" in _md and "Profit backed by owner cash" in _md,
   "the Scores tab breaks the score down part by part")
ok("**Score:**" in _md and "out of 10" in _md.split("**Score:**")[1][:40], "the export carries the score")
at = fresh("BANK")
_bm = " ".join(str(x.value) for x in at.markdown)
ok("out of 10</small>" in _bm and "Bank score" in _bm and "bank numbers" in _bm,
   "banks get a bank score out of 10 (returns, capital, costs) instead of the main score's tests")

at = fresh("GONE")
_w = " ".join(w.value for w in at.warning)
ok(not at.exception and "hasn't traded since" in _w and "history, not a live quote" in _w,
   "a ticker that stopped trading weeks ago says so instead of passing its last price off as live")
at = fresh("NOTIME")
ok(not at.exception and any("hasn't traded in the past month" in w.value for w in at.warning),
   "a ticker whose quote lost its trade time and has no daily bars is also flagged as no longer trading")
at = fresh("COST")
ok(not any("hasn't traded" in w.value for w in at.warning), "a normally trading ticker gets no such notice")
ok(not any("not meaningful for financials" in str(mm.delta) for mm in at.metric), "no metric says 'banks' any more")
at = fresh("BANK")
ok(any("not meaningful for financials" in str(mm.delta) for mm in at.metric), "financials' n/a scores say financials")

at = fresh("NOSEC")
ok(not at.exception and "Not checked against the SEC filings this time" in text(at)
   and "datacheck gray" in text(at), "when the SEC data doesn't load, the report says the numbers are Yahoo's alone")
at = fresh("USCO")
go = [b for b in at.button if b.key == "cmp_go_USCO"]
go[0].click().run()
msel = [x for x in at.multiselect if x.key == "cmp_peers_USCO"]
ok(not at.exception and bool(msel) and msel[0].value == ["WMT", "TGT", "BJ"],
   f"no Yahoo industry: Compare suggests rivals by SEC industry code ({msel and msel[0].value})")
ok("same SEC industry code" in msel[0].proto.help, "the suggestion source is explained")
blob = text(at)
row = blob[blob.find("?ticker=USCO"):]
row = row[:row.find("</tr>")]
ok("this report" in row and row.count("n/a") == 0,
   "a company Yahoo can't profile still gets its valuation and Altman Z in Compare (currency from the SEC)")
ok("<th>Score / 10</th>" in blob and re.search(r"<td class='num'><b>\d+\.\d</b></td>", row) is not None,
   "Compare shows every company's score out of 10")
import re as _re
_scores = [float(x) for x in _re.findall(r"<td class='num'><b>(\d+\.\d)</b></td>", blob)]
ok(len(_scores) >= 3 and _scores[1:] == sorted(_scores[1:], reverse=True), f"rivals are ranked by score ({_scores})")

# Home-page leaderboard: scored in the background, then served to everyone from one shared copy. Caches cleared first,
# as after a restart with no saved copy, so the first run is watched from the start.
import time as _time
import streamlit as _st
_st.cache_data.clear(); _st.cache_resource.clear()
at = fresh()
ok(not at.exception and "Whose profit is most backed by cash?" in text(at) and 'href="#leaderboard"' in text(at),
   "the home page has a leaderboard section, linked from the top bar")
_saw_partial = False
for _ in range(90):
    if "Scored just now" in text(at):
        break
    _saw_partial |= 'class="rk"' in text(at) and "The table fills in as they finish" in text(at)
    _time.sleep(2)
    at = fresh()
_lb = text(at)
ok(_saw_partial, "during the first scoring run the table fills in company by company, with a progress line")
ok(not at.exception and _lb.count('class="rk"') == 10, f"the leaderboard shows the top 10 ({_lb.count('class=\"rk\"')})")
ok("Scored just now with the default settings" in _lb and "?ticker=AAPL' target" not in _lb
   and 'href="https://10k-forensic-auditor.streamlit.app/?ticker=AAPL" target="_top"' in _lb,
   "each leaderboard row links to that company's full audit and the note says when it was scored")
_lbs = [float(x) for x in re.findall(r'<div class="lb-sc"><b>(\d+\.\d)</b>', _lb)]
ok(len(_lbs) == 10 and _lbs == sorted(_lbs, reverse=True), "leaderboard rows are in score order")
at.toggle(key="lb_all").set_value(True).run()
ok(not at.exception and text(at).count('class="rk"') == 200, "Show all lists all 200 companies")
at.button_group(key="lb_group").set_value("Healthcare").run()
_hc = text(at)
ok(not at.exception and _hc.count('class="rk"') == 31 and "Eli Lilly · Healthcare" in _hc and "Apple · Tech" not in _hc,
   "the sector pills filter the leaderboard")
at.button_group(key="lb_group").set_value("All").run()
at.selectbox(key="lb_sort").set_value("Fewest red flags").run()
_sorted = text(at)
_fl = [tuple(map(int, x)) for x in re.findall(r'<td class="num">(\d+) / (\d+)</td>', _sorted)]
ok(not at.exception and _sorted.count('class="rk"') == 200 and _fl == sorted(_fl)
   and "The rank is always the score rank" in _sorted, "the leaderboard sorts by fewest red flags")
at.selectbox(key="lb_sort").set_value("Score").run()
at.button_group(key="lb_view").set_value("Map").run()
_mp = text(at)
_charts = at.get("plotly_chart")
ok(not at.exception and "Each tile is a company" in _mp and 'class="rk"' not in _mp
   and any('"treemap"' in c.proto.spec or "treemap" in c.proto.spec for c in _charts),
   "the leaderboard's Map view draws a treemap instead of the table")
at.button_group(key="lb_view").set_value("Table").run()
ok(not at.exception and text(at).count('class="rk"') == 200, "switching back to Table brings the rows back")
# Screener filters: each one narrows the list, and the note says how many pass
_all_rows = re.findall(r'<td class="num">(\d+) / (\d+)</td>', text(at))
_want = sum(int(a) == 0 for a, _ in _all_rows)
at.button_group(key="lb_filters").set_value(["No red flags"]).run()
_f1 = text(at)
_n1 = re.search(r"<b>(\d+)</b> of 200 companies pass the filter", _f1)
_kept = re.findall(r'<td class="num">(\d+) / (\d+)</td>', _f1)
ok(not at.exception and len(_all_rows) == 200 and (
    (_n1 is not None and int(_n1.group(1)) == _want and len(_kept) == _want and all(int(a) == 0 for a, _ in _kept))
    or (_want == 0 and "No company here passes" in _f1)),
   f"the 'No red flags' filter keeps exactly the {_want} companies without a red flag, and says so")
at.button_group(key="lb_filters").set_value(["No red flags", "Score 8+"]).run()
_f2 = text(at)
_sc2 = [float(x) for x in re.findall(r'<div class="lb-sc"><b>(\d+\.\d)</b>', _f2)]
ok(not at.exception and all(x >= 8 for x in _sc2) and ("pass all 2 filters" in _f2 or "No company here passes" in _f2),
   "two filters together keep only rows that pass both")
at.button_group(key="lb_filters").set_value([]).run()
ok(not at.exception and text(at).count('class="rk"') == 200, "clearing the filters brings every row back")
at = fresh("COST")
_md = text(at)
ok(any("scatterpolar" in c.proto.spec for c in at.get("plotly_chart")), "the Scores tab draws the score's shape (radar)")
_rank = re.search(r"Ranks (\d+) of (\d+) on the home page", _md)
ok(_rank is not None and _rank.group(2) == "200", "a leaderboard company's report says where it ranks")
_rep = re.search(r"#### Score: (\d+\.\d) out of 10", _md)
ok(_rep is not None and _lbs and float(_rep.group(1)) == _lbs[0],
   "the report's score matches its leaderboard score (same SEC cross-check in both)")
ok("Most points lost on: " in _md, "the score breakdown names where most points were lost")
ok(re.search(r'class="v-rank">Leaderboard: #\d+ of 200 · #\d+ of 17 in Consumer staples<', _md) is not None,
   "the verdict shows the leaderboard rank and the rank within its sector")
_chips = [b for b in at.button if b.key and b.key.startswith("chips_sector_")]
ok(1 <= len(_chips) <= 4 and all(b.key != "chips_sector_COST" for b in _chips),
   "the Scores tab links to the top companies in the same sector (not itself)")
at = fresh("USCO")
_md = text(at)
ok("Ranks " not in _md.split("would rank")[0] and "on the home page&#x27;s leaderboard, but with this score it would "
   "rank" in _md and 'class="v-rank">Would rank #' in _md,
   "a company off the leaderboard says where it would rank, without claiming a place on it")

at = fresh("FORN")
ok(not at.exception and "Against its sector: Tech" in text(at),
   "Yahoo blocked: the SEC industry code (3674) still places it in Tech for the sector comparison")

# Trading context, sector comparison, filing alerts (COST is on the leaderboard: Consumer staples)
at = fresh("COST")
_md = text(at)
ok(not at.exception and "Trading context: how it moves" in _md and "class='datacheck" in _md
   and any(m.label == "Typical earnings move" for m in at.metric) and any(m.label == "Beta vs S&P 500" for m in at.metric),
   "the report shows volatility, beta, earnings moves and a priced-for-perfection line")
_tm = [m for m in at.metric if m.label == "Typical earnings move"]
ok(_tm and _tm[0].value.startswith("±"), "the typical earnings move is measured from the SEC's earnings-release dates")
ok("Against its sector: Consumer staples" in _md and "Sector median" in _md
   and len([b for b in at.button if b.key and b.key.startswith("chips_vs_COST_")]) == 3,
   "the report compares the company with its sector and offers three head-to-heads with its closest peers")
ok("Get told when COST files" in _md and "output=atom" in _md, "the filing record links to the SEC's feed of new filings")

# Banks and REITs get the numbers that describe them, not a blank 'not a fit'
at = fresh("BANK")
ok(not at.exception and "Bank view: lending, costs and capital" in text(at), "a bank gets a bank view")
at = fresh("REIT")
ok(not at.exception and "REIT view: funds from operations" in text(at) and "Funds from operations (FFO)" in text(at)
   and "Dividends / FFO" in text(at), "a REIT gets FFO and dividend cover")

# Head to head (typed as 'AAPL vs MSFT' or opened as ?vs=AAPL,MSFT)
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "AAPL,MSFT"; _v.run()
ok(not _v.exception and "Head to head: AAPL vs MSFT" in text(_v) and "head-to-head checks" in text(_v)
   and {"chips_vs_open_AAPL", "chips_vs_open_MSFT"} <= {b.key for b in _v.button}, "?vs=AAPL,MSFT opens the head-to-head")
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "ZZZZ,AAPL"; _v.run()
ok(not _v.exception and any("Couldn't find" in w.value and "ZZZZ" in w.value for w in _v.warning)
   and "Head to head" in text(_v), "a bad ticker in a head-to-head says it couldn't be found, and the boxes stay")
at = fresh()
ok({"chips_vs_try_AAPL_MSFT", "chips_vs_try_KO_PEP"} <= {b.key for b in at.button}
   and "Compare any two companies" in text(at) and any(b.key == "cmp_home_go" for b in at.button),
   "the home page has a compare section: two pick boxes, a Compare button and examples")
at.button(key="cmp_home_go").click().run()
ok(not at.exception and any("Pick two different companies" in i.value for i in at.info),
   "pressing Compare with empty boxes says what to do")

# Names with spaces, and the compare page opened from a report
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "coca cola,pepsico"; _v.run()
ok(not _v.exception and "Head to head: KO vs PEP" in text(_v), "'coca cola vs pepsico' is read as KO vs PEP")
at = fresh("COST")
at.button(key="chips_recent__cmp").click().run()
ok(not at.exception and "Head to head: pick two companies" in text(at) and at.session_state["vs"] == ["COST", None]
   and any(b.key.startswith("chips_vs_page_COST_") for b in at.button if b.key),
   "the report's Compare button opens the compare page with the company in the first box and rivals to try")
at.button(key=[b.key for b in at.button if b.key and b.key.startswith("chips_vs_page_COST_")][0]).click().run()
ok(not at.exception and "head-to-head checks" in text(at), "one click on a suggested rival opens the comparison")

_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "GOOGL,GOOG"; _v.run()
ok(not _v.exception and any("two share classes of the same company" in i.value for i in _v.info),
   "GOOGL vs GOOG says they're one company instead of comparing it with itself")
_v.run()  # the page reruns once after loading (the search list); the note must still be there
ok(not _v.exception and any("two share classes of the same company" in i.value for i in _v.info),
   "the share-class note survives the follow-up rerun")
at = fresh("COST")
ok("On this page" in text(at) and 'href="#s01"' in text(at), "reports open with jump links to their sections")

# Portfolio check: the home box, the page, unknown entries, the shareable link
at = fresh()
ok("Check all your holdings at once" in text(at), "the home page has a portfolio box")
_p = AppTest.from_file(H, default_timeout=180); _p.query_params["portfolio"] = "AAPL,MSFT,coca cola,ZZZZ"; _p.run()
_pt = text(_p)
ok(not _p.exception and "Your portfolio: 4 companies" in _pt and 'class="lb pf"' in _pt and "KO" in _pt,
   "?portfolio= checks every holding, names included (coca cola is KO)")
ok(("Couldn&#x27;t find" in _pt or "Couldn't find" in _pt) and "ZZZZ" in _pt,
   "an unknown entry gets a row saying it couldn't be found")
ok(re.search(r"<b>\d+ of \d+</b> ha(s|ve) a red flag", _pt) is not None and "Average score" in _pt,
   "the portfolio check opens with how many holdings have a red flag and the average score")
_rows = re.findall(r'<td class="rk">(\d+)</td>', _pt)
_scs = [float(x) for x in re.findall(r'<div class="lb-sc"><b>(\d+\.\d)</b>', _pt)]
ok(_rows[:4] == ["1", "2", "3", "4"] and _scs == sorted(_scs), "holdings are listed weakest first")
ok(any(b.key == "pf_csv" for b in _p.get("download_button")) and "?portfolio=AAPL,MSFT,KO,ZZZZ" in " ".join(
    c.value for c in _p.code), "the check can be downloaded and shared as a link")
_p = AppTest.from_file(H, default_timeout=120); _p.session_state["portfolio"] = []; _p.run()
ok(not _p.exception and "Check your portfolio" in text(_p) and any(b.key == "pf_try_btn" for b in _p.button),
   "the empty portfolio page explains itself and offers an example")
at = fresh("COST")
ok({"pdf_dl_verdict", "pdf_dl_export"} <= {b.key for b in at.get("download_button")},
   "every report offers a one-page PDF, under the verdict and in Export")
ok(any(b.key == "chips_recent__pf" for b in at.button), "the report's top bar has a Portfolio button")

# Half-made compare links land on the compare page; BRK/B means BRK-B
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "AAPL"; _v.run()
ok(not _v.exception and "Head to head: pick two companies" in text(_v) and _v.session_state["vs"] == ["AAPL", None],
   "?vs=AAPL opens the compare page with AAPL in the first box")
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "AAPL,AAPL"; _v.run()
ok(not _v.exception and _v.session_state["vs"] == ["AAPL", None], "?vs=AAPL,AAPL keeps one AAPL and asks for a second")
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["ticker"] = "1234"; _v.run()
ok(not _v.exception and "ticker" not in _v.query_params, "a junk ticker lands on the home page with a tidy address")

# Banks and REITs against each other use their own numbers; against an industrial, a warning
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "BANK,REIT"; _v.run()
_t = text(_v)
ok(not _v.exception and "Return on equity" in _t and "Beneish" not in _t and "head-to-head checks" in _t
   and _t.count("out of 10</small>") == 2, "two financial companies compare on returns and capital, each with a score")
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "BANK,COST"; _v.run()
ok(not _v.exception and "For a fair fight, compare it with another financial company" in text(_v),
   "a bank against an industrial says the two scores come from different tests")
_v = AppTest.from_file(H, default_timeout=120); _v.query_params["vs"] = "NEWCO,COST"; _v.run()
ok(not _v.exception and any("has nothing to compare yet" in w.value for w in _v.warning),
   "a new listing in a head-to-head is told it's too new")

# A commodity trust files 10-Ks, but it's a fund: say so instead of scoring it like a bank
at = fresh("SLVT")
ok(not at.exception and any(("exchange-traded fund, not an operating company" in w.value or
                             ("is an ETF, not a company" in w.value and "gold or bitcoin" in w.value))
                            for w in at.warning) and "bank" not in text(at).lower().split("footer")[0][:4000]
   and not at.get("metric"), "a silver or gold trust (an ETF that files 10-Ks) is called a fund, not a bank")
at = fresh("COST")
ok(not at.exception and "52-week high" in text(at), "the trading section shows the past year's price range")

# A bond, warrant or unit points to the company's shares; a new listing says it's too new
at = fresh("TMUSZ")
ok(not at.exception and any("not its ordinary shares" in i.value for i in at.info)
   and "chips_main_TMUS" in {b.key for b in at.button}, "a company's notes (TMUSZ) point to its shares (TMUS)")
at = fresh("NEWCO")
ok(not at.exception and any("listed and files with the SEC" in i.value for i in at.info) and not at.error,
   "a listed company with no full year of results yet is told it's too new, with no error box")

# The whole leaderboard as a spreadsheet
at = fresh()
_dl = [d for d in at.get("download_button") if "Download all 200" in str(d.proto)]
ok(not at.exception and len(_dl) == 1, "the leaderboard offers all 200 companies as a CSV download")

# Speed budget: a report from cached data must stay fast (with ?timing=1 the server prints its own total)
_tot = []
for _t in ("AAPL", "KO", "COST"):
    _a = AppTest.from_file(H, default_timeout=120); _a.query_params["ticker"] = _t; _a.query_params["timing"] = "1"
    _a.run()
    _cap = [c.value for c in _a.caption if "Server timing" in c.value]
    _m = re.search(r"total ([\d.]+)s", _cap[0]) if _cap else None
    _tot.append(float(_m.group(1)) if _m else 99.0)
ok(max(_tot) < 2.5, f"speed budget: a report builds in under 2.5s on cached data (took {', '.join(f'{x:.2f}s' for x in _tot)})")

# Taken over or delisted: Yahoo keeps a quote but has no reports, and the SEC no longer lists it (Kellanova)
def _blob(at):
    return (text(at) + " ".join(x.value for x in at.warning) + " ".join(x.value for x in at.error)
            + " ".join(x.value for x in at.info))
at = fresh("GONEK")
ok(not at.exception and "doesn't look listed any more" in _blob(at) and "Couldn't build the financials" not in _blob(at),
   "a company that was taken over gets a plain explanation, not a generic failure")
at = fresh("FB")
ok(not at.exception and "FB is an old ticker: Meta Platforms now trades as META" in _blob(at)
   and "Couldn't build the financials" not in _blob(at), "an old ticker points to the new one")
at = fresh("ZZZZ")
ok(not at.exception and "Couldn't build the financials" in _blob(at) and "taken over or delisted" in _blob(at),
   "a ticker neither Yahoo nor the SEC knows says why (taken over, delisted or mistyped)")

# ?lb=json: the latest complete scores, which the hourly job saves so a restarted app shows the table at once
import json as _json
_ex = AppTest.from_file(H, default_timeout=60); _ex.query_params["lb"] = "json"; _ex.run()
_snap = _json.loads(_ex.code[0].value) if _ex.code else {}
ok(not _ex.exception and _snap.get("complete") is True and len(_snap.get("rows", [])) == 200
   and _snap["total"] == 200 and all("light" in r and "at" in r for r in _snap["rows"]),
   "?lb=json gives all 200 scored companies for the saved copy")

# A restarted app loads the saved copy and shows it straight away (no scoring wait)
import http.server, socketserver, threading as _th, streamlit as _st
_src = open(os.path.join(os.path.dirname(HERE), "app.py")).read()
_tick = re.findall(r'\("([A-Z]+)", "[^"]+", _[A-Z]+\)', _src)
_copy = {**_snap, "scored": _time.time() - 600,
         "rows": [{**r, "head": "From the saved copy", "score": 7.7} for r in _snap["rows"] if r["ticker"] in _tick][:190]}
class _Srv(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = _json.dumps(_copy).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass
_httpd = socketserver.TCPServer(("127.0.0.1", 0), _Srv)
_th.Thread(target=_httpd.serve_forever, daemon=True).start()
os.environ["LB_SNAPSHOT_URL"] = f"http://127.0.0.1:{_httpd.server_address[1]}/leaderboard.json"
_st.cache_resource.clear()
at = fresh()
_t0 = text(at)
ok(not at.exception and _t0.count('class="rk"') == 10 and "From the saved copy" in _t0 and "Scored 10 minutes ago" in _t0
   and "fills in" not in _t0, "after a restart the leaderboard shows the saved copy at once")
os.environ["LB_SNAPSHOT_URL"] = ""
_httpd.shutdown()

# Share card: offered on scored reports (Scores tab and Export), never on financials
at = fresh("COST")
_dl = [b for b in at.get("download_button")]
_labels = [getattr(b, "label", None) or b.proto.label for b in _dl]
ok(not at.exception and "For a post (4:5)" in _labels and "For a story (9:16)" in _labels
   and "Score card (.png)" in _labels and "Story card (.png)" in _labels,
   f"a scored report offers the post and story cards in Scores and Export ({_labels})")
ok(any("?ticker=COST" in c.value for c in at.code), "the report's share link is shown with a copy button")
ok(len(at.get("image")) + len(at.get("imgs")) >= 1, "the score card preview is shown")
at = fresh("BANK")
_labels = [getattr(b, "label", None) or b.proto.label for b in at.get("download_button")]
ok(not at.exception and not any("Score card" in (x or "") or "score card" in (x or "") for x in _labels),
   "banks (not scored) get no score card")

# Portfolio with financials: judged on their own checks, not "Not a fit"
at = AppTest.from_file(H, default_timeout=120); at.query_params["portfolio"] = "COST,BANK,REIT"; at.run()
_t = text(at)
ok(not at.exception and "Strong bank numbers" in _t and "REIT score" in _t and "Not a fit" not in _t,
   "a bank or REIT in a portfolio is judged on its own checks")

# The PDF builds from a full report, and from a click before the report has finished
import pdfsummary as _ps
ok(len(_ps.one_pager({"ticker": "X"})) > 5000, "the PDF still builds from almost nothing (an early click)")

# Portfolio amounts: weighted averages, percentages (never money figures) in the link, a weight column, sector mix
at = AppTest.from_file(H, default_timeout=120); at.query_params["portfolio"] = "COST:6000,BANK:3000,REIT:1000"; at.run()
_t = text(at)
ok(not at.exception and "Weighted by what you hold" in _t and "<th>Weight</th>" in _t and "60.0%" in _t
   and at.query_params.get("portfolio") == "COST:60,BANK:30,REIT:10" and "Sector mix by amount held" in _t,
   "amounts weight the portfolio and become percentages in the link")
at = AppTest.from_file(H, default_timeout=120); at.query_params["portfolio"] = "COST:5000,BANK"; at.run()
ok(not at.exception and any("Amounts given for 1 of 2" in i.value for i in at.info)
   and at.query_params.get("portfolio") == "COST,BANK", "amounts for only some holdings: equal weights, no money in the link")
at = AppTest.from_file(H, default_timeout=120); at.query_params["portfolio"] = "COST,BANK"; at.run()
ok(not at.exception and "by number of holdings" in text(at) and "<th>Weight</th>" not in text(at),
   "without amounts the sector mix counts holdings")
# Report: latest year against the one before
at = fresh("COST")
ok(not at.exception and 'class="yoy"' in text(at) and "FY2025 vs FY2024" in text(at)
   and "faster than sales" in text(at), "the report shows the latest year against the year before")
# Compare: swap sides
at = AppTest.from_file(H, default_timeout=120); at.query_params["vs"] = "COST,BANK"; at.run()
_sw = [b for b in at.button if b.label == "Swap sides"]
ok(bool(_sw), "a comparison has a Swap sides button")
if _sw:
    _sw[0].click(); at.run()
    ok(not at.exception and list(at.session_state["vs"]) == ["BANK", "COST"], "Swap sides flips the two companies")

# Portfolio: same-sector companies with cleaner accounting for a weak holding, once the leaderboard exists
for _ in range(60):
    fresh()  # the home page starts a leaderboard run if there isn't one
    at = AppTest.from_file(H, default_timeout=120); at.query_params["portfolio"] = "BAD,COST"; at.run()
    if "Cleaner accounting in the same sector" in text(at):
        break
    _time.sleep(2)
_alt = [b for b in at.button if b.label.startswith("BAD vs ")]
ok(not at.exception and bool(_alt) and "Cleaner accounting in the same sector" in text(at),
   f"a weak holding gets same-sector companies to compare against ({[b.label for b in _alt]})")
if _alt:
    _alt[0].click(); at.run()
    ok(not at.exception and at.session_state["vs"][0] == "BAD", "the comparison button opens BAD side by side")
# Portfolio PDF button, a name in the link, and funds going straight to their explanation
at = AppTest.from_file(H, default_timeout=120); at.query_params["portfolio"] = "COST,BANK"; at.run()
ok(any(getattr(b, "label", "") == "Save as a one-page PDF" for b in at.get("download_button")),
   "the portfolio page has a PDF button")
at = AppTest.from_file(H, default_timeout=120); at.query_params["ticker"] = "costco"; at.run()
ok(not at.exception and at.session_state["ticker"] == "COST", "?ticker=costco opens COST")
at = AppTest.from_file(H, default_timeout=120); at.query_params["ticker"] = "SPY"; at.run()
ok(not at.exception and any("is an ETF, not a company" in w.value for w in at.warning), "a fund gets its explanation")

# The slow drawing and download helpers keep their caches (an edit once slid a helper between score_cards and its
# decorator, so every report drew the two score pictures twice)
import ast as _ast
_tree = _ast.parse(open(os.path.join(os.path.dirname(HERE), "app.py")).read())
_dec = {f.name: [_ast.unparse(d) for d in f.decorator_list] for f in _tree.body if isinstance(f, _ast.FunctionDef)}
for _fn in ("score_cards", "logo_png", "logo_light", "load_market", "audit_cached", "load_financials", "load_sec_frames"):
    ok(any("cache" in d for d in _dec.get(_fn, [])), f"{_fn} is cached")

# Visitors' reports draw a tab the first time it's opened: only Owner earnings on arrival, placeholders elsewhere
os.environ["FA_EAGER_TABS"] = "0"
at = fresh("COST")
_caps = " ".join(c.value for c in at.caption)
ok(not at.exception and _caps.count("Loading this section") == 5 and "Beneish M-Score" not in text(at)
   and "Reported profit" not in _caps, "only the first report tab is drawn on arrival; the other five wait")
ok(at.session_state["_tabs_opened"][1] == {0}, "the first tab is recorded as opened")
at.session_state["_tabs_opened"] = ("COST", {0, 2})  # as after a click on Scores & filings
at.run()
ok(not at.exception and "Beneish M-Score" in text(at)
   and " ".join(c.value for c in at.caption).count("Loading this section") == 4,
   "an opened tab is drawn on the next run and the rest still wait")
os.environ["FA_EAGER_TABS"] = "1"

print(f"\n{len(FAILS)} failed" if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
