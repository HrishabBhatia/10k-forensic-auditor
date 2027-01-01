# 10-K Forensic & Owner Earnings Auditor

Is a company generating real cash for its shareholders, or do its GAAP earnings and 10-K footnotes hide rising capital needs and business risk?

This app answers that in two passes. First it runs hard accounting tests on up to ten years of financial statements. Then it pulls the company's latest 10-K from SEC EDGAR and cross-examines management's story against those numbers, quote by quote. It's free: no account, no API key. Claude can write the memo instead if you bring your own key.

**Live app: [10k-forensic-auditor.streamlit.app](https://10k-forensic-auditor.streamlit.app)**

![NVIDIA audit: verdict ring, checks passed and plain-English summary](assets/screenshot-verdict.png)

## What it does

| Module | What you get |
|---|---|
| Plain-English summary | A jargon-free paragraph that says what the numbers mean, generated from the data (no AI call needed) |
| Verdict + valuation | One-line verdict (cash-backed / mixed / concerns), live share price, market cap, owner-earnings yield vs the 10-year Treasury, price / owner earnings, and a reverse DCF that says what growth the price assumes, with a worst / your / best fair-value range |
| Second opinion | The Beneish M-Score (earnings manipulation), Altman Z-Score (distress) and Piotroski F-Score (financial strength) with every input shown, the company's SEC filing record (restatements, late filings, auditor changes, amended 10-Ks) and six months of insider buying and selling |
| Score out of 10 | One earnings-quality score built the same way for every company, so any two can be compared and ranked: cash backing (owner earnings ÷ net income) 3 points, red-flag checks 2.5, accruals 1.5, Beneish, Altman and Piotroski 1 each. A part that can't be measured is left out and the rest scaled to keep it out of 10, and it never contradicts the verdict: with "concerns" it stays under 4.9 and with a warning under 7.9. Points above 3 (or 6) count for less rather than being cut off, so companies with the same verdict still rank against each other. Shown in the verdict ring, broken down under Scores & filings, and used to rank rivals in Compare. Banks, insurers and REITs get their own score out of 10 instead (see Bank, REIT and insurer views) |
| Leaderboard | The home page ranks 200 of the biggest S&P 500 companies across all 11 sectors (banks, insurers, exchanges and REITs are left out, since owner earnings doesn't describe them, and so are Ford and GM, whose accounts fold in their car-loan businesses) by their score out of 10, with each one's verdict, cash backing, red/amber flags and owner-earnings yield. Every company runs through exactly the same pipeline as its own report, including the SEC cross-check, so the leaderboard and the report agree. Scored in the background and shared by every visitor, refreshed every six hours; the table fills in company by company on the first run, a company that fails to load keeps its last good row, and the hourly keep-awake job saves the latest scores to the lb-data branch so a restarted app shows the table at once; filter by sector, sort by score, cash backing, owner-earnings yield or fewest red flags, and a report notes its rank. Leaderboard companies also show their score as a badge in the search suggestions |
| Trading context | 30-day and 1-year volatility, beta against the S&P 500, the two-day move around each of the last eight earnings releases (dates from the company's 8-K Item 2.02 filings at the SEC) and an estimate of the next report, then one line that puts valuation, those moves and the accounting together ("priced for perfection, with cracks underneath" down to "room for error"); also the past year's price change and where the price sits against its 52-week high and low |
| Against its sector | The company's score, cash backing, accruals, CapEx intensity, owner-earnings yield and red flags next to its sector's median and middle half on the leaderboard and its three closest peers in size, with a sector-adjusted reading of the CapEx and accruals flags (heavy CapEx is normal for a foundry, not for software) |
| Head to head | Pick two companies in the Compare boxes (on the home page, or the Compare button on any report), type `AAPL vs MSFT` or `coca cola vs pepsi` in the search, or open `?vs=AAPL,MSFT`: both companies side by side with a ✓ for the better number and a tally, and a Swap sides button. Two banks or REITs compare on their own numbers (returns, capital, costs, credit losses, dividend cover); a bank against an industrial gets a note that the two scores come from different tests. A company that can't be compared says why (not found, too new, delisted) with close matches to pick instead |
| Leaderboard filters | Screener filters on the leaderboard: score 8+, no red flags, cash-backed (owner earnings at least 80% of profit), owner-earnings yield 4%+, revenue growing 10%+; combine them with the sector pills |
| Portfolio check | Paste up to 15 holdings (tickers or names, from the home page or the Portfolio button) and get one table back, weakest first: each company's score, its biggest accounting issue, cash backing and red/amber flags. Add an amount after each (`AAPL 30, MSFT 20`, or dollar values) and the averages are weighted by what you hold, with the share of the portfolio in red-flag companies and the biggest holding; amounts become percentages before they go in the link. A sector-mix bar warns when more than half sits in one sector. Every report has an *Add to my portfolio* button and the home page offers the saved list back, kept only in the visitor's own browser (localStorage), never on the server. For each holding with a red flag or a score under 5, it lists the highest-scoring companies in the same sector on the leaderboard (no red flags, at least 1.5 points better), each one click from a side-by-side comparison. Shareable as `?portfolio=AAPL:60,MSFT:40`, downloadable as a CSV or a one-page PDF (the table, sector mix and those comparisons) |
| One-page PDF | Every report can be saved as a one-page A4 summary (verdict and score, red flags, key numbers, the latest year against the one before, a small chart of reported profit against owner earnings by year, classic scores, how to read it), built only when someone clicks, with the app's own Inter fonts. Banks, REITs and insurers get their own checks and numbers instead of the cash-flow lines |
| Year over year | Under the earnings figures, the latest annual report against the one before in a row of pills: revenue, net income, owner earnings, gross margin, receivables and inventory (marked when they grow faster than sales), share count and long-term debt, green for a good move and red for one worth a look |
| Getting around | Each report opens with "On this page" links to its sections. The browser's Back and Forward buttons step through the companies and comparisons you opened, and the search box lists the companies this browser viewed recently (kept in the browser only, never sent anywhere) above the popular ones. A link with a company name instead of a ticker (`?ticker=apple`, `?ticker=coca cola`) opens that company, and an ETF, fund or index is recognised before any download starts, pointing to its biggest holdings |
| Bank, REIT and insurer views | Instead of a blank "not a fit": return on equity and assets, capital cushion and payout for every financial company; net interest income, efficiency ratio, credit-loss provisions and loans / deposits for banks; funds from operations (FFO), FFO per share and dividend cover for REITs; loss ratio for insurers. From the SEC filings, with plain checks, and a score out of 10 built from them the same way as the main score (each part on a straight line between a weak and a strong value, missing parts left out and the rest scaled to 10), with its breakdown shown |
| Coverage | Any of the ~10,300 tickers in the SEC's list (every NYSE and Nasdaq company files there). A bond, warrant, unit, right or preferred share points to the company's shares; old tickers point to new ones (SQ → XYZ); a new listing or SPAC is told it's too new; a taken-over company says so. Commodity and bitcoin trusts that file 10-Ks (SLV, GLD) are named as funds; health plans (UnitedHealth, SIC 6324) are scored like other healthcare companies even when Yahoo's profile is unavailable |
| Filing alerts | A link to the SEC's free feed of the company's new filings, for a feed reader or an email-alert service |
| Upfront payments netted against D&A | Netflix pays for its shows upfront (inside operating cash flow, among the 'other' adjustments) and amortises them over a few years as D&A. Adding the amortisation back without the payments once put Netflix's owner earnings at 2.96x net income. When a large negative adjustment sits beside a D&A figure of similar size in most years, the payments are deducted (up to the D&A amount), like CapEx, and the report explains it |
| Share card | A ready-to-post 1080 × 1350 picture of a company's result (score ring, verdict, cash backing, flags, owner-earnings yield, leaderboard rank and the date), drawn with Pillow and the bundled Inter font (SIL Open Font License, in assets/fonts). Download it from the Scores tab or Export |
| Score shape | A radar of the six parts of the score, filled to the share of each part's points, in the spirit of Simply Wall St's snowflake: strengths and weak spots at a glance |
| Leaderboard map | A Finviz-style map of the leaderboard: a tile per company, sized by market value and coloured by score, grouped by sector |
| Latest 12 months | When quarterly reports (10-Qs) have come out since the last annual report, a strip under the data check shows trailing-twelve-month owner earnings, net income, free cash flow and year-to-date revenue growth, built from the filings themselves (last full year + this year so far − the same months a year earlier). It flags cash conversion that has slipped, or recovered, since the annual report |
| Capital allocation | Where the owner earnings went: dividends, net buybacks (repurchases minus shares issued), acquisitions and net borrowing, year by year against owner earnings, with the share-count change and today's shareholder yield. It flags payouts funded by new debt, and buybacks that only offset stock pay |
| Data check | Every Yahoo-based report is checked against the company's own XBRL filings at the SEC: revenue, net income, operating cash flow, CapEx and total assets, year by year. Gaps more than 2% are shown with both numbers (often a restatement or a different line definition), blanks in Yahoo's data are filled from the filing when the two sources agree, and a fiscal year the SEC has before Yahoo is pointed out. A figure that matches a differently named line of the same filing (revenue before other income, CapEx including capitalised software) counts as a match. Foreign companies are checked too: 20-F filings are read in US GAAP or IFRS, in the company's own currency (yen for Sony, Taiwan dollars for TSMC) |
| Edge cases | Write-downs of goodwill and brands (impairments) are added back like depreciation, since they use no cash that year. A newest fiscal year that Yahoo has only half loaded is completed from the SEC filing (working capital rebuilt from the cash-flow statement's itemised lines, D&A from its parts) when those lines agree with Yahoo in earlier years. A year swamped by a spin-off or sale (Sony's 2026 financial-arm spin-off) is audited on profit from continuing operations. Working-capital outflows that the cash-flow statement adds back every year as non-cash charges (Visa's client incentives) are netted. Payment networks and data businesses (Visa, Mastercard, S&P Global) are audited like any other company, while lenders, insurers, banks, REITs and clearing exchanges are flagged as financials. A ticker that stopped trading (acquired or delisted) says so instead of showing its last price as live |
| Compare | One click lines the company up against up to four rivals (suggested from Yahoo's biggest companies in the same industry, or, when Yahoo can't place the company, listed companies with the same SEC industry code and the closest revenue; or any ticker you type): verdict, owner earnings / net income, accruals, flags, the three scores, owner-earnings yield, the growth the price implies and revenue growth, all from the same pipeline. Peers load only when asked, so reports stay fast |
| A · Owner Earnings | Buffett's owner earnings vs GAAP net income for 4 fiscal years, or up to 10 with one click (the SEC's as-filed data), a waterfall bridging the two for the latest year, and operating cash flow overlaid |
| B · Red-Flag Dashboard | Automated pass / watch / red-flag badges for accruals, cash divergence, receivables and inventory bloat, CapEx intensity, stock comp, share-count dilution and owner-earnings conversion, with charts for each |
| C · 10-K Cross-Examiner | Pulls the latest 10-K, or the 20-F a foreign company files, from SEC EDGAR (or takes a PDF upload or pasted text), isolates the risk factors and MD&A, and writes a four-part memo **for free, with no API key**: numbers vs narrative, footnote risks, a moat verdict and a 1–10 management candor score, all backed by verbatim quotes. Claude can optionally write the memo instead if you have a key |
| D · Export | One-click `.md` / `.txt` research memo with the numbers, flags and filing review, plus a `.csv` of every yearly number for Excel or Google Sheets |

| Owner earnings vs GAAP profit (Nvidia) | Red-flag dashboard (Nvidia) |
|---|---|
| ![Owner earnings chart and GAAP-to-cash bridge](assets/screenshot-owner-earnings.png) | ![Red-flag badges with plain-language explanations](assets/screenshot-red-flags.png) |

## Two data sources

- **Yahoo Finance (live)** via `yfinance`: four fiscal years plus live price, market cap and the 10-year Treasury yield. While the US market is open, prices on the page refresh every minute without a reload, and the day change is measured against the last regular-session close (after-hours trades don't count), the same way Yahoo's quote page shows it.
- **SEC EDGAR XBRL**: the numbers exactly as tagged in each 10-K, straight from `data.sec.gov`, going back about 15 years. Restated figures win over originals.

In **Auto** mode the app tries Yahoo first and falls back to the SEC if Yahoo is rate-limiting, which happens on shared cloud servers.

## The formulas

### Owner earnings (Buffett, 1986 Berkshire Hathaway letter)

```
Owner Earnings = Net Income + Depreciation & Amortization − CapEx − ΔWorking Capital
```

Buffett's point: GAAP profit isn't what an owner can take out of the business. Depreciation is a non-cash charge, so it goes back in. But the business has to keep spending on plant and equipment, and it has to fund any build-up in receivables and inventory, so those come out.

Implementation choices worth knowing:

1. **Total vs maintenance CapEx (your choice under Settings).** Buffett subtracts only the CapEx needed to keep the business where it is. Companies don't report that split, so the default subtracts all of it, which reads low for companies investing in growth (NVIDIA building capacity, Costco opening warehouses). The **Greenwald** option estimates growth CapEx as *average net PP&E ÷ sales × the increase in sales* and subtracts only the rest.
2. **Sign convention for working capital.** The cash flow statement reports the *cash effect* of working capital, so a build-up shows as a negative number. The app flips it to get the *investment* in working capital and subtracts that. If a company has no working-capital line, the app derives it from the balance sheet (current assets − cash) − (current liabilities − short-term debt) and says so on screen.

### Accruals ratio

```
Accruals Ratio = (Net Income − Operating Cash Flow) / Average Total Assets
```

When net income runs well ahead of operating cash flow, the gap is accruals: revenue booked but not collected, costs deferred, estimates doing the work. Academic work going back to Sloan (1996) found high-accrual companies tend to see earnings fall later. The app flags anything above **5%** (adjustable). A breach in the latest year, or in two or more years, is red; a single older spike that has since reversed is amber. Negative is good: cash is ahead of reported profit.

### Working capital bloat

```
Flag if  Receivables Growth % − Revenue Growth %  > 5 pts
Flag if  Inventory Growth %   − Revenue Growth %  > 5 pts
```

Receivables outrunning sales can mean looser credit terms, aggressive revenue recognition or channel stuffing. Inventory outrunning sales can mean demand is softer than management admits.

A growth gap alone over-flags companies whose receivables are tiny. Costco's are about 1% of sales, so +20% receivables growth is noise. The app therefore measures the **excess build**, the increase beyond what revenue growth justifies, and only flags it when that excess is at least **0.5% of revenue**. It's red only when the build is still happening in the latest year and is either repeated or above 1.5% of revenue. A build that has since stopped is amber.

### CapEx intensity

```
CapEx Intensity = CapEx / Operating Cash Flow
```

How much of the cash the business generates has to go straight back into it. Under 50% passes; above 50% or rising for consecutive years is a watch item; above 80% (adjustable) is a red flag. If operating cash flow is negative, all CapEx was funded from outside and that's flagged red.

### Stock-based compensation

```
SBC share = Stock-Based Compensation / Operating Cash Flow      FCF after SBC = OCF − CapEx − SBC
```

Operating cash flow adds stock comp back as "non-cash", but owners pay for it through dilution. Above 15% is a watch item; above 30% is red. Owner earnings start from net income, where stock comp is already an expense, so they already account for it.

### How the verdict is decided

Owner earnings, accruals and cash divergence answer the main question: is reported profit turning into cash? Working capital, CapEx and stock comp are warning signs around it.

| Verdict | When |
|---|---|
| Earnings look cash-backed | No flags, or one minor warning outside the cash tests |
| Cash-backed, with warnings | The cash tests pass, but working capital, CapEx or stock comp raise flags |
| Mixed signals | A cash test is weak (amber), or one is red on its own |
| Earnings-quality concerns | A cash test is red and another red flag agrees, or three red flags fire at once |

The summary under the verdict names the tests that failed, so it never contradicts the cards below it.

### Second opinion: three classic scores and the filing record

Sites like GuruFocus, Stockopedia and Stock Rover show these three models side by side. They come from published research, so the app computes them from the same statements and shows every input. They don't change the verdict.

| Score | What it asks | Zones |
|---|---|---|
| Beneish M-Score (1999) | Do eight ratios (receivables vs sales, margins, asset quality, sales growth, depreciation, SG&A, accruals, leverage) look like the companies later caught manipulating earnings? | Above −1.78 likely manipulator, −2.22 to −1.78 grey, below −2.22 unlikely. An input with no data is set to 1 (neutral) and listed |
| Altman Z-Score (1968) | How close is the company to financial distress? 1.2 WC/TA + 1.4 RE/TA + 3.3 EBIT/TA + 0.6 market value/liabilities + 1.0 sales/TA | Below 1.81 distress, 1.81-2.99 grey, above 2.99 safe. Not shown for banks, insurers or REITs |
| Piotroski F-Score (2000) | Is the business getting stronger? Nine pass/fail tests: profitability, cash flow, accruals, leverage, liquidity, dilution, margin and asset turnover | 7-9 strong, 4-6 average, 0-3 weak; tests without data are skipped and the score says out of how many |

The **filing record** reads the SEC's free submissions feed for the last five years, the way Audit Analytics' paid red-flag feed does: non-reliance notices (8-K Item 4.02, a restatement) and recent late-filing notices (Form NT) are red, auditor changes (8-K Item 4.01) amber, and a single amended 10-K counts as routine. **Insider activity** is Yahoo's six-month summary of Form 4 filings; its "acquisitions" include stock awards and option exercises, so the app says "acquired", not "bought". Auditor changes are counted once even though a switch usually takes two 8-Ks (the old auditor leaving, the new one appointed). None of the three scores is shown for banks, insurers or REITs.

### What's priced in (reverse DCF)

Instead of guessing a fair value, the app first asks what growth today's market value already assumes: a two-stage DCF on owner earnings (10 years of growth, then 2.5% forever) solved for the growth rate. You pick the required return and your own growth guess (it starts at past revenue growth), and it shows a worst / your / best range 5 points either side, per share and against today's price.

### Owner-earnings yield

```
Owner-Earnings Yield = Owner Earnings / Market Cap
```

Buffett frames a stock as a bond with a variable coupon. If the owner-earnings yield sits below the 10-year Treasury yield, an owner earns less today than a risk-free lender, and growth has to close the gap.

## Made to be easy to use

- A landing page with one search box: type a ticker **or a company name** ("costco"), or tap a quick pick. Recently viewed companies stay one click away.
- Every audit has its own link (`?ticker=NVDA`) with a copy button, so you can drop it straight into a Substack post.
- The verdict comes with a score ring (checks passed) and a plain-English summary before any chart.
- Data source, history length, CapEx basis and every threshold live under **Settings** next to the search box.
- Hover the **?** on any number for a definition. How it works and the methodology sit at the bottom of every page.
- Colour is never the only signal: every badge says PASS / WATCH / RED FLAG with an icon, charts carry value labels, and a full data table mirrors every chart for screen readers.
- All motion (fade-ins, the score ring, hover lifts) switches off when your device asks for reduced motion. Works on phones too.

## The free 10-K analyzer (no AI, no key)

`filing_analyzer.py` reads the filing with transparent rules, so it costs nothing and can't invent a quote:

- **Numbers vs narrative:** for every red or amber flag the numbers raise, it checks whether MD&A actually discusses that topic, and quotes the sentence if it does. Silence is flagged.
- **Footnote risks:** pulls the sentences that disclose non-GAAP measures, purchase obligations, leases, customer concentration, off-balance-sheet items, control weaknesses, impairments and legal or tax contingencies.
- **Moat verdict:** combines the gross-margin trend with pricing-power language (price and fee increases, renewal rates, switching costs) and competitive-pressure language from the risk factors.
- **Candor score (1–10):** four visible components worth 2.5 points each: readability (Gunning Fog index; Li 2008 found weaker-earning firms write harder-to-read reports), uncertainty-word density (a short list modelled on Loughran & McDonald 2011), the share of flags MD&A addresses, and reliance on non-GAAP numbers.

## How the optional Claude memo works

The full 10-K is too long and too noisy to send whole, so the app slices it first:

- **Item 1A (Risk Factors)** and **Item 7 (MD&A)** are located by heading; in a 20-F they're Item 3.D and Item 5 (Operating and Financial Review). Tables of contents match the same headings, so the app takes the longest heading-to-next-heading span, which is always the real section.
- **Footnote risks** come from a keyword scan of everything else (non-GAAP, purchase obligations, leases, off-balance-sheet, guarantees, customer concentration, material weakness and more). Matches are picked round-robin across keyword types so 300 mentions of "operating lease" can't crowd out a single "material weakness".
- The computed metrics table and every automated flag go in alongside the text, so Claude argues from the same numbers you see.

Claude is told to quote verbatim and to say so when the filing doesn't support a point. Still, check any quote against the filing before you publish it.

## Run it locally

```bash
git clone https://github.com/HrishabBhatia/10k-forensic-auditor.git
cd 10k-forensic-auditor
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then fill in your key + email
streamlit run app.py
```

## Tests

Three suites, none of which need network access or keys. Each exits with code 1 if any check fails.

- `python tests/regress.py` clicks through the whole app with fake Yahoo and SEC data: landing page, search, every chip and card, the report for a normal company, a bank, a loss-maker, an ETF and an unknown ticker, both filing-analysis paths and the export.
- `python tests/quality_test.py` covers the verdict, flag severity, the Beneish / Altman / Piotroski scores (checked against hand calculations), the reverse DCF, the filing record, 20-F sections, the HTML-to-text converter and the MD&A evidence filter.
- `python tests/search_test.py` checks the company list keeps every SEC ticker and runs the search box's own JavaScript in Node.

## Deploy free on Streamlit Community Cloud

1. Push this folder to a public GitHub repo (`.gitignore` already keeps `secrets.toml` out).
2. Go to [share.streamlit.io](https://share.streamlit.io), click **Create app**, pick the repo and set the main file to `app.py`.
3. Optional, under **Advanced settings → Secrets**:
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   SEC_USER_AGENT = "Your Name your.email@example.com"
   ```
4. Deploy.

Everything works free with no keys. `ANTHROPIC_API_KEY` is only for the optional Claude memo; leave it out and visitors can paste their own key if they want that extra.

## Stack

100% free: Python · Streamlit Community Cloud · yfinance · SEC EDGAR (XBRL + full-text filings) · pypdf · BeautifulSoup · Plotly · Claude API

## Limits

- Yahoo returns four annual periods. Switch to SEC EDGAR XBRL for up to 10.
- The SEC source derives the working-capital change from the balance sheet (current assets − cash − current liabilities + short-term debt), which can differ a little from the cash flow statement's line.
- Foreign companies' 20-Fs are fetched and split automatically. Two kinds can't be: Canadian 40-F filers (the MD&A sits in a separate exhibit), and 20-Fs written as a full annual report with a cross-reference table (ASML, Shell). Upload or paste those instead.
- Car makers with a lending arm (Toyota, Ford, GM) book customer loans as receivables and leased cars as CapEx, so their owner earnings look worse than the factory business. The report says so when receivables are unusually large.
- Some companies incorporate MD&A by reference to a separate annual report. The app warns you when Item 7 comes back empty.
- Banks, insurers, brokers and REITs don't fit these tests because their working capital and "CapEx" mean different things. The app detects them and says so instead of giving a misleading verdict.
- Loss-making companies get a "Loss-making business" verdict that focuses on cash burn rather than profit quality.
- ETFs and funds are recognised and their biggest holdings offered instead; crypto tickers get companies whose results move with crypto. A mistyped ticker gets "Did you mean" suggestions.
- Share classes work either way: BRK.B is read as BRK-B, the way Yahoo writes it.
- Foreign companies that report in another currency are valued by converting market cap at the live exchange rate. If Yahoo can't say which currency a company reports in, the app checks the revenue the company reported to the SEC and uses the currency that matches, instead of assuming dollars.

Educational research tool. Not investment advice.
