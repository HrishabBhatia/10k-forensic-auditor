"""
forensics.py: the accounting math and 10-K text plumbing behind the
10-K Forensic & Owner Earnings Auditor.

Nothing in here imports Streamlit, so every function can be tested on its own.
"""
import datetime as dt
import functools
import io
import itertools
import re
from dataclasses import dataclass

import os as _os

# When this file was loaded; app.py reloads the module if the file on disk is newer.
_FILE_MTIME = _os.path.getmtime(__file__)

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ---------------------------------------------------------------------------
# 1. Pulling line items out of yfinance statements
# ---------------------------------------------------------------------------

# yfinance renames rows between versions, so each metric gets a list of aliases,
# tried in order.
LABELS: dict[str, list[str]] = {
    "revenue": ["Total Revenue", "Operating Revenue", "Revenue"],
    "gross_profit": ["Gross Profit"],
    "net_income": [
        "Net Income",
        "Net Income Common Stockholders",
        "Net Income From Continuing Operation Net Minority Interest",
        "Net Income From Continuing Operations",
    ],
    "da": [
        "Depreciation And Amortization",
        "Depreciation Amortization Depletion",
        "Reconciled Depreciation",
        "Depreciation",
    ],
    "capex": ["Capital Expenditure", "Purchase Of PPE", "Net PPE Purchase And Sale"],
    # Profit before discontinued operations (businesses sold or spun off), attributable to shareholders
    "net_income_cont": ["Net Income From Continuing Operation Net Minority Interest"],
    "net_income_disc": ["Net Income Discontinuous Operations"],
    "change_wc": ["Change In Working Capital"],
    # Write-downs of goodwill, brands and other long-lived assets: non-cash, like depreciation
    "impairment": ["Asset Impairment Charge"],
    "ocf": ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"],
    "total_assets": ["Total Assets"],
    "receivables": ["Accounts Receivable", "Receivables", "Gross Accounts Receivable"],
    "inventory": ["Inventory"],
    "sbc": ["Stock Based Compensation"],
    "ppe": ["Net PPE", "Net Property Plant And Equipment"],
    # Only used if the cash flow statement has no working-capital line.
    "current_assets": ["Current Assets"],
    "cash": ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"],
    "current_liabilities": ["Current Liabilities"],
    "current_debt": ["Current Debt", "Current Debt And Capital Lease Obligation"],
    # For the classic scores (Beneish M, Altman Z, Piotroski F) and the dilution check
    "sga": ["Selling General And Administration", "Selling General And Administrative Expense"],
    "ebit": ["EBIT", "Operating Income"],
    "operating_income": ["Operating Income"],  # stands in for EBIT in a year Yahoo hasn't given EBIT
    "retained_earnings": ["Retained Earnings"],
    "total_liabilities": ["Total Liabilities Net Minority Interest", "Total Liabilities"],
    "equity": ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"],
    "long_term_debt": ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"],
    "lt_investments": ["Long Term Equity Investment", "Investments And Advances", "Investmentin Financial Assets"],
    # Capital allocation: where the cash went (Yahoo shows payments as negative numbers)
    "dividends": ["Cash Dividends Paid", "Common Stock Dividend Paid"],
    "buybacks": ["Repurchase Of Capital Stock", "Common Stock Payments"],
    "issuance": ["Issuance Of Capital Stock", "Common Stock Issuance"],
    "acquisitions": ["Purchase Of Business", "Net Business Purchase And Sale"],
    "debt_net": ["Net Issuance Payments Of Debt"],
    "shares": ["Diluted Average Shares", "Ordinary Shares Number", "Share Issued", "Basic Average Shares"],
}

# Which statement(s) to search for each metric, in priority order.
SOURCES: dict[str, tuple[str, ...]] = {
    "revenue": ("income",),
    "gross_profit": ("income",),
    "net_income": ("income", "cashflow"),
    "net_income_cont": ("income",),
    "net_income_disc": ("income",),
    "impairment": ("cashflow",),
    "dividends": ("cashflow",), "buybacks": ("cashflow",), "issuance": ("cashflow",),
    "acquisitions": ("cashflow",), "debt_net": ("cashflow",),
    "da": ("cashflow", "income"),
    "capex": ("cashflow",),
    "change_wc": ("cashflow",),
    "ocf": ("cashflow",),
    "total_assets": ("balance",),
    "receivables": ("balance",),
    "inventory": ("balance",),
    "sbc": ("cashflow",),
    "ppe": ("balance",),
    "current_assets": ("balance",),
    "cash": ("balance",),
    "current_liabilities": ("balance",),
    "current_debt": ("balance",),
    "sga": ("income",),
    "ebit": ("income",),
    "operating_income": ("income",),
    "retained_earnings": ("balance",),
    "total_liabilities": ("balance",),
    "equity": ("balance",),
    "long_term_debt": ("balance",),
    "lt_investments": ("balance",),
    "shares": ("income", "balance"),
}


def _row(df: pd.DataFrame | None, key: str) -> pd.Series | None:
    if df is None or getattr(df, "empty", True) or key not in df.index:
        return None
    row = df.loc[key]
    if isinstance(row, pd.DataFrame):  # duplicate labels: take the first
        row = row.iloc[0]
    row = pd.to_numeric(row, errors="coerce")
    if not row.notna().any():
        return None
    return pd.Series(row.values, index=pd.to_datetime(row.index))


# Yahoo fills a new fiscal year in pieces. For weeks after a 10-K, Costco's FY2026 column had "Operating Revenue"
# but not yet "Total Revenue", and no "Diluted Average Shares", so taking the first label that exists blanked the
# newest year's revenue and switched off the M-Score and three Piotroski tests.
SAME_CONCEPT_TOL = 0.02     # a fallback label may fill gaps only if it matches the main one within 2% where both exist
WHOLE_ROW = {"shares"}      # share counts are never mixed across labels: average diluted vs period-end would fake a buyback


def pick(statements: dict[str, pd.DataFrame], metric: str) -> pd.Series | None:
    cands: list[pd.Series] = []
    for src in SOURCES[metric]:
        for key in LABELS[metric]:
            row = _row(statements.get(src), key)
            if row is not None:
                cands.append(row.groupby(level=0).first())
    if not cands:
        return None
    if metric in WHOLE_ROW:
        # the label that reaches the newest year, then the one with most years, then the preferred one
        return max(enumerate(cands), key=lambda ic: (ic[1].last_valid_index(), ic[1].notna().sum(), -ic[0]))[1]
    out = cands[0]
    for c in cands[1:]:
        both = out.notna() & c.reindex(out.index).notna()
        if not both.any() or out.isna().sum() == 0 and not (c.index.difference(out.index)).size:
            continue
        a, b = out[both].astype(float), c.reindex(out.index)[both].astype(float)
        rel = ((b - a).abs() / a.abs().where(a != 0)).median()
        if pd.notna(rel) and rel <= SAME_CONCEPT_TOL:
            out = out.combine_first(c)
    return out


def build_financials(income: pd.DataFrame, balance: pd.DataFrame, cashflow: pd.DataFrame) -> pd.DataFrame:
    """One row per fiscal year-end (ascending), one column per raw metric."""
    statements = {"income": income, "balance": balance, "cashflow": cashflow}
    dates: set[pd.Timestamp] = set()
    for df in statements.values():
        if df is not None and not df.empty:
            dates.update(pd.to_datetime(df.columns))
    if not dates:
        raise ValueError("Yahoo Finance returned no annual statements")

    # A 52/53-week fiscal year can carry slightly different period-end dates on different statements (Yahoo usually
    # rounds to the month end, the SEC's XBRL doesn't), which would split one year into two half-empty rows.
    # Dates within 10 days of each other are one fiscal year, keyed by the latest.
    canon: dict[pd.Timestamp, pd.Timestamp] = {}
    group: list[pd.Timestamp] = []
    for d in sorted(pd.Timestamp(x) for x in dates):
        if group and (d - group[0]).days > 10:
            canon.update({g: group[-1] for g in group})
            group = []
        group.append(d)
    canon.update({g: group[-1] for g in group})

    fin = pd.DataFrame(index=pd.DatetimeIndex(sorted(set(canon.values())), name="period_end"))
    for metric in LABELS:
        row = pick(statements, metric)
        if row is None:
            fin[metric] = np.nan
            continue
        row = row.copy()
        row.index = [canon.get(pd.Timestamp(i), pd.Timestamp(i)) for i in row.index]
        fin[metric] = row.groupby(level=0).first().reindex(fin.index)

    if fin["change_wc"].isna().all():
        # Fallback: operating working capital from the balance sheet.
        op_wc = (fin["current_assets"] - fin["cash"].fillna(0)) - (
            fin["current_liabilities"] - fin["current_debt"].fillna(0)
        )
        fin["change_wc"] = -op_wc.diff()  # cash-flow sign: WC build = negative
        fin.attrs["wc_source"] = "derived from the balance sheet (no cash-flow line available)"
    else:
        fin.attrs["wc_source"] = "taken from the cash flow statement"
    fin["total_liabilities"] = fin["total_liabilities"].fillna(fin["total_assets"] - fin["equity"])
    return fin


# ---------------------------------------------------------------------------
# 2. Owner earnings + earnings-quality math
# ---------------------------------------------------------------------------

DISC_OPS_SHARE = 0.2   # discontinued operations moving profit by more than 20% switch that year to continuing profit
WC_PAIR_SHARE = 0.25   # a working-capital line offset by non-cash add-backs worth over 25% of profit
DA_PAIR_SHARE = 0.25   # payments hidden among "other" operating adjustments, offsetting D&A, worth over 25% of profit


def compute_metrics(fin: pd.DataFrame, capex_basis: str = "total") -> pd.DataFrame:
    """capex_basis: "total" subtracts all CapEx (conservative); "maintenance" subtracts
    only the Greenwald estimate of maintenance CapEx, which is closer to what Buffett meant."""
    m = fin.copy()
    m.attrs = {}  # pandas deep-copies attrs on every column operation; the data-check report goes back on at the end
    # After gaps were filled from the filing: EBIT falls back to operating income, liabilities to assets - equity
    if "operating_income" in m.columns:
        m["ebit"] = m["ebit"].fillna(m["operating_income"])
    m["total_liabilities"] = m["total_liabilities"].fillna(m["total_assets"] - m["equity"])
    m["capex"] = m["capex"].abs()
    m["da"] = m["da"].abs()
    m["sbc"] = m["sbc"].abs()
    m["net_income_reported"] = m["net_income"]

    # A sale or spin-off can swamp a year's profit with a one-off accounting gain or loss in "discontinued
    # operations" (Sony's FY2026: a ¥1.36T loss on spinning off its financial arm turned ¥1.03T of profit into a
    # loss). The audit compares profit with cash, so it uses profit from continuing operations in those years.
    disc = []
    if "net_income_cont" in m.columns and "net_income_disc" in m.columns:
        tot, cont, dsc = m["net_income"], m["net_income_cont"], m["net_income_disc"]
        gap = tot - cont
        big = (tot.notna() & cont.notna() & (gap.abs() > DISC_OPS_SHARE * cont.abs().clip(lower=1.0))
               & ((dsc - gap).abs() <= 0.25 * gap.abs()))  # the filing's own discontinued line explains the gap
        for d in m.index[big]:
            disc.append({"date": d, "reported": float(tot[d]), "continuing": float(cont[d])})
        m.loc[big, "net_income"] = cont[big]

    # Some cash-flow statements pair a working-capital outflow with a non-cash add-back of the same size every
    # year: Visa pays client incentives upfront (working capital) and amortises them later (a non-cash charge).
    # Owner earnings count the payment but not the add-back, which once put Visa at 0.14x net income. When that
    # pairing is structural (most years, large against profit), the matching amounts are netted.
    # Write-downs of goodwill, brands and other long-lived assets are non-cash charges, like depreciation (Crocs'
    # 2025 HEYDUDE write-down turned a cash-rich year into a reported loss), so owner earnings add them back.
    m["impairment"] = m["impairment"].fillna(0.0) if "impairment" in m.columns else 0.0
    other = m["ocf"] - (m["net_income_reported"] + m["da"].fillna(0) + m["sbc"].fillna(0) + m["impairment"]
                        + m["change_wc"])
    wc_inv = -m["change_wc"]
    off = pd.Series(np.where((other > 0) & (wc_inv > 0), np.minimum(other, wc_inv),
                             np.where((other < 0) & (wc_inv < 0), np.maximum(other, wc_inv), 0.0)), index=m.index)
    material = ((off.abs() > WC_PAIR_SHARE * m["net_income"].abs()) & (off.abs() > 0.5 * wc_inv.abs())
                & (m["net_income"] > 0) & (m["ocf"] > 0))  # loss years: write-downs pair with stock by accident
    known = other.notna() & wc_inv.notna()
    recent = material[known].tail(4)
    structural = len(recent) >= 2 and recent.sum() >= max(2, len(recent) - 1)
    m["wc_netted"] = off.where(material & known, 0.0) if structural else 0.0

    # The mirror image sits beside D&A. Netflix pays for its shows upfront, inside operating cash flow among the
    # "other" adjustments, and amortises them over a few years; Yahoo files that amortisation under D&A. Owner
    # earnings added the amortisation back but never saw the payments, which once put Netflix at 2.96x net income
    # while its free cash flow was below its profit. When a large negative adjustment sits beside a large D&A in
    # most years, the two are netted (up to the D&A amount), so the payments count the way CapEx does.
    da0 = m["da"].fillna(0)
    off_da = pd.Series(np.where((other < 0) & (da0 > 0), np.maximum(other, -da0), 0.0), index=m.index)
    material_da = ((off_da.abs() > DA_PAIR_SHARE * m["net_income"].abs()) & (off_da.abs() > 0.5 * da0)
                   & (m["net_income"] > 0) & (m["ocf"] > 0))
    known_da = other.notna() & m["da"].notna()
    recent_da = material_da[known_da].tail(4)
    structural_da = len(recent_da) >= 2 and recent_da.sum() >= max(2, len(recent_da) - 1)
    m["da_netted"] = off_da.where(material_da & known_da, 0.0) if structural_da else 0.0

    # Greenwald: growth CapEx = (avg net PP&E / sales) x increase in sales.
    # Maintenance CapEx = total CapEx - growth CapEx, kept between 0 and total.
    ppe_to_sales = (m["ppe"] / m["revenue"]).mean() if m["ppe"].notna().any() else np.nan
    growth_capex = (ppe_to_sales * m["revenue"].diff().clip(lower=0))
    m["maint_capex"] = (m["capex"] - growth_capex).clip(lower=0)
    m["maint_capex"] = np.minimum(m["maint_capex"], m["capex"])
    m.loc[m["maint_capex"].isna(), "maint_capex"] = m["capex"]  # no PP&E data: fall back to total

    # The cash flow statement reports the *cash effect* of working capital
    # (a build-up is negative). Buffett subtracts the *investment*, so flip it.
    # Capital allocation, as positive amounts paid out (sources disagree on signs)
    for col in ("dividends", "buybacks", "issuance", "acquisitions"):
        m[col] = m[col].abs() if col in m.columns else np.nan
    m["net_buybacks"] = m["buybacks"].fillna(0) - m["issuance"].fillna(0)
    m.loc[m["buybacks"].isna() & m["issuance"].isna(), "net_buybacks"] = np.nan
    m["share_change"] = m["shares"].pct_change(fill_method=None) if "shares" in m.columns else np.nan
    m["wc_investment"] = -m["change_wc"] - m["wc_netted"]
    m["da_owner"] = m["da"] + m["da_netted"]  # the D&A owner earnings add back, after any netting above
    m["da_netted_paid"] = -m["da_netted"]     # shown as a deduction in the bridge, only when it applies
    base = m["net_income"] + m["da_owner"].fillna(0) + m["impairment"] - m["wc_investment"]  # missing WC -> missing OE
    m["owner_earnings_total"] = base - m["capex"].fillna(0)
    m["owner_earnings_maint"] = base - m["maint_capex"].fillna(0)
    m["owner_earnings"] = m["owner_earnings_maint"] if capex_basis == "maintenance" else m["owner_earnings_total"]
    m["capex_used"] = m["maint_capex"] if capex_basis == "maintenance" else m["capex"]

    m["fcf"] = m["ocf"] - m["capex"].fillna(0)
    m["fcf_after_sbc"] = m["fcf"] - m["sbc"].fillna(0)
    m["sbc_to_ocf"] = m["sbc"] / m["ocf"].where(m["ocf"] > 0)

    ni_pos = m["net_income"].where(m["net_income"] > 0)
    m["oe_to_ni"] = m["owner_earnings"] / ni_pos
    m["ocf_to_ni"] = m["ocf"] / ni_pos
    # Sloan (1996) scales accruals by *average* total assets; fall back to year-end for the first year.
    avg_assets = m["total_assets"].rolling(2).mean().fillna(m["total_assets"])
    m["accruals_ratio"] = (m["net_income"] - m["ocf"]) / avg_assets

    for col, out in (("revenue", "rev_growth"), ("receivables", "ar_growth"), ("inventory", "inv_growth")):
        m[out] = m[col].pct_change(fill_method=None)
    m["dso"] = m["receivables"] / m["revenue"] * 365
    m["gross_margin"] = m["gross_profit"] / m["revenue"]

    m["capex_intensity"] = m["capex"] / m["ocf"].where(m["ocf"] > 0)
    m.attrs = dict(fin.attrs)
    m.attrs["capex_basis"] = capex_basis
    m.attrs["disc_ops"] = disc
    m.attrs["wc_netted"] = bool(structural)
    m.attrs["da_netted"] = bool(structural_da)
    m.attrs["has_ppe"] = bool(m["ppe"].notna().any())
    return m


class Shared(dict):
    """A dict that pandas shares instead of copying. pandas deep-copies a DataFrame's attrs on nearly every
    operation (each column read, slice or sum), so the cross-check report, the filing's figures and the
    alternate lines riding on a statement were copied hundreds of times per report, about half a second of
    work. They're written once and only read afterwards, so sharing them changes nothing else."""

    def __deepcopy__(self, memo):
        return self

    def __copy__(self):
        return self


def _shared(v):
    return Shared(v) if isinstance(v, dict) and not isinstance(v, Shared) else v


CHECK_COLS = ("revenue", "gross_profit", "net_income", "ocf", "capex", "sbc", "da", "receivables", "inventory",
              "total_assets", "shares", "long_term_debt", "current_assets", "current_liabilities", "cash")


def audit(income, balance, cashflow, years: int = 4, capex_basis: str = "total", backup=None,
          backup_alts: dict | None = None) -> pd.DataFrame:
    """Full pipeline. Growth rates are computed before trimming, so an older
    partial year in the yfinance data still feeds the first displayed year.
    backup: (income, balance, cashflow) from the SEC filings, used to check the numbers and fill gaps."""
    fin = build_financials(income, balance, cashflow)
    rep = None
    if backup is not None:
        try:
            sec = build_financials(*backup)
            _at = getattr(backup[0], "attrs", {}) or {}
            fin, rep = reconcile(fin, sec, alts=backup_alts,
                                 foreign=_at.get("taxonomy") == "ifrs-full" or (_at.get("currency") or "USD") != "USD")
            # The filing's own figures for the same lines, as plain numbers (for checking, see ?figures=json)
            _near = set((rep or {}).get("years") or {}) and {s_ for s_ in sec.index
                                                            if any(abs((s_ - d).days) <= 10 for d in fin.index)}
            sec_vals = {str(d)[:10]: {c: float(sec.at[d, c]) for c in CHECK_COLS
                                      if c in sec.columns and pd.notna(sec.at[d, c])}
                        for d in sec.index if not _near or d in _near}
        except Exception:
            rep, sec_vals = None, None
        fin.attrs["data_check"] = _shared(rep)
        fin.attrs["sec_vals"] = _shared(sec_vals)
    m = compute_metrics(fin, capex_basis)
    attrs = dict(m.attrs)
    m = m.dropna(subset=["net_income", "ocf"])
    # A fiscal year filed days ago can arrive half-loaded (profit and cash flow, but not the working-capital and D&A
    # lines owner earnings need, in Yahoo or in the SEC data yet: Deere and Agilent in December 2026). Headlining it
    # would turn every score to "n/a", so the report ends at the last complete year and says so.
    attrs["partial_year"] = None
    if len(m) > 1 and pd.isna(m["owner_earnings"].iloc[-1]) and m["owner_earnings"].iloc[:-1].notna().any():
        attrs["partial_year"] = m.index[-1]
        m = m.iloc[:-1]
    m = m.tail(years)
    if m.empty:
        raise ValueError("No fiscal year had both net income and operating cash flow")
    m.attrs = attrs
    return m


def capital_allocation(m: pd.DataFrame, market_cap: float | None = None, cur: str = "$") -> dict | None:
    """Where the owner earnings went over the displayed years: dividends, net buybacks, acquisitions, borrowing.
    Buffett's question after "how much does the business earn" is "what does management do with it"."""
    if m.empty or (m["dividends"].isna().all() and m["net_buybacks"].isna().all()):
        return None
    oe = float(m["owner_earnings"].sum(min_count=1)) if m["owner_earnings"].notna().any() else np.nan
    div = float(m["dividends"].fillna(0).sum())
    nbb = float(m["net_buybacks"].fillna(0).sum())
    acq = float(m["acquisitions"].fillna(0).sum())
    debt = float(m["debt_net"].sum(min_count=1)) if "debt_net" in m.columns and m["debt_net"].notna().any() else np.nan
    returned = div + max(nbb, 0.0)
    sh = m["shares"].dropna() if "shares" in m.columns else pd.Series(dtype=float)
    share_chg = float(sh.iloc[-1] / sh.iloc[0] - 1) if len(sh) >= 2 and sh.iloc[0] > 0 else np.nan
    last = m.iloc[-1]
    last_returned = (0 if pd.isna(last["dividends"]) else last["dividends"]) + \
        (0 if pd.isna(last["net_buybacks"]) else last["net_buybacks"])
    yld = last_returned / market_cap if market_cap and market_cap > 0 else np.nan
    span = f"{fy_label(m.index[0])}–{fy_label(m.index[-1])}" if len(m) > 1 else fy_label(m.index[-1])

    parts = []
    if div:
        parts.append(f"{fmt_money(div, cur)} in dividends")
    if nbb > 0:
        parts.append(f"{fmt_money(nbb, cur)} in net buybacks")
    if pd.notna(oe) and oe > 0:
        head, joiner = f"Over {span}, the business produced {fmt_money(oe, cur)} of owner earnings", "and"
    elif pd.notna(oe):
        head = f"Over {span}, owner earnings added up to {fmt_money(oe, cur)} (spending ran ahead of cash profit)"
        joiner = "yet it" if returned > 0 else "and it"
    else:
        head, joiner = f"Over {span}, the business", "" 
    if returned > 0:
        share = f" ({returned / oe:.0%} of it)" if pd.notna(oe) and oe > 0 else ""
        line = f"{head} {joiner} returned {fmt_money(returned, cur)} to shareholders{share}: {_join(parts)}."
    else:
        line = f"{head} {joiner} returned nothing to shareholders through dividends or buybacks."
    line = re.sub(r"\s+", " ", line)
    if nbb < 0:
        line += f" It issued a net {fmt_money(-nbb, cur)} of new shares."
    if acq > 0.05 * max(abs(oe) if pd.notna(oe) else 0, 1.0):
        line += f" {fmt_money(acq, cur)} went on acquisitions."
    if pd.notna(debt) and abs(debt) > 0.05 * max(abs(oe) if pd.notna(oe) else 0, 1.0):
        line += (f" It borrowed a net {fmt_money(debt, cur)}." if debt > 0 else
                 f" It paid down a net {fmt_money(-debt, cur)} of debt.")
    if pd.notna(share_chg) and abs(share_chg) >= 0.005:
        line += f" Share count {'fell' if share_chg < 0 else 'rose'} {abs(share_chg):.1%}."
    if pd.notna(yld):
        line += (f" At today's price, last year's dividends and net buybacks are a {yld:.1%} shareholder yield.")
    warn = None
    if pd.notna(oe) and returned > 1.2 * max(oe, 0) and pd.notna(debt) and debt > 0:
        warn = ("Payouts ran ahead of owner earnings while debt rose: part of the dividends and buybacks was "
                "borrowed. Fine for a while; a habit of it weakens the balance sheet.")
    elif nbb > 0.2 * returned and pd.notna(share_chg) and share_chg >= 0.005:  # buybacks a real part of payouts
        warn = ("Buybacks didn't shrink the share count: repurchases mostly offset shares handed to employees, "
                "so they worked as a cost of stock pay rather than a return to owners.")
    return {"oe": oe, "dividends": div, "net_buybacks": nbb, "acquisitions": acq, "debt_net": debt,
            "returned": returned, "share_change": share_chg, "yield": yld, "line": line, "warning": warn}


_FIN_ALWAYS = re.compile(r"bank|insurance|capital markets|asset management|mortgage|reit\b|"
                         r"real estate investment trust|savings institution|security brokers|shell compan", re.I)
_FIN_WORDS = re.compile(r"credit services|financial|finance services", re.I)


def is_financial(m: pd.DataFrame, sector: str | None = None, industry: str | None = None) -> bool:
    """Banks, insurers, brokers and REITs earn money on their balance sheet, so operating cash flow,
    CapEx and working capital don't mean what they mean for other companies.

    Yahoo files Visa, Mastercard, S&P Global and Moody's under financial services too, but they are asset-light
    fee businesses that owner earnings describe well. In "Credit Services" and "Financial Data & Stock Exchanges"
    the balance sheet decides: lenders (American Express, Capital One) and exchanges holding clearing collateral
    (CME, ICE) carry assets or loans many times their revenue."""
    ind = industry or ""
    r = m.iloc[-1]
    rev, assets, recv = r.get("revenue"), r.get("total_assets"), r.get("receivables")

    def heavy(max_assets: float) -> bool:
        if pd.isna(rev) or rev <= 0 or pd.isna(assets):
            return True  # can't tell: keep the cautious answer
        return bool(assets > max_assets * rev or (pd.notna(recv) and recv > rev))

    if _FIN_ALWAYS.search(ind):
        return True
    if (sector or "").lower().startswith("real estate"):  # brokers and home-flippers aren't property owners
        return heavy(4)
    if re.search(r"credit services", ind, re.I):
        return heavy(3)
    if re.search(r"financial data|exchanges", ind, re.I):
        return heavy(6)
    if (sector or "").lower().startswith("financial") or _FIN_WORDS.search(ind):
        return True
    return bool(pd.isna(r.get("inventory")) and pd.isna(r.get("gross_profit"))
                and pd.notna(rev) and r["total_assets"] > 6 * rev)


OE_RATIO_MAX = 5.0  # above 500%, profit has nearly netted to zero and the percentage stops meaning anything


def oe_ratio(oe_sum: float, ni_sum: float) -> float:
    """Owner earnings / net income, or NaN when it isn't meaningful (no profit, or profit close to zero)."""
    if not ni_sum or ni_sum <= 0:
        return np.nan
    r = oe_sum / ni_sum
    return r if r <= OE_RATIO_MAX else np.nan


def cumulative_oe_ratio(m: pd.DataFrame) -> float:
    ok = m["owner_earnings"].notna()
    return oe_ratio(m.loc[ok, "owner_earnings"].sum(), m.loc[ok, "net_income"].sum())


def fy_label(d: pd.Timestamp) -> str:
    return f"FY{d.year}"


def fy_labels(m: pd.DataFrame) -> list[str]:
    labels = [fy_label(d) for d in m.index]
    if len(set(labels)) < len(labels):  # fiscal year-end moved: disambiguate by month
        labels = [f"FY{d.year}-{d.month:02d}" for d in m.index]
    return labels


# ---------------------------------------------------------------------------
# 3. Red-flag rules
# ---------------------------------------------------------------------------

@dataclass
class Flag:
    level: str  # "red" | "amber" | "green"
    check: str
    title: str
    detail: str


_ORDER = {"red": 0, "amber": 1, "green": 2}


def detect_flags(
    m: pd.DataFrame,
    accrual_limit: float = 0.05,
    bloat_margin: float = 0.05,
    capex_limit: float = 0.80,
    materiality: float = 0.005,
) -> list[Flag]:
    flags: list[Flag] = []

    # --- Accruals ratio ----------------------------------------------------
    acc = m["accruals_ratio"].dropna()
    if not acc.empty:
        breaches = acc[acc > accrual_limit]
        if not breaches.empty:
            # Sloan's signal is about the latest year: a single older spike that has since reversed is a warning,
            # not proof that profit is running ahead of cash today.
            latest_bad = acc.iloc[-1] > accrual_limit
            level = "red" if latest_bad or len(breaches) >= 2 else "amber"
            flags.append(Flag(
                level, "Accruals ratio",
                f"Accruals above {accrual_limit:.0%} in {len(breaches)} of {len(acc)} years",
                "; ".join(f"{fy_label(d)}: {v:.1%}" for d, v in breaches.items())
                + (". Reported profit is running ahead of the cash coming in." if level == "red" else
                   f". The latest year ({fy_label(acc.index[-1])}: {acc.iloc[-1]:.1%}) is back under the limit, "
                   "so watch whether it repeats."),
            ))
        else:
            flags.append(Flag(
                "green", "Accruals ratio",
                f"Accruals below {accrual_limit:.0%} in every year",
                f"Latest {fy_label(acc.index[-1])}: {acc.iloc[-1]:.1%}. Earnings are converting to cash.",
            ))

    # --- Cash divergence -----------------------------------------------------
    div = m[(m["net_income"] > 0) & (m["ocf"] < 0)]
    if not div.empty:
        flags.append(Flag(
            "red", "Cash divergence",
            "Profitable on paper, cash-negative from operations",
            ", ".join(fy_label(d) for d in div.index)
            + ": positive net income with negative operating cash flow.",
        ))

    # --- Working capital bloat ---------------------------------------------
    # Growth gaps alone over-flag businesses whose receivables are tiny (Costco's
    # are ~1% of sales). So a gap only counts if the build-up beyond what sales
    # growth justifies is material: >= materiality x revenue.
    why = {"Receivables": "Customers are taking longer to pay, or revenue is being booked before cash is earned.",
           "Inventory": "Stock is building faster than it sells: weaker demand than reported, or write-down risk."}
    for col, base, name in (("ar_growth", "receivables", "Receivables"), ("inv_growth", "inventory", "Inventory")):
        pair = m[[col, "rev_growth", base, "revenue"]].dropna()
        if pair.empty:
            continue
        prev = pair[base] / (1 + pair[col])
        excess = (pair[base] - prev * (1 + pair["rev_growth"])) / pair["revenue"]
        gap = pair[col] - pair["rev_growth"]
        over = gap > bloat_margin
        material = over & (excess >= materiality)
        if material.any():
            hits = pair[material]
            worst = excess[material].max()
            # Red only when the build-up is still happening in the latest year and is either large or repeated;
            # a build that has since stopped is a warning.
            latest_hit = bool(material.iloc[-1])
            level = "red" if latest_hit and (worst >= 3 * materiality or material.sum() >= 2) else "amber"
            caveat = ""
            if name == "Receivables" and (hits["rev_growth"] > 0.5).any():
                caveat = (" Caveat: in hypergrowth, year-end receivables track the last quarter's sales, which run "
                          "ahead of the full-year total, so check days sales outstanding in the 10-K before concluding.")
            flags.append(Flag(
                level, "Working capital bloat",
                f"{name} piling up faster than sales",
                "; ".join(
                    f"{fy_label(d)}: {name.lower()} {r[col]:+.1%} vs revenue {r['rev_growth']:+.1%} "
                    f"(excess build {excess[d]:.1%} of revenue)"
                    for d, r in hits.iterrows()
                ) + ". " + why[name] + caveat,
            ))
        elif over.any():
            flags.append(Flag(
                "green", "Working capital bloat",
                f"{name} outgrew sales, but immaterially",
                f"{name} beat revenue growth by more than {bloat_margin:.0%} pts in "
                f"{', '.join(fy_label(d) for d in pair.index[over])}, but the excess build was under "
                f"{materiality:.1%} of revenue each time ({name.lower()} are "
                f"{(pair[base] / pair['revenue']).iloc[-1]:.1%} of sales).",
            ))
        else:
            flags.append(Flag(
                "green", "Working capital bloat",
                f"{name} in line with sales",
                f"{name} growth stayed within {bloat_margin:.0%} pts of revenue growth in every year measured.",
            ))

    # --- CapEx intensity -----------------------------------------------------
    ci = m["capex_intensity"].dropna()
    lr = m.iloc[-1]
    if pd.notna(lr["ocf"]) and lr["ocf"] <= 0 and pd.notna(lr["capex"]) and lr["capex"] > 0:
        flags.append(Flag(
            "red", "CapEx intensity",
            "CapEx funded entirely from outside the business",
            f"{fy_label(m.index[-1])}: operating cash flow was {fmt_money(lr['ocf'])} while CapEx was "
            f"{fmt_money(lr['capex'])}. Every dollar of investment came from cash reserves, debt or equity.",
        ))
    elif not ci.empty:
        latest, d = ci.iloc[-1], ci.index[-1]
        steps = ci.diff().dropna()
        rising = len(ci) >= 3 and bool((steps.iloc[-2:] > 0).all()) and latest > 0.35
        trend = " and has risen for consecutive years" if rising else ""
        if latest > capex_limit:
            flags.append(Flag(
                "red", "CapEx intensity",
                f"CapEx eats {latest:.0%} of operating cash flow",
                f"{fy_label(d)}{trend}. Little cash is left for owners after reinvestment.",
            ))
        elif latest > 0.5 or rising:
            flags.append(Flag(
                "amber", "CapEx intensity",
                f"CapEx at {latest:.0%} of operating cash flow{' and rising' if rising else ''}",
                f"Path: {', '.join(f'{fy_label(x)} {v:.0%}' for x, v in ci.items())}. "
                "Check whether this is growth spend or the cost of standing still.",
            ))
        else:
            flags.append(Flag(
                "green", "CapEx intensity",
                f"CapEx only {latest:.0%} of operating cash flow",
                f"{fy_label(d)}. The business doesn't need most of its cash to stay competitive.",
            ))

    # --- Stock-based compensation -------------------------------------------
    sbc = m["sbc_to_ocf"].dropna()
    if not sbc.empty:
        latest, d = sbc.iloc[-1], sbc.index[-1]
        fcf_sbc = m.loc[d, "fcf_after_sbc"]
        detail = (f"{fy_label(d)}: stock comp was {latest:.0%} of operating cash flow; free cash flow after "
                  f"paying it would be {fmt_money(fcf_sbc)}. Operating cash flow adds stock comp back, but owners "
                  "pay for it through dilution.")
        if latest > 0.30:
            flags.append(Flag("red", "Stock-based comp", "Much of the 'cash flow' is paid in stock", detail))
        elif latest > 0.15:
            flags.append(Flag("amber", "Stock-based comp", "Stock comp inflates reported cash flow", detail))
        else:
            flags.append(Flag("green", "Stock-based comp", f"Stock comp only {latest:.0%} of operating cash flow",
                              detail))

    # --- Share count: is each owner's slice shrinking? -----------------------
    sh = m["shares"].dropna() if "shares" in m.columns else pd.Series(dtype=float)
    sh = sh[sh > 0]
    if len(sh) >= 3:
        years = max((sh.index[-1] - sh.index[0]).days / 365.25, 1)
        cagr = (sh.iloc[-1] / sh.iloc[0]) ** (1 / years) - 1
        detail = (f"Diluted share count went from {fmt_count(sh.iloc[0])} ({fy_label(sh.index[0])}) to "
                  f"{fmt_count(sh.iloc[-1])} ({fy_label(sh.index[-1])}), {cagr:+.1%} a year. ")
        if cagr > 0.05:
            flags.append(Flag("red", "Share count", f"Heavy dilution: shares up {cagr:.1%} a year",
                              detail + "Each share owns a shrinking slice, so per-share value can fall even "
                                       "while the business grows."))
        elif cagr > 0.02:
            flags.append(Flag("amber", "Share count", f"Shares up {cagr:.1%} a year",
                              detail + "New shares (usually stock comp or acquisitions) dilute existing owners."))
        else:
            flags.append(Flag("green", "Share count",
                              "Share count shrinking (buybacks)" if cagr < -0.005 else "No meaningful dilution",
                              detail + ("Buybacks are giving each remaining share a bigger slice." if cagr < -0.005
                                        else "Existing owners aren't being diluted.")))

    # --- Owner earnings vs GAAP ---------------------------------------------
    oe, ni = m["owner_earnings"].dropna(), m["net_income"][m["owner_earnings"].notna()]
    neg = oe[oe < 0]
    ratio = oe_ratio(oe.sum(), ni.sum())
    if not neg.empty:
        flags.append(Flag(
            "red", "Owner earnings",
            "Negative owner earnings",
            ", ".join(f"{fy_label(d)}" for d in neg.index)
            + ": after reinvestment the business consumed cash rather than producing it. "
            + (f"Cumulative owner earnings were {fmt_money(oe.sum())} against {fmt_money(ni.sum())} of net income."),
        ))
    elif ni.sum() > 0 and pd.isna(ratio):
        flags.append(Flag(
            "green", "Owner earnings",
            "Owner earnings far above GAAP net income",
            f"Cumulative over {len(m)} years: net income nearly netted to zero ({fmt_money(ni.sum())}) while owner "
            f"earnings totalled {fmt_money(oe.sum())}, so a percentage isn't meaningful. Big non-cash charges "
            "usually explain the gap; check them in the 10-K.",
        ))
    elif pd.notna(ratio):
        if ratio < 0.8:
            flags.append(Flag(
                "amber", "Owner earnings",
                f"Owner earnings only {ratio:.0%} of GAAP net income",
                f"Cumulative over {len(m)} years. GAAP profit overstates the cash owners could take out.",
            ))
        else:
            flags.append(Flag(
                "green", "Owner earnings",
                f"Owner earnings {ratio:.0%} of GAAP net income",
                f"Cumulative over {len(m)} years. Reported profit is backed by cash.",
            ))

    return sorted(flags, key=lambda f: _ORDER[f.level])


# ---------------------------------------------------------------------------
# 4. Formatting + tables
# ---------------------------------------------------------------------------

def currency_prefix(code: str | None) -> str:
    return "$" if not code or code.upper() == "USD" else f"{code.upper()} "


def fmt_money(v, cur: str = "$") -> str:
    if v is None or pd.isna(v):
        return "n/a"
    sign, a = ("-" if v < 0 else ""), abs(v)
    if a >= 1e12:
        return f"{sign}{cur}{a / 1e12:,.2f}T"
    if a >= 1e9:
        return f"{sign}{cur}{a / 1e9:,.2f}B"
    if a >= 1e6:
        return f"{sign}{cur}{a / 1e6:,.1f}M"
    return f"{sign}{cur}{a:,.0f}"


def fmt_pct(v, signed: bool = False) -> str:
    if v is None or pd.isna(v):
        return "n/a"
    return f"{v:+.1%}" if signed else f"{v:.1%}"


def fmt_count(v) -> str:
    """Share counts: 15.4B, 812.3M."""
    if v is None or pd.isna(v):
        return "n/a"
    a = abs(v)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"{v / div:.2f}".rstrip("0").rstrip(".") + suf
    return f"{v:,.0f}"


def fmt_x(v) -> str:
    return "n/a" if v is None or pd.isna(v) else f"{v:.2f}x"


TABLE_ROWS = [
    ("Revenue", "revenue", "money"),
    ("Net income (GAAP)", "net_income", "money"),
    ("+ Depreciation & amortization", "da", "money"),
    ("− Upfront payments netted against D&A", "da_netted_paid", "money"),
    ("+ Write-downs (impairments)", "impairment", "money"),
    ("− Capital expenditure (used)", "capex_used", "money"),
    ("− Increase in working capital", "wc_investment", "money"),
    ("= Owner earnings", "owner_earnings", "money"),
    ("Operating cash flow", "ocf", "money"),
    ("Free cash flow (OCF − CapEx)", "fcf", "money"),
    ("Stock-based compensation", "sbc", "money"),
    ("FCF after stock comp", "fcf_after_sbc", "money"),
    ("Owner earnings / net income", "oe_to_ni", "x"),
    ("Accruals ratio", "accruals_ratio", "pct"),
    ("Gross margin", "gross_margin", "pct"),
    ("Revenue growth", "rev_growth", "spct"),
    ("Receivables growth", "ar_growth", "spct"),
    ("Inventory growth", "inv_growth", "spct"),
    ("Days sales outstanding", "dso", "days"),
    ("Dividends paid", "dividends", "money"),
    ("Net buybacks (repurchases − shares issued)", "net_buybacks", "money"),
    ("Acquisitions", "acquisitions", "money"),
    ("Share count change", "share_change", "spct"),
    ("Total CapEx", "capex", "money"),
    ("Maintenance CapEx (Greenwald est.)", "maint_capex", "money"),
    ("CapEx / operating cash flow", "capex_intensity", "pct"),
]


def _fmt(kind: str, v, cur: str) -> str:
    return {
        "money": lambda: fmt_money(v, cur),
        "x": lambda: fmt_x(v),
        "pct": lambda: fmt_pct(v),
        "spct": lambda: fmt_pct(v, signed=True),
        "days": lambda: "n/a" if v is None or pd.isna(v) else f"{v:.0f} days",
    }[kind]()


OPTIONAL_ROWS = {"da_netted_paid"}  # rows shown only for the companies they apply to


def _rows_for(m: pd.DataFrame, rows) -> list:
    return [r for r in rows if r[1] not in OPTIONAL_ROWS
            or (r[1] in m.columns and bool((m[r[1]].fillna(0).abs() > 0).any()))]


def metrics_table(m: pd.DataFrame, cur: str = "$", rows=TABLE_ROWS) -> pd.DataFrame:
    rows = _rows_for(m, rows)
    labels = fy_labels(m)
    data = {lab: [_fmt(kind, m.iloc[i][col], cur) for _, col, kind in rows] for i, lab in enumerate(labels)}
    return pd.DataFrame(data, index=[r[0] for r in rows])


def metrics_csv(m: pd.DataFrame, currency: str = "USD", rows=TABLE_ROWS) -> str:
    """The yearly numbers as plain values for Excel or Google Sheets: money in full units, ratios as decimals."""
    unit = {"money": f" ({currency})", "x": " (x)", "pct": " (fraction)", "spct": " (fraction)", "days": " (days)"}
    rows = _rows_for(m, rows)
    labels = fy_labels(m)
    df = pd.DataFrame({lab: [m.iloc[i][col] if col in m.columns else np.nan for _, col, _ in rows]
                       for i, lab in enumerate(labels)},
                      index=pd.Index([name + unit[kind] for name, _, kind in rows], name="Metric"))
    return df.to_csv(float_format="%.6g")


def metrics_markdown(m: pd.DataFrame, cur: str = "$") -> str:
    t = metrics_table(m, cur)
    lines = ["| Metric | " + " | ".join(t.columns) + " |", "|---|" + "---:|" * len(t.columns)]
    for idx, row in t.iterrows():
        lines.append(f"| {idx} | " + " | ".join(row.values) + " |")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 5. 10-K text: fetch, extract, slice
# ---------------------------------------------------------------------------

def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


_BLOCK_TAGS = re.compile(r"(<(?:/?(?:p|div|tr|td|th|li|h[1-6]|table|section|ul|ol|dt|dd|blockquote|article|header"
                         r"|footer)\b[^>]*|br\b[^>]*)>)", re.I)


def html_to_text(html: str) -> str:
    import warnings

    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

    # Break only between block elements. Joining every text node with a space split words that filings style
    # across several <span>s ("Fina ncial", "Unresolve d"), which hid section headings.
    html = _BLOCK_TAGS.sub(r"\1\n", html)
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for tag in soup.find_all(re.compile(r"^ix:header$", re.I)):  # hidden XBRL block
        tag.decompose()
    return soup.get_text("").replace("\u200b", " ")


SEC_DEFAULT_UA = "10K-Forensic-Auditor/2.0 (educational research app; github.com)"


def sec_headers(user_agent: str | None) -> dict:
    return {"User-Agent": user_agent or SEC_DEFAULT_UA, "Accept-Encoding": "gzip, deflate"}


class SECAccessError(RuntimeError):
    pass


_SESSION: dict = {"s": None}
_SESSION_LOCK = threading.Lock()
_PACE = {"last": 0.0}
_PACE_LOCK = threading.Lock()
SEC_MIN_GAP = 0.11  # the SEC asks for at most 10 requests a second from one client


def _session() -> requests.Session:
    """One pooled session: reuses TCP/TLS connections (much faster than a new connection per request) and
    retries the SEC's occasional 429/5xx answers with backoff, honouring Retry-After."""
    with _SESSION_LOCK:
        if _SESSION["s"] is None:
            sess = requests.Session()
            retry = Retry(total=3, connect=2, read=2, backoff_factor=0.7, status_forcelist=(429, 500, 502, 503, 504),
                          allowed_methods=frozenset({"GET"}), respect_retry_after_header=True)
            ad = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=10)
            sess.mount("https://", ad)
            _SESSION["s"] = sess
        return _SESSION["s"]


def _pace():
    with _PACE_LOCK:
        wait = _PACE["last"] + SEC_MIN_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _PACE["last"] = time.monotonic()


def _sec_get(url: str, user_agent: str | None, timeout: int = 30) -> requests.Response:
    _pace()
    r = _session().get(url, headers=sec_headers(user_agent), timeout=timeout)
    if r.status_code == 403:
        raise SECAccessError(
            "The SEC refused the request. It requires a real contact email in every request: set "
            "SEC_USER_AGENT in the app's Secrets (e.g. \"Your Name you@example.com\") or fill in the "
            "SEC contact field in the sidebar."
        )
    r.raise_for_status()
    return r


_TICKER_MAP: dict = {"at": 0.0, "map": None}  # module-level, so it survives Streamlit reruns


def sec_ticker_map(user_agent: str | None = None) -> dict[str, int]:
    """Ticker -> CIK from the SEC's ~1 MB ticker file, downloaded at most once a day instead of on every lookup."""
    if _TICKER_MAP["map"] is None or time.time() - _TICKER_MAP["at"] > 86400:
        rows = _sec_get("https://www.sec.gov/files/company_tickers.json", user_agent).json().values()
        mp: dict[str, int] = {}
        rev: dict[int, tuple[str, str]] = {}
        for row in rows:  # the file is in market-cap order, so a company's first ticker is its main one
            t, c = str(row["ticker"]).upper(), int(row["cik_str"])
            mp.setdefault(t, c)
            rev.setdefault(c, (t, str(row.get("title") or t)))
        _TICKER_MAP.update(map=mp, rev=rev, at=time.time())
    return _TICKER_MAP["map"]


def sec_cik_tickers(user_agent: str | None = None) -> dict[int, tuple[str, str]]:
    """CIK -> (main ticker, company name), for companies listed today."""
    sec_ticker_map(user_agent)
    return _TICKER_MAP.get("rev") or {}


_TTL_CACHE: dict = {}
_TTL_LOCK = threading.Lock()


_KEY_LOCKS: dict = {}


def _ttl_cached(key, ttl: float, fn):
    """A tiny shared cache for SEC answers several features need (the submissions feed is read for the filing
    record, the profile and the 10-K fetch), so one report makes one request instead of three. Callers asking
    for the same key at the same moment wait for one download instead of each starting their own."""
    with _TTL_LOCK:
        hit = _TTL_CACHE.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        lock = _KEY_LOCKS.setdefault(key, threading.Lock())
    with lock:
        with _TTL_LOCK:
            hit = _TTL_CACHE.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        val = fn()
    with _TTL_LOCK:
        if len(_KEY_LOCKS) > 1000:
            _KEY_LOCKS.clear()
        _TTL_CACHE[key] = (time.time(), val)
        if len(_TTL_CACHE) > 300:  # keep memory bounded on a small server
            for k in sorted(_TTL_CACHE, key=lambda k: _TTL_CACHE[k][0])[:100]:
                _TTL_CACHE.pop(k, None)
    return val


_SUB_COLS = ("form", "filingDate", "items", "accessionNumber", "primaryDocument", "reportDate")


def _slim_submissions(j: dict) -> dict:
    """Only the parts of the SEC's submissions feed the app reads. The full feed carries a dozen columns for up
    to 1,000 filings plus addresses and former names; kept whole for hundreds of companies it was most of the
    server's memory."""
    rec = (j.get("filings") or {}).get("recent") or {}
    return {"name": j.get("name"), "sic": j.get("sic"), "sicDescription": j.get("sicDescription"),
            "tickers": j.get("tickers"),
            "filings": {"recent": {k: rec.get(k) or [] for k in _SUB_COLS},
                        "files": (j.get("filings") or {}).get("files") or []}}


def sec_submissions(cik: int, user_agent: str | None = None) -> dict:
    return _ttl_cached(("sub", int(cik)), 3600, lambda: _slim_submissions(_sec_get(
        f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", user_agent).json()))


# A company that reorganised under a new holding company keeps its ticker, but the SEC lists the ticker under the new
# registrant, which has no annual report (or XBRL history) until its first 10-K. Until then the filings that matter
# are the old registrant's. new CIK -> predecessor CIK.
PREDECESSOR_CIK = {
    2115436: 34088,  # ExxonMobil Holdings Corp (2026 holding-company reorganisation) -> Exxon Mobil Corp
}


def sec_cik(ticker: str, user_agent: str | None = None) -> int:
    cik = sec_ticker_map(user_agent).get(ticker.upper().replace(".", "-"))
    if cik is None:
        raise ValueError(f"{ticker} isn't in the SEC's list of US filers")
    return int(cik)


FILING_EVENT_TEXT = {
    "restate": "Said past financial statements can no longer be relied on (8-K Item 4.02, a restatement)",
    "late": "Couldn't file a periodic report on time (Form NT)",
    "auditor": "Changed auditor (8-K Item 4.01)",
    "amend": "Amended an annual report",
}


def sec_filing_events(ticker: str, user_agent: str | None = None, years: int = 5) -> dict:
    """Filing-history red flags of the kind Audit Analytics tracks, from the SEC's free submissions feed:
    restatements (8-K Item 4.02), late-filing notices (Form NT), auditor changes (8-K Item 4.01) and amended
    annual reports. One request, plus older-filing pages only if the recent list doesn't reach back `years`."""
    cik = sec_cik(ticker, user_agent)
    sub = sec_submissions(cik, user_agent)
    cutoff = (pd.Timestamp.today() - pd.DateOffset(years=years)).strftime("%Y-%m-%d")
    blocks = [sub["filings"]["recent"]]
    if cik in PREDECESSOR_CIK:  # a new holding company: its history is the predecessor's
        try:
            blocks.append(sec_submissions(PREDECESSOR_CIK[cik], user_agent)["filings"]["recent"])
        except Exception:
            pass
    if blocks[0]["filingDate"] and min(blocks[0]["filingDate"]) > cutoff:
        for f in sub["filings"].get("files", [])[:3]:
            if f.get("filingTo", "") >= cutoff:
                try:
                    blocks.append(_sec_get(f"https://data.sec.gov/submissions/{f['name']}", user_agent).json())
                except Exception:
                    pass
    events, annual, earnings = [], set(), set()
    for b in blocks:
        n = len(b["form"])
        items = b.get("items") or [""] * n
        for i in range(n):
            d, form = b["filingDate"][i], b["form"][i]
            if d < cutoff:
                continue
            if form in ("10-K", "20-F", "40-F"):
                annual.add(form)
            it = str(items[i] or "")
            if form == "8-K" and "2.02" in it:
                earnings.add(d)  # results of operations: the earnings release
            kind = ("late" if form.startswith("NT ") else
                    "amend" if form in ("10-K/A", "20-F/A", "40-F/A", "10-KT/A") else
                    "restate" if form in ("8-K", "8-K/A") and "4.02" in it else
                    "auditor" if form in ("8-K", "8-K/A") and "4.01" in it else None)
            if kind:
                acc = b["accessionNumber"][i].replace("-", "")
                events.append({"kind": kind, "form": form, "date": d,
                               "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{b['primaryDocument'][i]}"})
    events.sort(key=lambda e: e["date"], reverse=True)
    return {"events": events, "since": cutoff, "files_8k": "10-K" in annual or not annual,
            "earnings": sorted(earnings)}


def filing_record_flags(rec: dict) -> list[Flag]:
    """Turn filing events into flags. A single amended 10-K is usually routine (adding the proxy section later),
    so it's shown but not counted as a warning; restatements and late filings are."""
    ev = rec.get("events", [])
    since = rec.get("since", "")[:4]
    by = {k: [e for e in ev if e["kind"] == k] for k in FILING_EVENT_TEXT}
    recent_cut = (pd.Timestamp.today() - pd.DateOffset(years=2)).strftime("%Y-%m-%d")
    out = []
    if by["restate"]:
        out.append(Flag("red", "Filing record", f"Restated its financials ({len(by['restate'])}× since {since})",
                        "Non-reliance notices (8-K Item 4.02) say earlier financial statements were wrong. "
                        "About 3% of companies a year restate; it's the clearest sign that reported numbers failed."))
    if by["late"]:
        lvl = "red" if any(e["date"] >= recent_cut for e in by["late"]) else "amber"
        out.append(Flag(lvl, "Filing record", f"Filed late {len(by['late'])}× since {since}",
                        "A Form NT means the company couldn't finish a 10-K or 10-Q on time, often because the "
                        "books or the audit weren't ready. Recurring reports are routine, so missing one is a red flag."))
    if by["auditor"]:
        # One switch usually takes two 8-Ks (the old auditor leaving, the new one appointed), so filings within
        # 90 days of each other count as a single change.
        dates = sorted(pd.Timestamp(e["date"]) for e in by["auditor"])
        changes = 1 + sum(1 for a, b in zip(dates, dates[1:]) if (b - a).days > 90)
        out.append(Flag("red" if changes >= 2 else "amber", "Filing record",
                        f"Changed auditor {changes}× since {since}",
                        "Auditor changes (8-K Item 4.01) are often routine, but roughly 3 in 10 restating companies "
                        "changed auditor the year before. Read the 8-K for disagreements."))
    if len(by["amend"]) >= 2:
        out.append(Flag("amber", "Filing record", f"Amended its annual report {len(by['amend'])}× since {since}",
                        "One amendment is usually routine (adding Part III later). Several deserve a look: "
                        "amendments sometimes carry restated numbers or a new audit opinion."))
    if not out:
        extra = (" (one routine-looking amended annual report)" if by["amend"] else "")
        scope = "late filings, restatements or auditor changes" if rec.get("files_8k", True) else "late filings"
        out.append(Flag("green", "Filing record", f"Clean filing record since {since}",
                        f"No {scope} in the SEC's records{extra}."))
    return out


# Revenue concepts that 10-K and 20-F filers tag; each answer carries the currency it was reported in.
_REVENUE_CONCEPTS = ("us-gaap/RevenueFromContractWithCustomerExcludingAssessedTax", "us-gaap/Revenues",
                     "ifrs-full/Revenue", "ifrs-full/RevenueFromContractsWithCustomers")


def sec_revenue_by_currency(ticker: str, user_agent: str | None = None) -> dict[str, dict[str, float]]:
    """Full-year revenue as reported to the SEC, by currency: {"TWD": {"2025-12-31": 3.81e12, ...}, "USD": {...}}.
    Small per-concept requests (not the multi-MB company-facts file)."""
    cik = sec_cik(ticker, user_agent)
    out: dict[str, dict[str, float]] = {}

    def one(concept: str) -> dict:
        try:
            return _sec_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/{concept}.json",
                            user_agent, timeout=20).json()
        except Exception:
            return {}
    with ThreadPoolExecutor(len(_REVENUE_CONCEPTS)) as ex:  # four small requests side by side, merged in order
        answers = list(ex.map(one, _REVENUE_CONCEPTS))
    for j in answers:
        for unit, facts in (j.get("units") or {}).items():
            if not re.fullmatch(r"[A-Z]{3}", unit) or not isinstance(facts, list):
                continue
            for x in facts:
                if (x.get("fp") != "FY" or not str(x.get("form", "")).startswith(("10-K", "20-F", "40-F"))
                        or not x.get("end") or not x.get("val")):
                    continue
                if x.get("start") and (pd.Timestamp(x["end"]) - pd.Timestamp(x["start"])).days < 300:
                    continue  # a quarter or half-year inside an annual filing
                out.setdefault(unit, {})[x["end"]] = float(x["val"])
    return out


def match_currency(rev_by_ccy: dict[str, dict[str, float]], revenue: pd.Series, tol: float = 0.15) -> str | None:
    """The currency whose SEC-reported revenue matches the statements' revenue for the same fiscal year (within
    15%). Matching on numbers, not just picking the most common unit, catches companies whose SEC filings and
    Yahoo data use different currencies."""
    rev = revenue.dropna()

    def pick(t: float, need: int) -> str | None:
        best: tuple[str, int] | None = None
        for unit, by_end in rev_by_ccy.items():
            ends = [(pd.Timestamp(e), v) for e, v in by_end.items()]
            hits = sum(1 for d, v in rev.items()
                       if any(abs((e - pd.Timestamp(d)).days) <= 10 and sv and abs(v / sv - 1) <= t for e, sv in ends))
            if hits >= need and (best is None or hits > best[1]):
                best = (unit, hits)
        return best[0] if best else None
    # A close match first; a loose one (gross against net sales) must hold in two years when the filer has used more
    # than one currency, since one loose hit can be chance (Diageo's net sales in dollars near its old sterling gross)
    return pick(0.02, 1) or pick(tol, 2 if len(rev_by_ccy) > 1 else 1)


def sic_is_financial(sic: int | None) -> bool:
    """SIC 6000-6411 covers banks, savings institutions, credit, brokers and insurers; 6798 is REITs. Health plans
    (6324: UnitedHealth, Elevance, Cigna, Humana) are left out: Yahoo files them under healthcare, they hold little
    besides receivables and cash against huge revenue, and owner earnings describes them well."""
    return bool(sic) and sic != 6324 and (6000 <= sic <= 6411 or sic == 6798)


def sec_profile(ticker: str, user_agent: str | None = None) -> dict:
    """Company facts from SEC's submissions API: annual form type, legal name and SIC industry.
    Used when Yahoo's profile endpoint is blocked (common on shared cloud IPs)."""
    try:
        cik = sec_cik(ticker, user_agent)
        sub = sec_submissions(cik, user_agent)
    except Exception:
        return {}
    forms = sub.get("filings", {}).get("recent", {}).get("form", [])
    form = next((f for f in forms if f in ("10-K", "20-F", "40-F")), None)
    if form is None and any(f in ("10-Q", "8-K", "8-K12B") for f in forms) and "6-K" not in forms:
        # A new holding company has no annual report of its own yet (ExxonMobil Holdings, set up in a 2026
        # reorganisation, kept the XOM ticker). Its other filings still say what kind of filer it is: 10-Qs and
        # 8-Ks are US forms with dollar statements (foreign companies file 6-Ks), so it's treated as a 10-K filer.
        # Without this its currency counted as unverified and the market cap was dropped: no Altman Z, no yield.
        form = "10-K"
    sic_raw = str(sub.get("sic") or "")
    sic = int(sic_raw) if sic_raw.isdigit() else None
    industry = (sub.get("sicDescription") or "").strip() or None
    return {"form": form, "name": sub.get("name"), "industry": industry, "sic": sic,
            "financial": sic_is_financial(sic)}


def sec_annual_form(ticker: str, user_agent: str | None = None) -> str | None:
    """'10-K' for US filers (USD statements), '20-F'/'40-F' for foreign filers, None if unknown."""
    return sec_profile(ticker, user_agent).get("form")


ANNUAL_FORMS = ("10-K", "20-F", "40-F")


def edgar_latest_annual(ticker: str, user_agent: str | None = None) -> dict:
    """Latest annual report from SEC EDGAR (no API key needed): a 10-K for US companies, a 20-F for most
    foreign ones. Canadian 40-F filers keep the annual report and MD&A in exhibits, so they get a clear message."""
    cik = sec_cik(ticker, user_agent)
    sub = sec_submissions(cik, user_agent)
    if cik in PREDECESSOR_CIK and not any(f in ANNUAL_FORMS for f in sub["filings"]["recent"]["form"]):
        cik = PREDECESSOR_CIK[cik]  # no annual report of its own yet: the predecessor's latest one
        sub = sec_submissions(cik, user_agent)
    recent = sub["filings"]["recent"]
    for i, form in enumerate(recent["form"]):
        if form not in ANNUAL_FORMS:
            continue
        if form == "40-F":
            raise ValueError(f"{ticker} files a Form 40-F (the Canadian annual report), which keeps the MD&A and annual "
                             "information form in separate exhibits that can't be fetched automatically. Use "
                             "**Upload PDF** or **Paste sections** instead.")
        acc = recent["accessionNumber"][i].replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{recent['primaryDocument'][i]}"
        doc = _sec_get(url, user_agent, timeout=90)
        return {
            "text": html_to_text(doc.text),
            "url": url,
            "form": form,
            "filed": recent["filingDate"][i],
            "period": recent["reportDate"][i],
            "company": sub.get("name", ticker),
        }
    raise ValueError(f"No 10-K or 20-F in {ticker}'s recent SEC filings.")


edgar_latest_10k = edgar_latest_annual  # old name, kept for anything that still imports it


# --- SEC XBRL "company facts": the same statements, exactly as filed ---------

XBRL_TAGS: dict[str, list[str]] = {
    "revenue": ["Revenues", "RegulatedAndUnregulatedOperatingRevenue",  # the second: utilities (NextEra)
                "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
                "RevenuesNetOfInterestExpense"],
    "gross_profit": ["GrossProfit"],
    "net_income": ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"],
    "net_income_cont": ["IncomeLossFromContinuingOperations"],
    "net_income_disc": ["IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity",
                        "IncomeLossFromDiscontinuedOperationsNetOfTax"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
           "DepreciationAmortizationAndAccretionNet"],  # else depreciation + intangible amortisation (Broadcom)
    "impairment": ["AssetImpairmentCharges", "GoodwillAndIntangibleAssetImpairment", "GoodwillImpairmentLoss",
                   "ImpairmentOfIntangibleAssetsExcludingGoodwill", "ImpairmentOfLongLivedAssetsHeldForUse"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"],
    "issuance": ["ProceedsFromIssuanceOfCommonStock", "ProceedsFromStockOptionsExercised"],
    "acquisitions": ["PaymentsToAcquireBusinessesNetOfCashAcquired", "PaymentsToAcquireBusinessesGross"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "total_assets": ["Assets"],
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent",
                    "AccountsNotesAndLoansReceivableNetCurrent"],
    "inventory": ["InventoryNet"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "ppe": ["PropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"],
    "current_assets": ["AssetsCurrent"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "current_debt": ["DebtCurrent", "LongTermDebtCurrent", "ShortTermBorrowings"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "ebit": ["OperatingIncomeLoss"],
    "operating_income": ["OperatingIncomeLoss"],
    "retained_earnings": ["RetainedEarningsAccumulatedDeficit"],
    "total_liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "lt_investments": ["LongTermInvestments", "MarketableSecuritiesNoncurrent"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"],
}
# Foreign companies filing a 20-F under IFRS use the IFRS taxonomy instead (Sony, TSMC, Novo Nordisk, SAP, Shell...)
IFRS_TAGS: dict[str, list[str]] = {
    "revenue": ["Revenue", "RevenueFromContractsWithCustomers"],
    "gross_profit": ["GrossProfit"],
    "net_income": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "net_income_cont": ["ProfitLossFromContinuingOperationsAttributableToOwnersOfParent"],
    "net_income_disc": ["ProfitLossFromDiscontinuedOperationsAttributableToOwnersOfParent",
                        "ProfitLossFromDiscontinuedOperations"],
    "da": ["DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense",
           "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
           "AdjustmentsForDepreciationExpense", "DepreciationExpense"],
    "impairment": ["AdjustmentsForImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss"],
    "dividends": ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities"],
    "buybacks": ["PaymentsToAcquireOrRedeemEntitysShares"],
    "issuance": ["ProceedsFromIssuingShares"],
    "acquisitions": ["CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities"],
    "capex": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
              "PurchaseOfPropertyPlantAndEquipment"],
    "ocf": ["CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivitiesContinuingOperations"],
    "total_assets": ["Assets"],
    "receivables": ["TradeAndOtherCurrentReceivables", "CurrentTradeReceivables", "TradeReceivables"],
    "inventory": ["Inventories"],
    "sbc": ["AdjustmentsForSharebasedPayments", "ExpenseFromSharebasedPaymentTransactionsWithEmployees"],
    "ppe": ["PropertyPlantAndEquipment"],
    "current_assets": ["CurrentAssets"],
    "cash": ["CashAndCashEquivalents"],
    "current_liabilities": ["CurrentLiabilities"],
    "current_debt": ["CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings", "ShorttermBorrowings",
                     "CurrentPortionOfLongtermBorrowings"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "ebit": ["ProfitLossFromOperatingActivities"],
    "operating_income": ["ProfitLossFromOperatingActivities"],
    "retained_earnings": ["RetainedEarnings"],
    "total_liabilities": ["Liabilities"],
    "equity": ["EquityAttributableToOwnersOfParent", "Equity"],
    "long_term_debt": ["NoncurrentPortionOfNoncurrentBorrowings", "LongtermBorrowings"],
    "shares": ["AdjustedWeightedAverageShares", "WeightedAverageShares"],
}
# Other lines in the same filing that can stand for a checked item. Yahoo sometimes takes revenue before "other
# income" (Chevron), profit before discontinued operations, or CapEx including capitalised software (Snowflake);
# a figure matching one of these is the same number under a different heading, not a data error.
CHECK_ALTS: dict[str, dict[str, list[str]]] = {
    "us-gaap": {
        "revenue": ["Revenues", "RegulatedAndUnregulatedOperatingRevenue",
                    "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet",
                    "RevenuesNetOfInterestExpense"],
        "net_income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic",
                       "IncomeLossFromContinuingOperations",
                       "IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest"],
        "ocf": ["NetCashProvidedByUsedInOperatingActivities",
                "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
        "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                  "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherPropertyPlantAndEquipment"],
    },
    "ifrs-full": {
        "revenue": ["Revenue", "RevenueFromContractsWithCustomers"],
        "net_income": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss",
                       "ProfitLossAttributableToOrdinaryEquityHoldersOfParentEntity",  # banks: after AT1 coupons
                       "ProfitLossFromContinuingOperationsAttributableToOwnersOfParent",
                       "ProfitLossFromContinuingOperations"],
        "ocf": ["CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivitiesContinuingOperations"],
        "capex": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                  "PurchaseOfPropertyPlantAndEquipment"],
    },
}
# Lines Yahoo often folds into CapEx: capitalised software, intangibles, and equipment leased to customers
# (Caterpillar's and Deere's finance arms)
CAPEX_ADDONS = {"us-gaap": ["PaymentsToDevelopSoftware", "PaymentsForSoftware", "PaymentsToAcquireSoftware",
                            "CapitalizedComputerSoftwareAdditions", "PaymentsToAcquireIntangibleAssets",
                            "PaymentsToAcquireEquipmentOnLease", "PaymentsForConstructionInProcess",
                            "PaymentsToAcquireOtherProductiveAssets"],
                "ifrs-full": ["PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
                              "PurchaseOfIntangibleAssets"]}
# Working capital as the filing's cash-flow statement itemises it, for the newest year when Yahoo hasn't loaded it.
# US GAAP "IncreaseDecreaseIn..." values are positive when the balance grows; IFRS "AdjustmentsFor..." lines are
# already in cash terms. Totals that would double count their own parts are left out.
WC_SKIP = re.compile(r"Cash|OperatingCapital$|OperatingAssets$|OperatingLiabilities$|DeferredIncomeTax|Restricted|"
                     r"Deposits|Securities|Loans|Investments|FinanceReceivable|Derivative", re.I)
WC_LIAB = re.compile(r"Liabilit|Payable|Accrued|DeferredRevenue|DeferredIncome|CustomerAdvances|Customer.*Deposit|"
                     r"ContractWithCustomerLiability|DueTo|Provision", re.I)
SEC_FACTS_VERSION = "2027-01-02c"  # bump when the tags or alternates change, so cached SEC data is rebuilt
ANNUAL_XBRL_FORMS = ("10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A")
XBRL_DURATION = {"revenue", "gross_profit", "net_income", "net_income_cont", "net_income_disc", "da", "impairment",
                 "dividends", "buybacks", "issuance", "acquisitions",
                 "change_wc", "capex", "ocf", "sbc", "sga", "ebit", "operating_income",
                 "shares"}
XBRL_STATEMENT = {"revenue": "income", "gross_profit": "income", "net_income": "income", "net_income_cont": "income",
                  "net_income_disc": "income", "impairment": "cashflow", "change_wc": "cashflow",
                  "dividends": "cashflow", "buybacks": "cashflow", "issuance": "cashflow", "acquisitions": "cashflow",
                  "da": "cashflow", "capex": "cashflow",
                  "ocf": "cashflow", "sbc": "cashflow", "sga": "income", "ebit": "income", "operating_income": "income",
                  "shares": "income"}  # everything else lives on the balance sheet


def _xbrl_annual(fact: dict, duration: bool, unit: str | None = None) -> pd.Series | None:
    """One value per fiscal year from annual reports (10-K, 20-F or 40-F), in `unit` (the reporting currency, or
    "shares"). A fact only in another unit is skipped: 20-F filers often tag a dollar convenience translation of
    the latest year, which would otherwise get mixed into a run of yen or euro figures.

    Plain Python over the raw facts, with dates kept as ISO strings until the end: a big filer has tens of thousands
    of facts, and building a Timestamp and a small DataFrame for each tag was most of the time spent reading its
    filings."""
    units = fact.get("units", {})
    if unit is not None:
        vals = units.get(unit)
        if not vals:
            return None
    else:
        vals = units.get("USD") or (next(iter(units.values())) if units else [])
    rows = []
    for v in vals:
        if v.get("form") not in ANNUAL_XBRL_FORMS:
            continue
        end = v["end"]
        if duration:
            start = v.get("start")
            if start is None or not 350 <= (_iso(end) - _iso(start)).days <= 380:
                continue  # 12-month periods only (52/53-week years included)
        rows.append((v.get("filed", ""), end, v["val"]))
    if not rows:
        return None
    rows.sort(key=_first)  # stable: same order as the pandas sort this replaced
    latest: dict[str, float] = {}
    for _, end, val in rows:
        latest[end] = val  # latest filing wins = restated figure
    ends = sorted(latest)
    return pd.Series([float(latest[e]) for e in ends], name="val",
                     index=pd.DatetimeIndex([pd.Timestamp(e) for e in ends], name="end"))


def _first(row: tuple):
    return row[0]


@functools.lru_cache(maxsize=4096)
def _iso(d: str) -> dt.date:
    return dt.date.fromisoformat(d[:10])


def _reporting_currency(tax: dict, tags: dict[str, list[str]]) -> str | None:
    """The currency of the company's newest annual headline facts (USD for most, JPY for Sony, TWD for TSMC).
    Newest, not most common: Diageo moved from pounds to dollars in 2024. When two currencies share the newest
    year (a dollar convenience translation next to TSMC's Taiwan dollars), the one with more facts wins."""
    count: dict[str, int] = {}
    newest: dict[str, str] = {}
    for metric in ("net_income", "total_assets", "revenue", "ocf"):
        for tag in tags.get(metric, []):
            for u, vals in tax.get(tag, {}).get("units", {}).items():
                if u.isalpha() and len(u) == 3:
                    ann = [v for v in vals if v.get("form") in ANNUAL_XBRL_FORMS]
                    count[u] = count.get(u, 0) + len(ann)
                    if ann:
                        newest[u] = max(newest.get(u, ""), max(v["end"] for v in ann))
    if not newest:
        return None
    top = max(newest.values())
    return max((u for u in newest if newest[u] == top), key=lambda u: count[u])


def _latest_annual(tax: dict, tags: list[str]) -> pd.Timestamp | None:
    ends = [pd.Timestamp(v["end"]) for t in tags for vals in tax.get(t, {}).get("units", {}).values()
            for v in vals if v.get("form") in ANNUAL_XBRL_FORMS]
    return max(ends) if ends else None


def _pretty_tag(tag: str) -> str:
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", tag).lower()
    return (words.replace("revenue from contract with customer", "contract revenue")
            .replace("payments to acquire ", "").replace("purchase of ", "")
            .replace(" classified as investing activities", "").replace("net cash provided by used in ", "")
            .replace("cash flows from used in ", "").replace(" excluding assessed tax", "")
            .replace(" including assessed tax", " incl. taxes collected").strip())


TTM_FORMS = ANNUAL_XBRL_FORMS + ("10-Q", "10-Q/A")


def _durations(fact: dict, unit: str) -> pd.Series | None:
    """Every period a fact was reported for (quarters, year-to-date, full years), latest filing winning."""
    rows = [(v.get("filed", ""), v["start"], v["end"], v["val"])
            for v in fact.get("units", {}).get(unit) or [] if "start" in v and v.get("form") in TTM_FORMS]
    if not rows:
        return None
    rows.sort(key=_first)  # stable: same order as the pandas sort this replaced
    latest: dict[tuple, float] = {}
    for _, s0, e0, val in rows:
        latest[(s0, e0)] = val
    keys = sorted(latest)
    idx = pd.MultiIndex.from_arrays([pd.DatetimeIndex([pd.Timestamp(k[0]) for k in keys]),
                                     pd.DatetimeIndex([pd.Timestamp(k[1]) for k in keys])], names=["start", "end"])
    return pd.Series([float(latest[k]) for k in keys], index=idx, name="val")


def _near(a: pd.Timestamp, b: pd.Timestamp, days: int = 10) -> bool:
    return abs((a - b).days) <= days


def _ttm_value(d: pd.Series | None, start: pd.Timestamp, end: pd.Timestamp) -> tuple[float, float, float] | None:
    """Latest twelve months = last full fiscal year + this year so far - the same months a year earlier.
    Returns (ttm, year_to_date, year_to_date_a_year_earlier), or None if any piece wasn't filed."""
    if d is None:
        return None
    ytd = prior = fy = None
    for (s0, e0), v in d.items():
        days = (e0 - s0).days
        if _near(s0, start, 5) and _near(e0, end, 5):
            ytd = v
        elif _near(s0, start - pd.DateOffset(years=1)) and _near(e0, end - pd.DateOffset(years=1)):
            prior = v
        elif 350 <= days <= 380 and _near(e0, start - pd.Timedelta(days=1)):
            fy = v
    if ytd is None or prior is None or fy is None:
        return None
    return fy + ytd - prior, ytd, prior


def sec_ttm(tax: dict, currency: str | None) -> dict | None:
    """The latest twelve months from the 10-Q filings, for a company whose newest quarter ends after its newest
    annual report. Flows only (profit, cash flow, CapEx, working capital): the same owner-earnings formula as the
    annual audit, brought up to date."""
    if not currency:
        return None

    def durs(tag: str) -> pd.Series | None:
        return _durations(tax[tag], currency) if tag in tax else None

    ni_tags = [t for t in XBRL_TAGS["net_income"] if t in tax]
    if not ni_tags:
        return None
    nid = durs(ni_tags[0])
    if nid is None:
        return None
    annual_ends = [e for (s0, e) in nid.index if 350 <= (e - s0).days <= 380]
    q = [(s0, e) for (s0, e) in nid.index if (e - s0).days < 350]
    if not q or not annual_ends:
        return None
    end = max(e for _, e in q)
    if end <= max(annual_ends):
        return None  # the annual report is already the latest word
    start = min(s0 for s0, e in q if e == end)  # year to date, not the three-month quarter

    def metric(tags: list[str]) -> tuple[float, float, float] | None:
        for t in tags:
            v = _ttm_value(durs(t), start, end)
            if v is not None:
                return v
        return None

    out = {"start": start, "end": end}
    for key in ("revenue", "net_income", "ocf", "capex", "sbc", "impairment", "dividends", "buybacks"):
        v = metric(XBRL_TAGS[key])
        out[key] = v[0] if v else np.nan
        if key == "revenue" and v and v[2]:
            out["ytd_revenue_growth"] = v[1] / v[2] - 1
    da = metric(XBRL_TAGS["da"])
    if da is None:
        dep, amort = metric(["Depreciation"]), metric(["AmortizationOfIntangibleAssets"])
        da = (dep[0] + (amort[0] if amort else 0.0),) if dep else None
    out["da"] = da[0] if da else np.nan
    agg = metric(["IncreaseDecreaseInOperatingCapital"])
    if agg:
        wc_inv = agg[0]
    else:
        parts = [(t, metric([t])) for t in tax if t.startswith("IncreaseDecreaseIn") and not WC_SKIP.search(t[18:])]
        parts = [(t, v) for t, v in parts if v is not None]
        wc_inv = sum((-v[0] if WC_LIAB.search(t[18:]) and "AssetsAndLiabilities" not in t else v[0])
                     for t, v in parts) if parts else np.nan
    out["wc_investment"] = wc_inv
    if pd.isna(out["net_income"]) or pd.isna(out["ocf"]):
        return None
    capex = abs(out["capex"]) if pd.notna(out["capex"]) else np.nan
    out["capex"] = capex
    out["fcf"] = out["ocf"] - capex if pd.notna(capex) else np.nan
    imp = out["impairment"] if pd.notna(out["impairment"]) else 0.0
    out["owner_earnings"] = (out["net_income"] + (out["da"] if pd.notna(out["da"]) else 0.0) + imp - capex - wc_inv
                             if pd.notna(capex) and pd.notna(wc_inv) else np.nan)
    out["oe_to_ni"] = (out["owner_earnings"] / out["net_income"]
                       if pd.notna(out["owner_earnings"]) and out["net_income"] > 0 else np.nan)
    return out


def _eps_annual(fact: dict, currency: str | None) -> pd.Series | None:
    """Annual earnings per share from a fact (units like 'USD/shares'), by fiscal year-end."""
    units = fact.get("units") or {}
    key = next((k for k in units if k.endswith("/shares") and (currency is None or k.startswith(currency))), None)
    if key is None:
        return None
    vals = {}
    for x in units[key]:
        if x.get("form") not in ("10-K", "20-F", "40-F", "10-K/A", "20-F/A") or not x.get("start") or not x.get("end"):
            continue
        if (pd.Timestamp(x["end"]) - pd.Timestamp(x["start"])).days < 300:
            continue
        vals[pd.Timestamp(x["end"])] = float(x["val"])  # later filings overwrite: restated figures win
    return pd.Series(vals).sort_index() if vals else None


def same_basis(yahoo_inc: pd.DataFrame, sec_inc: pd.DataFrame, sec_ccy: str | None, fin_ccy: str | None) -> bool:
    """Whether the SEC statements can check Yahoo's: the same reporting currency. Known currencies are compared
    directly. When Yahoo's currency is unknown (its profile is often blocked on cloud servers), revenue that agrees
    within 5% in two or more years shows the two are in the same currency (TSMC in TWD, Alibaba in CNY), so foreign
    filers get checked too instead of only dollar filers."""
    if fin_ccy:
        return (sec_ccy or "USD") == fin_ccy
    if (sec_ccy or "USD") == "USD":
        return True

    def rev(f):
        for lab in LABELS["revenue"]:
            if lab in f.index:
                return pd.to_numeric(f.loc[lab], errors="coerce").dropna()
        return pd.Series(dtype=float)
    a, b = rev(yahoo_inc), rev(sec_inc)
    hits = 0
    for d, v in a.items():
        near = [x for x in b.index if abs((pd.Timestamp(x) - pd.Timestamp(d)).days) <= 10]
        if near and b[near[0]]:
            if abs(v / b[near[0]] - 1) > 0.05:
                return False
            hits += 1
    return hits >= 2


def statements_from_companyfacts(facts: dict):
    """Turn SEC company-facts JSON into yfinance-shaped statements so the rest
    of the pipeline doesn't care where the numbers came from.

    US companies tag their 10-K in the US-GAAP taxonomy; foreign companies filing a 20-F under IFRS use the IFRS
    one. Whichever reaches the most recent fiscal year is used, in the company's own reporting currency. The income
    frame's attrs carry the currency, the taxonomy, and other lines of the same filing that can stand for each
    checked item ("alts", for the cross-check with Yahoo)."""
    all_facts = facts.get("facts", {})
    gaap, ifrs = all_facts.get("us-gaap", {}), all_facts.get("ifrs-full", {})
    g_end = _latest_annual(gaap, XBRL_TAGS["net_income"])
    i_end = _latest_annual(ifrs, IFRS_TAGS["net_income"])
    use_ifrs = i_end is not None and (g_end is None or i_end > g_end)
    taxonomy, tax, tags = ("ifrs-full", ifrs, IFRS_TAGS) if use_ifrs else ("us-gaap", gaap, XBRL_TAGS)
    currency = _reporting_currency(tax, tags)

    def annual(tag: str, metric: str) -> pd.Series | None:
        if tag not in tax:
            return None
        return _xbrl_annual(tax[tag], metric in XBRL_DURATION, "shares" if metric == "shares" else currency)

    series: dict[str, pd.Series] = {}
    for metric, mtags in tags.items():
        s = None
        for tag in mtags:
            t = annual(tag, metric)
            if t is not None:
                s = t if s is None else s.combine_first(t)
        if s is not None:
            series[metric] = s.sort_index()
    if "net_income" not in series or "ocf" not in series:
        raise ValueError("SEC filings don't tag annual net income and operating cash flow in a standard way")
    # A share count tagged in millions (McDonald's files 741 for 741 million shares): no listed company with real
    # revenue has under 100,000 shares (Seaboard, among the fewest, has about a million), so scale those up
    # Some filings tag the share count in thousands (Vale) or millions (McDonald's: 741 for 741 million). Reported
    # earnings per share tell which: profit divided by the count should give the EPS the filing states.
    sh, rv = series.get("shares"), series.get("revenue")
    if sh is not None and len(sh.dropna()):
        eps_tags = (["EarningsPerShareDiluted", "EarningsPerShareBasic", "EarningsPerShareBasicAndDiluted"]
                    if taxonomy == "us-gaap" else
                    ["DilutedEarningsLossPerShare", "BasicEarningsLossPerShare", "BasicAndDilutedEarningsLossPerShare"])
        eps = next((e for t in eps_tags if t in tax and (e := _eps_annual(tax[t], currency)) is not None), None)
        # Year by year: McDonald's tagged real counts up to 2020 and millions from 2021 (751.8 for 751.8 million)
        ni, facs = series["net_income"], {}
        if eps is not None:
            for d in sh.dropna().index:
                if d in ni.index and d in eps.index and pd.notna(ni[d]) and pd.notna(eps[d]) \
                        and abs(eps[d]) > 0.05 and abs(ni[d]) > 0 and sh[d] > 0:
                    r = (ni[d] / sh[d]) / eps[d]
                    facs.update({d: f for f in (1.0, 1e3, 1e6) if abs(r / f - 1) <= 0.15})
        # No usable EPS for a year (Vale's carries no annual-report values): the shares outstanding at year-end
        out_tag = "NumberOfSharesOutstanding" if taxonomy != "us-gaap" else "CommonStockSharesOutstanding"
        pts = {pd.Timestamp(x["end"]): float(x["val"])
               for x in ((tax.get(out_tag) or {}).get("units") or {}).get("shares", []) if x.get("end") and x.get("val")}
        for d in sh.dropna().index:
            if d not in facs and d in pts and sh[d] > 0:
                r = pts[d] / sh[d]
                facs.update({d: f for f in (1.0, 1e3, 1e6) if abs(r / f - 1) <= 0.15})
        known = sorted(facs)
        scaled = sh.copy()
        for d in sh.dropna().index:
            if d in facs:
                f = facs[d]
            elif known:  # the nearest checked year's factor, if this year's raw count is on the same scale
                k = min(known, key=lambda x: abs((x - d).days))
                f = facs[k] if 1 / 3 <= sh[d] / sh[k] <= 3 else 1.0
            elif rv is not None and len(rv.dropna()) and sh[d] < 1e5 and rv.dropna().median() > 1e8:
                f = 1e6  # nothing to check against: no real company has under 100,000 shares
            else:
                f = 1.0
            if f != 1.0 and 1e6 <= sh[d] * f <= 5e10:
                scaled[d] = sh[d] * f
        series["shares"] = scaled

    def years_sum(parts: list[tuple[pd.Series, float]]) -> pd.Series | None:
        parts = [(p, sign) for p, sign in parts if p is not None]
        if not parts:
            return None
        idx = sorted(set().union(*[set(p.index) for p, _ in parts]))
        return sum(p.reindex(idx).fillna(0) * sign for p, sign in parts)

    # D&A: the fullest total the filing gives for each year. Companies tag a narrow piece under a broad-sounding
    # name (Valero's "DepreciationAndAmortization" is $45M of corporate D&A; its cash-flow add-back, $2.5B, sits
    # under DepreciationAmortizationAndAccretionNet), so taking the first tag found picked the piece. A component
    # is never larger than the total, so the largest candidate per year is the total. Else depreciation plus
    # intangible amortisation (Broadcom), else depreciation alone.
    if taxonomy == "us-gaap":
        dep = annual("Depreciation", "da")
        amort = annual("AmortizationOfIntangibleAssets", "da")
        comp = dep + amort.reindex(dep.index) if dep is not None and amort is not None else None
        cands = [c for c in [annual(t, "da") for t in tags["da"]] + [comp, dep] if c is not None]
        if cands:
            frame = pd.concat([c.abs() for c in cands], axis=1)
            series["da"] = frame.max(axis=1, skipna=True).dropna().sort_index()

    # EBIT for companies whose income statement has no operating-income line (Nike): pre-tax profit plus
    # interest expense
    pretax_tags = {"us-gaap": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic"],
                   "ifrs-full": ["ProfitLossBeforeTax"]}[taxonomy]
    interest_tags = {"us-gaap": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
                     "ifrs-full": ["FinanceCosts", "InterestExpense"]}[taxonomy]
    pretax = next((x for t in pretax_tags[:2] if (x := annual(t, "ebit")) is not None), None)
    if pretax is not None:
        interest = next((x for t in interest_tags if (x := annual(t, "ebit")) is not None), None)
        est = pretax + interest.abs().reindex(pretax.index).fillna(0) if interest is not None else pretax
        series["ebit"] = series["ebit"].combine_first(est) if "ebit" in series else est

    # Working capital from the itemised cash-flow lines, in cash terms (a build is negative)
    if taxonomy == "us-gaap":
        agg = annual("IncreaseDecreaseInOperatingCapital", "change_wc")
        parts = [(annual(t, "change_wc"), 1.0 if WC_LIAB.search(t[18:]) and "AssetsAndLiabilities" not in t else -1.0)
                 for t in tax if t.startswith("IncreaseDecreaseIn") and not WC_SKIP.search(t[18:])]
        wc = -agg if agg is not None else years_sum(parts)
    else:
        wc = years_sum([(annual(t, "change_wc"), 1.0) for t in tax
                        if re.match(r"AdjustmentsFor(DecreaseIncrease|IncreaseDecrease)In", t)
                        and not WC_SKIP.search(t)])
    if wc is not None and len(wc):
        # Years an older filing didn't itemise: the balance-sheet estimate the app used before, so the 10-year
        # view keeps a figure for every year
        if "current_assets" in series and "current_liabilities" in series:
            z = lambda k: series[k] if k in series else 0.0  # noqa: E731
            op = ((series["current_assets"] - z("cash")) - (series["current_liabilities"] - z("current_debt")))
            op = op.dropna().sort_index()
            wc = wc.combine_first(-op.diff().dropna())
        series["change_wc"] = wc.sort_index()

    alts: dict[str, list] = {}
    for metric, mtags in CHECK_ALTS[taxonomy].items():
        found = [(_pretty_tag(t), s) for t in mtags if (s := annual(t, metric)) is not None]
        if metric == "capex" and "capex" in series:
            extra = [(t, s.abs()) for t in CAPEX_ADDONS[taxonomy] if (s := annual(t, "capex")) is not None]
            base = series["capex"].abs()
            for t, s in extra:  # some filers fold everything into one "intangibles" line (AppLovin)
                found.append((_pretty_tag(t), s))
            for k in range(1, min(3, len(extra)) + 1):
                for combo in itertools.combinations(extra, k):
                    tot = base.copy()
                    for _, s in combo:
                        tot = tot.add(s, fill_value=0).reindex(base.index)
                    found.append(("CapEx + " + " + ".join(_pretty_tag(t) for t, _ in combo), tot))
        if found:  # plain dicts, not Series: pandas compares attrs when frames are combined
            alts[metric] = [(lab, {k: float(v) for k, v in ser.dropna().items()}) for lab, ser in found]

    ends = series["net_income"].index
    frames: dict[str, dict] = {"income": {}, "balance": {}, "cashflow": {}}
    for metric, s in series.items():
        aligned = s.reindex(ends, method="nearest", tolerance=pd.Timedelta("10D"))
        frames[XBRL_STATEMENT.get(metric, "balance")][LABELS[metric][0]] = aligned.values
    out = []
    for key in ("income", "balance", "cashflow"):
        df = pd.DataFrame(frames[key], index=ends).T
        out.append(df[df.columns[::-1]] if not df.empty else df)
    try:
        ttm = sec_ttm(tax, currency) if taxonomy == "us-gaap" else None
    except Exception:
        ttm = None
    out[0].attrs.update(currency=currency, taxonomy=taxonomy, alts=_shared(alts), ttm=_shared(ttm))
    return tuple(out)


SEC_TIMING: dict[str, dict] = {}  # ticker -> where its last SEC load spent its time (shown at ?timing=1)


def sec_statements(ticker: str, user_agent: str | None = None):
    t0 = time.perf_counter()
    cik = sec_cik(ticker, user_agent)
    t1 = time.perf_counter()
    raw, facts, inc = b"", {}, None
    for c in [cik] + ([PREDECESSOR_CIK[cik]] if cik in PREDECESSOR_CIK else []):
        try:
            r = _sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json", user_agent, timeout=60)
            raw, facts = r.content, r.json()
            inc, bal, cf = statements_from_companyfacts(facts)
        except Exception:
            if c == cik and cik in PREDECESSOR_CIK:
                continue  # a new holding company with no XBRL yet: its predecessor's filings
            raise
        if inc is not None and len(inc.columns) >= 2:
            break
    t2 = t3 = time.perf_counter()
    try:
        inc.attrs["fin"] = _shared(fin_extras(facts, inc.attrs.get("currency")))
    except Exception:
        inc.attrs["fin"] = {}
    if len(SEC_TIMING) > 200:
        SEC_TIMING.clear()
    SEC_TIMING[ticker.upper()] = {"lookup": t1 - t0, "download": t2 - t1, "mb": len(raw) / 1e6, "json": t3 - t2,
                                  "build": time.perf_counter() - t3}
    return inc, bal, cf, facts.get("entityName", ticker)


# --- Peers by SEC industry code -------------------------------------------------

_REV_FRAME_CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")


def sec_revenue_frame(year: int, user_agent: str | None = None) -> dict[int, float]:
    """Calendar-year revenue for every US filer that tagged it, from the SEC's XBRL frames (about 0.4 MB each)."""
    def fetch():
        out: dict[int, float] = {}
        for concept in _REV_FRAME_CONCEPTS:
            try:
                j = _sec_get(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{concept}/USD/CY{year}.json",
                             user_agent, timeout=30).json()
            except Exception:
                continue
            for row in j.get("data", []):
                c, v = int(row.get("cik", 0)), row.get("val")
                if c and isinstance(v, (int, float)) and v > 0:
                    out[c] = max(out.get(c, 0.0), float(v))
        return out
    return _ttl_cached(("frame", year), 86400, fetch)


def sec_sic_ciks(sic: int, user_agent: str | None = None, max_pages: int = 10) -> list[int]:
    """Every company EDGAR files under one SIC industry code (100 per page, fetched a few at a time)."""
    def page(start: int) -> list[int]:
        url = (f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&SIC={int(sic):04d}&type=10-K"
               f"&dateb=&owner=include&start={start}&count=100")
        return [int(c) for c in re.findall(r"CIK=(\d{10})", _sec_get(url, user_agent, timeout=20).text)]

    def fetch():
        found: list[int] = list(page(0))
        start, more = 100, len(set(found)) >= 100
        with ThreadPoolExecutor(3) as ex:
            while more and start < 100 * max_pages:  # three pages at a time, stopping at the first short one
                chunks = list(ex.map(page, range(start, min(start + 300, 100 * max_pages), 100)))
                for chunk in chunks:
                    found += chunk
                more = all(len(set(c)) >= 100 for c in chunks)
                start += 300
        return list(dict.fromkeys(found))
    return _ttl_cached(("sic", int(sic)), 86400, fetch)


def sec_sic_peers(ticker: str, user_agent: str | None = None, n: int = 8,
                  subject_revenue: float | None = None) -> list[tuple[str, str]]:
    """Listed companies with the same SEC industry code, closest in revenue first. Used for the Compare tab's
    suggestions when Yahoo's industry lookup is unavailable (it is often blocked on shared cloud servers)."""
    cik = sec_cik(ticker, user_agent)
    sic = str(sec_submissions(cik, user_agent).get("sic") or "")
    if not sic.isdigit():
        return []
    listed = sec_cik_tickers(user_agent)
    cands = [c for c in sec_sic_ciks(int(sic), user_agent) if c in listed and c != cik]
    if not cands:
        return []
    year = dt.date.today().year - 1
    rev = sec_revenue_frame(year, user_agent)
    if sum(c in rev for c in cands) < 3:
        rev = {**sec_revenue_frame(year - 1, user_agent), **rev}
    base = rev.get(cik) or subject_revenue
    sized = [(c, rev[c]) for c in cands if c in rev]
    if base and base > 0:
        sized.sort(key=lambda cv: abs(np.log(cv[1] / base)))
    else:
        sized.sort(key=lambda cv: -cv[1])
    out = []
    for c, _ in sized:
        t, name = listed[c]
        if re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", t):
            out.append((t, name.title() if name.isupper() else name))
        if len(out) >= n:
            break
    return out


# --- Cross-checking Yahoo's numbers against the SEC filings ---------------------

ITEM_NAMES = {"revenue": "revenue", "gross_profit": "gross profit", "net_income": "net income",
              "net_income_cont": "profit from continuing operations",
              "net_income_disc": "profit from discontinued operations", "da": "D&A",
              "capex": "CapEx", "change_wc": "working-capital change", "impairment": "write-downs",
              "dividends": "dividends", "buybacks": "buybacks", "issuance": "shares issued",
              "acquisitions": "acquisitions", "debt_net": "net borrowing",
              "ocf": "operating cash flow",
              "total_assets": "total assets", "receivables": "receivables", "inventory": "inventory",
              "sbc": "stock comp", "ppe": "net PP&E", "current_assets": "current assets", "cash": "cash",
              "current_liabilities": "current liabilities", "current_debt": "short-term debt", "sga": "SG&A",
              "ebit": "EBIT", "operating_income": "operating income", "retained_earnings": "retained earnings",
              "total_liabilities": "total liabilities", "equity": "equity", "long_term_debt": "long-term debt",
              "lt_investments": "long-term investments", "shares": "share count"}
CHECK_ITEMS = [("revenue", "Revenue"), ("net_income", "Net income"), ("ocf", "Operating cash flow"),
               ("capex", "CapEx"), ("total_assets", "Total assets")]
_ABS_METRICS = {"capex", "da", "sbc", "dividends", "buybacks", "issuance", "acquisitions"}           # sign conventions differ between sources; compare sizes
_NO_FILL = {"change_wc"}                       # Yahoo's line and the SEC's balance-sheet version aren't the same thing
_SUM_ITEMS = {"change_wc", "impairment", "da"}
SAME_TOL = 0.02
# Yahoo's figure is replaced by the filing's when they differ. Not revenue: there a gap is usually a definition (Diageo's
# filing counts excise duties, $28B against $20B of net sales; oil majors add other income), not an error.
CORRECT_ITEMS = {"ocf", "capex", "total_assets"}


def _align_years(primary: pd.DatetimeIndex, other: pd.DatetimeIndex) -> dict:
    """Map each primary fiscal year-end to the other source's year-end within 10 days."""
    out = {}
    for d in primary:
        near = [o for o in other if abs((o - d).days) <= 10]
        if near:
            out[d] = min(near, key=lambda o: abs((o - d).days))
    return out


def _alt_match(alts: dict | None, item: str, s: pd.Timestamp, a: float, tol: float) -> str | None:
    """Label of another line in the same filing that matches Yahoo's figure for that year, if any."""
    for lab, vals in (alts or {}).get(item, []):
        near = [k for k in vals if abs((pd.Timestamp(k) - s).days) <= 10]
        if near:
            b = vals[near[0]]
            b = abs(b) if item in _ABS_METRICS else b
            if b and abs(a - b) / max(abs(b), 1.0) <= tol:
                return lab
    return None


def reconcile(fin: pd.DataFrame, sec: pd.DataFrame | None, tol: float = SAME_TOL,
              alts: dict | None = None, foreign: bool = False) -> tuple[pd.DataFrame, dict]:
    """Check the main data against the SEC's XBRL filings, and fill gaps from them.

    - For the headline items, each year is marked as matching (within 2%), differing, or filled.
    - Any line item missing from the main data is taken from the SEC filing for that year, but only if the two
      sources agree (within 2%) in the years where both have it, so a differently defined line never sneaks in.
    - alts: other lines of the same filing for each checked item (from statements_from_companyfacts). A figure
      that matches one of them is marked "alt": the same number under a different heading.
    Returns the filled frame and a report: {"years": {date: {item: status}}, "filled": [...], "diffs": [...],
    "alt": [...], "sec_newer": date or None}."""
    rep = {"years": {}, "filled": [], "diffs": [], "alt": [], "corrected": [], "sec_newer": None, "checked": False}
    if sec is None or sec.empty or fin.empty:
        return fin, rep
    out = fin.copy()
    amap = _align_years(fin.index, sec.index)
    if not amap:
        return fin, rep
    rep["checked"] = True

    def val(frame, d, m):
        v = frame.at[d, m] if m in frame.columns and d in frame.index else np.nan
        if pd.notna(v) and m in _ABS_METRICS:
            v = abs(v)
        return v

    no_fill = set(_NO_FILL) if "balance sheet" in str(sec.attrs.get("wc_source", "")) else set()  # never that one
    for m in [c for c in fin.columns if c in sec.columns and c not in no_fill]:
        pairs = [(val(fin, d, m), val(sec, s, m)) for d, s in amap.items()]
        both = [(a, b) for a, b in pairs if pd.notna(a) and pd.notna(b)]
        rel = [abs(a - b) / max(abs(b), 1.0) for a, b in both]
        # Sums of several lines (working capital, write-downs) must agree in two years or more, not by luck in one
        agrees = bool(rel) and float(np.median(rel)) <= tol and (len(rel) >= 2 or m not in _SUM_ITEMS)
        for d, s in amap.items():
            a, b = val(fin, d, m), val(sec, s, m)
            if pd.isna(a) and pd.notna(b) and agrees:
                out.at[d, m] = -b if m == "capex" else b  # keep the main source's sign convention
                rep["filled"].append({"date": d, "item": m, "value": b})
    for m, _label in CHECK_ITEMS:
        for d, s in amap.items():
            a, b = val(fin, d, m), val(sec, s, m)
            filled = any(f["date"] == d and f["item"] == m for f in rep["filled"])
            if filled:
                st = "filled"
            elif pd.isna(b):
                st = "no_sec"
            elif pd.isna(a):
                st = "missing"
            elif abs(a - b) / max(abs(b), 1.0) <= tol:
                st = "match"
            elif (lab := _alt_match(alts, m, s, a, tol)) is not None:
                st = "alt"
                rep["alt"].append({"date": d, "item": m, "line": lab})
            else:
                st = "differs"
                rep["diffs"].append({"date": d, "item": m, "main": a, "sec": b, "gap": a / b - 1 if b else np.nan})
            rep["years"].setdefault(d, {})[m] = st
    # Where Yahoo's figure differs from the filing's and no other line of the filing explains it, the report uses
    # the filing's: the 10-K is the audited source and what a reader checks against. Found in January 2027: Yahoo's
    # "capital expenditure" folds in acquisitions (Devon 2024: $7.5B against $3.6B of property spending, the rest
    # the Grayson Mill deal), drug licences and investments (Regeneron, J&J, Boston Scientific), and leaves out
    # refinery turnarounds (Valero). Net income is left alone: the report deliberately uses profit from continuing
    # operations in a year with a divestiture, and minority interests are handled separately.
    rep["corrected"] = []
    # Only when the two sources plainly describe the same company on the same basis: most figures match and net
    # income agrees in most years. When most items disagree (a foreign filer's home-country accounts against its
    # US GAAP 20-F, or a ticker matched to another registrant) nothing is swapped: the mix would be worse than either.
    _cells = [st for d in amap for st in (rep["years"].get(d) or {}).values()]
    _cmp = [st for st in _cells if st in ("match", "alt", "differs")]
    _ni = [rep["years"][d].get("net_income") for d in amap]
    _ni_ok = sum(1 for st in _ni if st in ("match", "alt")) / max(1, sum(1 for st in _ni if st in ("match", "alt", "differs")))
    same_company = bool(_cmp) and sum(1 for st in _cmp if st == "differs") / len(_cmp) <= 0.35 and _ni_ok >= 0.5
    disc_years = set()
    if "net_income_disc" in sec.columns:
        disc_years = {s for s in sec.index if pd.notna(sec.at[s, "net_income_disc"]) and sec.at[s, "net_income_disc"] != 0}
    # All years or none: if the filing lacks an item for a year Yahoo has (Valero stopped using its CapEx tag in its
    # 2025 10-K), correcting the other years would mix two definitions in one trend and fake a jump
    partial = {m for m in CORRECT_ITEMS
               if any(pd.notna(val(fin, d, m)) and (d not in amap or pd.isna(val(sec, amap[d], m))) for d in fin.index)}
    for x in list(rep["diffs"]) if same_company else []:
        m, d = x["item"], x["date"]
        if m not in CORRECT_ITEMS or m in partial:
            continue
        s = amap[d]
        if m == "ocf" and s in disc_years:
            continue  # a divestiture year: the filing's restated figure and Yahoo's may cover different businesses
        b = val(sec, s, m)
        out.at[d, m] = -b if m == "capex" else b
        rep["years"][d][m] = "corrected"
        rep["corrected"].append({**x})
        rep["diffs"].remove(x)
    # A share count off by a whole split factor (Monster's 2023 two-for-one applied twice by Yahoo: 2.1 billion
    # against the filing's 1.1 billion) skews every per-share figure and the market cap estimated from it. Both
    # sources give the diluted weighted average, so the filing's row replaces Yahoo's whole row.
    # Not for foreign filers: there a whole-number gap is the depositary-receipt ratio (TSMC: one ADR is five shares),
    # and Yahoo's count in ADRs is the one that goes with the ADR's price.
    if same_company and not foreign and "shares" in fin.columns and "shares" in sec.columns:
        pairs = [(fin.at[d, "shares"], sec.at[s, "shares"]) for d, s in amap.items()]
        pairs = [(a, b) for a, b in pairs if pd.notna(a) and pd.notna(b) and b > 0]
        ratios = [a / b for a, b in pairs]

        def split_factor(r: float) -> bool:  # 2-for-1, 3-for-1 ... 10-for-1, or the reverse
            return any(abs(r / f - 1) <= 0.06 for f in (2, 3, 4, 5, 10, 1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10))
        # Only a whole split factor, the same in every year: a filing that tags its share count in millions
        # (McDonald's: 741 rather than 741 million) must never replace a correct count.
        if len(ratios) >= 2 and all(split_factor(r) for r in ratios) and max(ratios) / min(ratios) <= 1.08 and \
                all(pd.notna(sec.at[s, "shares"]) for s in amap.values()):
            for d, s in amap.items():
                out.at[d, "shares"] = sec.at[s, "shares"]
            # Years the filing doesn't cover get the same factor, so the row stays on one basis (no fake buyback)
            f = float(np.median(ratios))
            for d in fin.index:
                if d not in amap and pd.notna(fin.at[d, "shares"]):
                    out.at[d, "shares"] = fin.at[d, "shares"] / f
            rep["corrected"].append({"date": max(amap), "item": "shares", "main": pairs[-1][0], "sec": pairs[-1][1],
                                     "gap": pairs[-1][0] / pairs[-1][1] - 1})
    # Receivables far from the filing's accounts receivable, on the same side in every year: Yahoo counts customer
    # funds and loans (PayPal: $39B against $1B owed by customers for sales) or a captive finance arm's loans (Ford,
    # GM, Caterpillar: two to four times trade receivables), or splits the line (CVS: $15B against $36B). That makes
    # days-sales-outstanding meaningless and lets loan growth pass for receivables piling up, so the filing's row
    # replaces it. A gap that swings from year to year is a tag change in the filing (Duke), and is left alone.
    if same_company and "receivables" in fin.columns and "receivables" in sec.columns:
        rp = [(fin.at[d, "receivables"], sec.at[s, "receivables"]) for d, s in amap.items()]
        rp = [(a, b) for a, b in rp if pd.notna(a) and pd.notna(b) and b > 0 and a > 0]
        rr = [a / b for a, b in rp]
        if len(rp) >= 2 and (all(r >= 1.8 for r in rr) or all(r <= 1 / 1.8 for r in rr)) and \
                max(rr) / min(rr) <= 1.6 and \
                all(pd.notna(sec.at[s, "receivables"]) for d, s in amap.items() if pd.notna(fin.at[d, "receivables"])):
            for d, s in amap.items():
                out.at[d, "receivables"] = sec.at[s, "receivables"]
            rep["corrected"].append({"date": max(amap), "item": "receivables", "main": rp[-1][0], "sec": rp[-1][1],
                                     "gap": rp[-1][0] / rp[-1][1] - 1})
    newer = [s for s in sec.index if s > fin.index.max() + pd.Timedelta(days=10)
             and pd.notna(sec.at[s, "net_income"]) and pd.notna(sec.at[s, "ocf"])]
    rep["sec_newer"] = max(newer) if newer else None
    return out, rep


def data_check_summary(rep: dict, years: list[pd.Timestamp] | None = None) -> tuple[str, str]:
    """('green'|'amber'|'gray', one plain-English line) for the report header."""
    if not rep or not rep.get("checked"):
        return "gray", "Not checked against SEC filings (this company's filings use a different format)."
    ys = [d for d in rep["years"] if years is None or d in years]
    cells = [(d, m, rep["years"][d].get(m)) for d in ys for m, _ in CHECK_ITEMS]
    compared = [c for c in cells if c[2] in ("match", "alt", "differs", "corrected")]
    n_alt = sum(1 for c in compared if c[2] == "alt")
    if not compared:
        return "gray", "Couldn't compare with the SEC filings for these years."
    diffs = [c for c in cells if c[2] == "differs"]
    fixed = [c for c in cells if c[2] == "corrected"]
    sh_fixed = any(x.get("item") == "shares" for x in rep.get("corrected") or [])
    filled = [f for f in rep["filled"] if years is None or f["date"] in years]
    label = dict(CHECK_ITEMS)
    parts = []
    if fixed or sh_fixed or any(x.get("item") == "receivables" for x in rep.get("corrected") or []):
        rc_fixed = any(x.get("item") == "receivables" for x in rep.get("corrected") or [])
        what = sorted({label[m].lower() for _, m, _ in fixed} | ({"share count"} if sh_fixed else set())
                      | ({"receivables"} if rc_fixed else set()))
        n = len(fixed) + (1 if sh_fixed else 0) + (1 if rc_fixed else 0)
        parts.append(f"{n} figure{'s' if n != 1 else ''} where Yahoo's number differed from the SEC filing by more "
                     f"than 2% ({_join(what)}) now use{'s' if n == 1 else ''} the filing's, so the scores rest on the "
                     "audited numbers.")
    if diffs:
        what = sorted({label[m] for _, m, _ in diffs})
        line = (f"{len(diffs)} of {len(compared)} key figures differ from the SEC filings by more than 2% "
                f"({_join([w.lower() for w in what])}). ")
        if len(diffs) >= 0.6 * len(compared) and len(what) >= 3:
            line += ("When most items disagree, Yahoo is usually following a different accounting standard from "
                     "the SEC filing (MUFG: Japanese rules against its 20-F's US GAAP), so read the scores with "
                     "care; the year-by-year table is under Scores & filings.")
        else:
            line += ("Usually a divestiture year or a different line definition; the year-by-year table is under "
                     "Scores & filings.")
        parts.insert(0, line)
        lvl = "amber"
    else:
        n_ok = len(compared) - len(fixed)
        parts.insert(0, f"{n_ok} of {len(compared)} key figures (revenue, net income, operating cash flow, CapEx, total "
                        f"assets) match the SEC filings within 2%"
                        + (f", {n_alt} of them under a differently named line of the filing." if n_alt else ".")
                        if fixed else
                        f"All {len(compared)} key figures (revenue, net income, operating cash flow, CapEx, total "
                        f"assets) match the SEC filings within 2%"
                        + (f", {n_alt} of them under a differently named line of the filing." if n_alt else "."))
        lvl = "green"
    line = " ".join(parts)
    if filled:
        line += f" {len(filled)} gap{'s' if len(filled) != 1 else ''} in Yahoo's data filled from the filings."
    return lvl, line


# --- Valuation + overall verdict ---------------------------------------------

def valuation(m: pd.DataFrame, market_cap: float | None, treasury_10y: float | None = None) -> dict:
    if not market_cap or pd.isna(market_cap) or market_cap <= 0:
        return {}
    oe = m["owner_earnings"].dropna()
    if oe.empty:
        return {}
    last, avg = oe.iloc[-1], oe.mean()
    return {
        "market_cap": market_cap,
        "oe_yield": last / market_cap,
        "oe_yield_avg": avg / market_cap,
        "p_oe": market_cap / last if last > 0 else np.nan,
        "fcf_yield": m["fcf"].iloc[-1] / market_cap,
        "treasury_10y": treasury_10y,
        "spread": (last / market_cap - treasury_10y) if treasury_10y else np.nan,
    }


# --- Classic scores: Beneish M, Altman Z, Piotroski F ------------------------
# The three models GuruFocus, Stockopedia and Stock Rover show next to each other. They don't change the verdict
# above; they're a second opinion from published research.

def _r(a, b):
    return a / b if a is not None and b is not None and pd.notna(a) and pd.notna(b) and b != 0 else np.nan


def _nz(v):
    return 0.0 if v is None or pd.isna(v) else v


BENEISH_W = {"DSRI": 0.920, "GMI": 0.528, "AQI": 0.404, "SGI": 0.892, "DEPI": 0.115, "SGAI": -0.172, "TATA": 4.679,
             "LVGI": -0.327}
BENEISH_LABEL = {
    "DSRI": ("Days sales in receivables", "Receivables growing faster than sales can mean revenue booked early"),
    "GMI": ("Gross margin index", "Above 1 means margins got worse, which adds pressure to flatter results"),
    "AQI": ("Asset quality index", "More assets that aren't cash, receivables or PP&E (costs being capitalised)"),
    "SGI": ("Sales growth index", "Fast growth itself raises the pressure and the chance to manipulate"),
    "DEPI": ("Depreciation index", "Above 1 means depreciation slowed, which flatters profit"),
    "SGAI": ("SG&A index", "Overheads growing faster than sales"),
    "TATA": ("Total accruals to assets", "Profit not backed by operating cash flow (the strongest input)"),
    "LVGI": ("Leverage index", "More debt relative to assets"),
}


BENEISH_CAP = 3.0  # the most any one index counts for (see beneish_m)


def beneish_m(m: pd.DataFrame, i: int = -1) -> dict | None:
    """Beneish (1999) eight-variable M-Score for year i against the year before. Above -1.78 = likely
    manipulator in Beneish's sample. Indices that can't be computed (no inventory-style margins, no SG&A line)
    are set to 1, the neutral value, and listed so the reader knows."""
    if len(m) < 2:
        return None
    t, p = m.iloc[i], m.iloc[i - 1]
    g = lambda row, k: row[k] if k in row.index else np.nan  # noqa: E731
    v = {
        "DSRI": _r(_r(g(t, "receivables"), g(t, "revenue")), _r(g(p, "receivables"), g(p, "revenue"))),
        "GMI": _r(_r(g(p, "gross_profit"), g(p, "revenue")), _r(g(t, "gross_profit"), g(t, "revenue"))),
        "AQI": _r(1 - _r(_nz(g(t, "current_assets")) + _nz(g(t, "ppe")) + _nz(g(t, "lt_investments")), g(t, "total_assets")),
                  1 - _r(_nz(g(p, "current_assets")) + _nz(g(p, "ppe")) + _nz(g(p, "lt_investments")), g(p, "total_assets")))
        if pd.notna(g(t, "current_assets")) and pd.notna(g(p, "current_assets")) else np.nan,
        "SGI": _r(g(t, "revenue"), g(p, "revenue")),
        "DEPI": _r(_r(g(p, "da"), _nz(g(p, "da")) + _nz(g(p, "ppe"))), _r(g(t, "da"), _nz(g(t, "da")) + _nz(g(t, "ppe"))))
        if pd.notna(g(t, "ppe")) and pd.notna(g(p, "ppe")) else np.nan,
        "SGAI": _r(_r(g(t, "sga"), g(t, "revenue")), _r(g(p, "sga"), g(p, "revenue"))),
        "TATA": _r(g(t, "net_income") - g(t, "ocf"), g(t, "total_assets")),
        "LVGI": _r(_r(_nz(g(t, "current_liabilities")) + _nz(g(t, "long_term_debt")), g(t, "total_assets")),
                   _r(_nz(g(p, "current_liabilities")) + _nz(g(p, "long_term_debt")), g(p, "total_assets")))
        if pd.notna(g(t, "current_liabilities")) and pd.notna(g(p, "current_liabilities")) else np.nan,
    }
    if any(pd.isna(v[k]) for k in ("DSRI", "SGI", "TATA")):
        return None  # the core inputs are missing: no honest score
    imputed = [k for k, x in v.items() if pd.isna(x) or not np.isfinite(x)]
    for k in imputed:
        v[k] = 1.0
    # Gross margin turning negative gives a negative index, which would read as margins improving: it's the worst case
    gm_t, gm_p = _r(g(t, "gross_profit"), g(t, "revenue")), _r(g(p, "gross_profit"), g(p, "revenue"))
    if "GMI" not in imputed and pd.notna(gm_t) and pd.notna(gm_p) and gm_t <= 0 < gm_p:
        v["GMI"] = BENEISH_CAP
    # The weights were fitted on trimmed data, so an index far outside that range (Ford's gross margin index of 9.3
    # after a one-off $19B charge in cost of sales) says more about one bad year than about manipulation. Indices
    # are held between 0 and 3 so no single one can decide the score; the raw value is kept for display.
    capped = {k: x for k, x in v.items() if k != "TATA" and k not in imputed and not 0 <= x <= BENEISH_CAP}
    for k, x in capped.items():
        v[k] = min(max(x, 0.0), BENEISH_CAP)
    score = -4.84 + sum(BENEISH_W[k] * v[k] for k in BENEISH_W)
    zone = "red" if score > -1.78 else "amber" if score > -2.22 else "green"
    return {"score": score, "zone": zone, "parts": v, "imputed": imputed, "capped": capped, "year": m.index[i],
            "label": {"red": "Likely manipulator zone", "amber": "Grey zone", "green": "Unlikely manipulator"}[zone]}


def altman_z(m: pd.DataFrame, market_cap: float | None) -> dict | None:
    """Altman (1968) Z-Score for the latest year: 1.2 WC/TA + 1.4 RE/TA + 3.3 EBIT/TA + 0.6 MVE/TL + 1.0 S/TA.
    Below 1.81 = distress zone, above 2.99 = safe. Built on manufacturers; needs the market cap."""
    if not market_cap or pd.isna(market_cap) or market_cap <= 0 or m.empty:
        return None
    t = m.iloc[-1]
    ta = t.get("total_assets")
    tl = t.get("total_liabilities")
    if pd.isna(ta) or not ta or pd.isna(tl) or tl <= 0:
        return None
    x = {
        "X1": _r(_nz(t.get("current_assets")) - _nz(t.get("current_liabilities")), ta)
        if pd.notna(t.get("current_assets")) and pd.notna(t.get("current_liabilities")) else np.nan,
        "X2": _r(t.get("retained_earnings"), ta),
        "X3": _r(t.get("ebit"), ta),
        "X4": _r(market_cap, tl),
        "X5": _r(t.get("revenue"), ta),
    }
    missing = [k for k, val in x.items() if pd.isna(val)]
    if len(missing) > 1 or "X3" in missing:
        return None
    for k in missing:
        x[k] = 0.0
    score = 1.2 * x["X1"] + 1.4 * x["X2"] + 3.3 * x["X3"] + 0.6 * x["X4"] + 1.0 * x["X5"]
    zone = "green" if score > 2.99 else "amber" if score >= 1.81 else "red"
    return {"score": score, "zone": zone, "parts": x, "missing": missing, "year": m.index[-1],
            "label": {"green": "Safe zone", "amber": "Grey zone", "red": "Distress zone"}[zone]}


def piotroski_f(m: pd.DataFrame) -> dict | None:
    """Piotroski (2000) F-Score: nine pass/fail tests on profitability, funding and efficiency, latest year vs
    the year before. Tests without data are skipped and the score says out of how many."""
    if len(m) < 2:
        return None
    t, p = m.iloc[-1], m.iloc[-2]
    pp = m.iloc[-3] if len(m) >= 3 else None
    g = lambda row, k: row.get(k, np.nan) if row is not None else np.nan  # noqa: E731
    roa_t = _r(g(t, "net_income"), g(p, "total_assets"))
    roa_p = _r(g(p, "net_income"), g(pp, "total_assets") if pp is not None else g(p, "total_assets"))
    lev = lambda row: _r(_nz(g(row, "long_term_debt")), g(row, "total_assets"))  # noqa: E731
    cr = lambda row: _r(g(row, "current_assets"), g(row, "current_liabilities"))  # noqa: E731
    gm = lambda row: _r(g(row, "gross_profit"), g(row, "revenue"))  # noqa: E731
    at = lambda row: _r(g(row, "revenue"), g(row, "total_assets"))  # noqa: E731

    def test(a, b, op):
        return None if pd.isna(a) or pd.isna(b) else bool(op(a, b))
    tests = [
        ("Profitable (return on assets above 0)", test(roa_t, 0, lambda a, b: a > b)),
        ("Operating cash flow above 0", test(g(t, "ocf"), 0, lambda a, b: a > b)),
        ("Return on assets improved", test(roa_t, roa_p, lambda a, b: a > b)),
        ("Cash flow beat net income (low accruals)", test(g(t, "ocf"), g(t, "net_income"), lambda a, b: a > b)),
        ("Long-term debt fell relative to assets", test(lev(t), lev(p), lambda a, b: a <= b)),
        ("Current ratio improved", test(cr(t), cr(p), lambda a, b: a > b)),
        ("No new shares issued", test(g(t, "shares"), g(p, "shares"), lambda a, b: a <= b * 1.001)),
        ("Gross margin improved", test(gm(t), gm(p), lambda a, b: a > b)),
        ("Asset turnover improved", test(at(t), at(p), lambda a, b: a > b)),
    ]
    done = [x for x in tests if x[1] is not None]
    if len(done) < 6:
        return None
    score = sum(1 for _, ok in done if ok)
    scaled = score * 9 / len(done)
    zone = "green" if scaled >= 7 else "amber" if scaled >= 4 else "red"
    return {"score": score, "out_of": len(done), "zone": zone, "tests": tests, "year": m.index[-1],
            "label": {"green": "Strong", "amber": "Average", "red": "Weak"}[zone]}


# --- Reverse DCF: what growth does today's price assume? ---------------------

def dcf_value(oe: float, growth: float, discount: float, terminal: float = 0.025, years: int = 10) -> float:
    """Present value of owner earnings growing at `growth` for `years`, then `terminal` forever."""
    if discount <= terminal:
        return np.inf
    pv, cash = 0.0, oe
    for y in range(1, years + 1):
        cash *= 1 + growth
        pv += cash / (1 + discount) ** y
    tv = cash * (1 + terminal) / (discount - terminal)
    return pv + tv / (1 + discount) ** years


def implied_growth(oe: float, market_cap: float, discount: float, terminal: float = 0.025,
                   years: int = 10) -> float | None:
    """The yearly owner-earnings growth for the next `years` that makes the DCF equal today's market cap.
    Bisection between -50% and +100%; None when owner earnings are negative or the answer is off the scale."""
    if not oe or oe <= 0 or not market_cap or market_cap <= 0 or discount <= terminal:
        return None
    lo, hi = -0.5, 1.0
    if dcf_value(oe, lo, discount, terminal, years) > market_cap or dcf_value(oe, hi, discount, terminal, years) < market_cap:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if dcf_value(oe, mid, discount, terminal, years) < market_cap:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def yoy_changes(m: pd.DataFrame, financial: bool = False) -> dict | None:
    """The latest annual report against the one before, in a few plain lines: what grew, what shrank, and which
    moves are worth a look. Returns {"label": "FY2025 vs FY2024", "items": [(name, text, tone)]} with tone
    good / bad / neutral, or None with fewer than two years. A line is left out when either year is missing."""
    if len(m) < 2:
        return None
    cur, prev = m.iloc[-1], m.iloc[-2]

    def val(col):
        a, b = cur.get(col, np.nan), prev.get(col, np.nan)
        return (float(a), float(b)) if pd.notna(a) and pd.notna(b) else (None, None)

    def pct(a, b):
        return (a - b) / abs(b) if b else None

    items: list[tuple[str, str, str]] = []
    rg = None
    a, b = val("revenue")
    if a is not None and b and b > 0:
        rg = pct(a, b)
        items.append(("Revenue", f"{rg:+.1%}", "good" if rg > 0.005 else "bad" if rg < -0.005 else "neutral"))
    for col, name in (("net_income", "Net income"), ("owner_earnings", "Owner earnings")):
        if financial and col == "owner_earnings":
            continue
        a, b = val(col)
        if a is None:
            continue
        if b > 0 and a > 0:
            g = pct(a, b)
            items.append((name, f"{g:+.1%}", "good" if g > 0.005 else "bad" if g < -0.005 else "neutral"))
        elif b <= 0 < a:
            items.append((name, "turned positive", "good"))
        elif a <= 0 < b:
            items.append((name, "turned negative", "bad"))
        elif a < 0 and b < 0:
            items.append((name, "loss narrowed" if a > b else "loss widened", "good" if a > b else "bad"))
    if not financial:
        a, b = val("gross_margin")
        if a is not None:
            d = (a - b) * 100
            if abs(d) >= 0.1:
                items.append(("Gross margin", f"{d:+.1f} pts", "good" if d >= 1 else "bad" if d <= -1 else "neutral"))
        for col, name in (("receivables", "Receivables"), ("inventory", "Inventory")):
            a, b = val(col)
            if a is None or b <= 0:
                continue
            g = pct(a, b)
            if abs(g) < 0.005:
                continue
            faster = rg is not None and g > rg + 0.10 and g > 0.05
            items.append((name, f"{g:+.1%}" + (" (faster than sales)" if faster else ""), "bad" if faster else "neutral"))
    a, b = val("shares")
    if a is not None and b > 0:
        g = pct(a, b)
        if abs(g) >= 0.002:
            items.append(("Share count", f"{g:+.1%}", "good" if g <= -0.005 else "bad" if g >= 0.02 else "neutral"))
    if not financial:
        a, b = val("long_term_debt")
        if a is not None and b > 0:
            g = pct(a, b)
            if abs(g) >= 0.01:
                items.append(("Long-term debt", f"{g:+.1%}", "good" if g <= -0.05 else "bad" if g >= 0.25 else "neutral"))
    if not items:
        return None
    return {"label": f"{fy_label(m.index[-1])} vs {fy_label(m.index[-2])}", "items": items}


def cagr(series: pd.Series) -> float | None:
    s = series.dropna()
    s = s[s > 0]
    if len(s) < 2:
        return None
    yrs = max((s.index[-1] - s.index[0]).days / 365.25, 1)
    return (s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1


CORE_CHECKS = ("Owner earnings", "Accruals ratio", "Cash divergence")  # the tests that ask "is profit cash?"


def _area(f: Flag) -> str:
    if f.check == "Working capital bloat":
        return "receivables" if "Receivable" in f.title else "inventory"
    return {"Accruals ratio": "accruals", "Cash divergence": "operating cash flow", "CapEx intensity": "CapEx",
            "Stock-based comp": "stock comp", "Owner earnings": "owner earnings",
            "Share count": "dilution"}.get(f.check, f.check.lower())


def _join(items: list[str]) -> str:
    items = list(dict.fromkeys(items))
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def verdict(flags: list[Flag], m: pd.DataFrame | None = None) -> tuple[str, str, str]:
    """Headline verdict. The cash-conversion tests (owner earnings, accruals, cash divergence) decide whether
    profit is real; the rest (working capital, CapEx, stock comp) are warnings unless several fire at once."""
    if m is not None and m["net_income"].sum() <= 0:
        burning = m["owner_earnings"].sum() < 0
        return ("red" if burning else "amber", "Loss-making business",
                "It lost money over the period, so the question isn't profit quality but how fast it "
                + ("burns cash and how long it can fund itself." if burning else "can turn its cash flow into profit."))
    red = [f for f in flags if f.level == "red"]
    amber = [f for f in flags if f.level == "amber"]
    core = [f for f in red + amber if f.check in CORE_CHECKS]
    core_red = [f for f in red if f.check in CORE_CHECKS]
    if not red and not amber:
        return "green", "Earnings look cash-backed", "Reported profit is turning into owner cash with no accounting warnings."
    if not red and len(amber) == 1 and not core:
        return ("green", "Earnings look cash-backed",
                f"Reported profit is turning into owner cash. One minor warning ({_area(amber[0])}) is worth a look.")
    if core_red and len(red) >= 2:
        others = [_area(f) for f in red if f not in core_red]
        return ("red", "Earnings-quality concerns",
                f"Reported profit is running ahead of real cash ({_join([_area(f) for f in core_red])}), and "
                + (f"{_join(others)} {'points' if len(others) == 1 else 'point'} the same way." if others
                   else "more than one cash test agrees."))
    if len(red) >= 3:
        return ("red", "Earnings-quality concerns",
                f"Profit still converts to cash, but {len(red)} serious warnings fire at once "
                f"({_join([_area(f) for f in red])}). Problems like these often show up before earnings weaken.")
    if core:
        said = _join([f.title[0].lower() + f.title[1:] for f in core])
        return ("amber", "Mixed signals", f"{said[0].upper() + said[1:]}. Read the flags before trusting GAAP earnings.")
    return ("amber", "Cash-backed, with warnings",
            f"Profit is turning into owner cash, but {_join([_area(f) for f in red + amber])} "
            f"{'needs' if len(red + amber) == 1 else 'need'} a closer look.")


# The score out of 10: the same parts, weights and scales for every company, so any two can be ranked.
SCORE_PARTS = [  # key, label, points
    ("cash", "Profit backed by owner cash (owner earnings ÷ net income, all years)", 3.0),
    ("checks", "Red-flag checks (a red counts 0, an amber half)", 2.5),
    ("accruals", "Accruals ratio, latest year (0% or below is best, 10%+ scores nothing)", 1.5),
    ("beneish", "Beneish M-Score: manipulation risk (−2.22 or lower is best, −1.78+ scores nothing)", 1.0),
    ("altman", "Altman Z-Score: distress risk (2.99+ is best, 1.81 or lower scores nothing)", 1.0),
    ("piotroski", "Piotroski F-Score: business getting stronger (points out of 9)", 1.0),
]
# A score never contradicts the verdict: a red verdict keeps it under 4.9 and an amber one under 7.9. Rather than
# a hard cap (which tied 22 of 50 big companies at 7.9), points above 3 (red) or 6 (amber) count for less, so
# companies with the same verdict still rank against each other.
SCORE_CAP = {"red": (3.0, 4.9), "amber": (6.0, 7.9)}
SCORE_VERSION = "2026-12-29a"  # bump when owner earnings or the score change, so cached leaderboards are redone


def _lin(x: float, worst: float, best: float) -> float:
    """0 at `worst`, 1 at `best`, straight line between (works whichever way round they are)."""
    return float(min(1.0, max(0.0, (x - worst) / (best - worst))))


def quality_score(m: pd.DataFrame, flags: list[Flag], beneish: dict | None = None, altman: dict | None = None,
                  piotroski: dict | None = None, level: str | None = None) -> dict | None:
    """Earnings quality out of 10, built the same way for every company. A part that can't be measured for a
    company (no market cap for Altman, say) is left out and the rest are scaled up to keep the total at 10."""
    if m.empty or not flags:
        return None
    got: dict[str, float] = {}
    ni_sum = float(m["net_income"].sum())
    ok = m["owner_earnings"].notna()
    oe_sum = float(m.loc[ok, "owner_earnings"].sum()) if ok.any() else np.nan
    if ni_sum > 0 and pd.notna(oe_sum):
        r = oe_ratio(oe_sum, float(m.loc[ok, "net_income"].sum()))
        got["cash"] = 0.0 if pd.isna(r) else _lin(r, 0.3, 1.0)
    elif pd.notna(oe_sum):  # loss-making: some credit only if it still produces cash
        got["cash"] = 0.5 if oe_sum > 0 else 0.0
    n = len(flags)
    got["checks"] = (sum(f.level == "green" for f in flags) + 0.5 * sum(f.level == "amber" for f in flags)) / n
    acc = m["accruals_ratio"].iloc[-1] if "accruals_ratio" in m.columns else np.nan
    if pd.notna(acc):
        got["accruals"] = _lin(acc, 0.10, 0.0)
    if beneish and pd.notna(beneish.get("score")):
        got["beneish"] = _lin(beneish["score"], -1.78, -2.22)
    if altman and pd.notna(altman.get("score")):
        got["altman"] = _lin(altman["score"], 1.81, 2.99)
    if piotroski and piotroski.get("out_of"):
        got["piotroski"] = piotroski["score"] / piotroski["out_of"]
    weight = sum(w for k, _, w in SCORE_PARTS if k in got)
    scale = 10.0 / weight
    parts = [{"key": k, "label": lab, "max": round(w * scale, 2), "points": round(got[k] * w * scale, 2)}
             for k, lab, w in SCORE_PARTS if k in got]
    raw = sum(p["points"] for p in parts)
    lo, cap = SCORE_CAP.get(level or "", (10.0, 10.0))
    score = raw if raw <= lo else lo + (raw - lo) * (cap - lo) / (10.0 - lo)
    score = round(min(score, cap), 1)
    band = ("Strong" if score >= 8 else "Solid" if score >= 6 else "Mixed" if score >= 4 else "Weak")
    return {"score": score, "raw": round(raw, 1), "capped": round(raw, 1) > score + 0.05, "band": band,
            "parts": parts, "cap": cap, "soft_from": lo,
            "missing": [lab for k, lab, _ in SCORE_PARTS if k not in got]}


def plain_english(m: pd.DataFrame, flags: list[Flag], company: str, val: dict | None = None,
                  cur: str = "$") -> str:
    """A short, jargon-light reading of the numbers for people who don't live in 10-Ks."""
    n = len(m)
    ok = m["owner_earnings"].notna()
    ni_sum, oe_sum = m.loc[ok, "net_income"].sum(), m.loc[ok, "owner_earnings"].sum()
    parts = []
    if ni_sum > 0 and oe_sum <= 0:
        parts.append(
            f"Over the last {n} years {company} reported {fmt_money(m['net_income'].sum(), cur)} of profit, but after "
            f"paying for equipment and working capital the business consumed {fmt_money(-oe_sum, cur)} of cash "
            "instead of producing any for its owners."
        )
    elif ni_sum > 0 and pd.isna(oe_ratio(oe_sum, ni_sum)):
        parts.append(
            f"Over the last {n} years {company}'s reported profit nearly netted out to "
            f"{fmt_money(m['net_income'].sum(), cur)}, while the cash an owner could actually take out came to "
            f"{fmt_money(oe_sum, cur)}. Here the cash figures say more than reported profit."
        )
    elif ni_sum > 0:
        parts.append(
            f"Over the last {n} years {company} reported {fmt_money(m['net_income'].sum(), cur)} of profit. "
            f"After paying for equipment and working capital, about {fmt_pct(oe_sum / ni_sum)} of that "
            f"({fmt_money(oe_sum, cur)}) was cash an owner could actually take out."
        )
    else:
        parts.append(f"{company} lost money in total over the last {n} years, so there were no real profits to convert.")

    cash_beat = int((m["ocf"] > m["net_income"]).sum())
    if m["net_income"].sum() <= 0:
        parts.append(f"Operating cash flow came in above the accounting result in {cash_beat} of {n} years, mostly "
                     "because losses include non-cash charges like depreciation and stock pay.")
    elif cash_beat == n:
        parts.append("Cash from operations beat reported profit every single year, which is what you want to see.")
    elif cash_beat == 0:
        parts.append("Cash from operations fell short of reported profit in every year, a classic warning sign.")
    else:
        parts.append(f"Cash from operations beat reported profit in {cash_beat} of {n} years.")

    reds = [f for f in flags if f.level == "red"]
    ambers = [f for f in flags if f.level == "amber"]
    if reds:
        parts.append("The biggest concern: " + reds[0].title[0].lower() + reds[0].title[1:] + ".")
    elif ambers:
        parts.append("Worth watching: " + ambers[0].title[0].lower() + ambers[0].title[1:] + ".")
    else:
        parts.append("None of the accounting red-flag tests fired.")

    if val and pd.notna(val.get("oe_yield")) and val["oe_yield"] < 0:
        parts.append(f"At today's market value of {fmt_money(val['market_cap'], cur)}, the business burns cash equal "
                     f"to {fmt_pct(-val['oe_yield'])} of that value a year, so investors are paying for growth that "
                     "hasn't shown up in cash yet.")
    elif val and pd.notna(val.get("oe_yield")):
        line = (f"At today's market value of {fmt_money(val['market_cap'], cur)}, the business earns "
                f"{fmt_pct(val['oe_yield'])} a year for its owners")
        if val.get("treasury_10y"):
            better = val["oe_yield"] >= val["treasury_10y"]
            line += (f", {'more' if better else 'less'} than the {fmt_pct(val['treasury_10y'])} a risk-free "
                     "10-year Treasury pays")
        parts.append(line + ".")
    return " ".join(parts)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ").replace("\u200b", " ")).strip()


_SEP = r"\s*[\.\:\-–—]?\s*"
SECTION_PATTERNS = {
    "risk_factors": (
        rf"item\s*1a{_SEP}risk\s*factors",
        rf"item\s*1b{_SEP}unresolved|item\s*1c{_SEP}cybersecurity|item\s*2{_SEP}properties",
    ),
    "mdna": (
        rf"item\s*7{_SEP}management\W{{0,3}}s\s*discussion",
        rf"item\s*7a{_SEP}quantitative|item\s*8{_SEP}financial\s*statements",
    ),
}

# A 20-F puts risk factors under Item 3 (Key Information, part D) and the MD&A equivalent in Item 5.
SECTION_PATTERNS_20F = {
    "risk_factors": (
        rf"item\s*3{_SEP}key\s*information",
        rf"item\s*4{_SEP}information\s*(?:on|about)|item\s*4a{_SEP}unresolved",
    ),
    "mdna": (
        rf"item\s*5{_SEP}operating\s*and\s*financial\s*review",
        rf"item\s*6{_SEP}directors",
    ),
}
_RF_HEADING = re.compile(r"(?:\bD\s*[.:\-–—]?\s*)?risk\s*factors\b", re.I)

PARSER_VERSION = "3"  # bump whenever extraction logic changes, so cached parses are refreshed

SECTION_BUDGET = {"risk_factors": 60_000, "mdna": 80_000, "footnotes": 25_000}


_XREF_BEFORE = re.compile(r"(?:\b(?:in|see|under|and|to|of|within|also|our|the)\s*|[\"“‘'(])\s*$", re.I)


def _is_xref(text: str, start: int, end: int) -> bool:
    """True for in-sentence references like 'discussed in “Item 1A-Risk Factors”' or
    'see Item 7A', which match heading patterns but aren't headings."""
    before = text[max(0, start - 25):start]
    after = text[end:end + 1]
    return bool(_XREF_BEFORE.search(before)) or after in ('"', "”", "’", "'", ")")


def extract_section(text: str, start_pat: str, end_pat: str) -> tuple[str, tuple[int, int] | None]:
    """Find the real section body. Three traps: the table of contents repeats every
    heading (short spans), forward-looking-statement boilerplate cross-references
    sections in quotes, and MD&A refers ahead to Item 7A. Skip references, then take
    the longest heading-to-next-heading span."""
    end_re = re.compile(end_pat, re.I)
    starts = list(re.finditer(start_pat, text, re.I))
    headings = [s for s in starts if not _is_xref(text, s.start(), s.end())] or starts
    best: tuple[int, int] | None = None
    for s in headings:
        end = None
        for e in end_re.finditer(text, s.end()):
            if not _is_xref(text, e.start(), e.end()):
                end = e.start()
                break
        end = end if end is not None else min(len(text), s.start() + 150_000)
        if best is None or end - s.start() > best[1] - best[0]:
            best = (s.start(), end)
    if best is None or best[1] - best[0] < 500:
        return "", None
    return text[best[0]:best[1]], best


FOOTNOTE_TERMS = re.compile(
    r"non-gaap|adjusted ebitda|off-balance|purchase obligation|unconditional purchase"
    r"|operating lease|finance lease|variable interest entit|guarantee|contingenc"
    r"|concentration of|accounted for (?:approximately )?\d+%|\d+% of (?:our |total |net )?(?:revenue|sales)"
    r"|related part|goodwill impairment|restructuring|material weakness|change in (?:accounting )?estimate"
    r"|capitalized software|supplier financ",
    re.I,
)


def footnote_snippets(text: str, skip: list[tuple[int, int]] | None = None,
                      window: int = 450, max_chars: int = SECTION_BUDGET["footnotes"]) -> str:
    """Pull short windows around footnote-risk keywords, round-robin across
    keyword types so 300 mentions of 'operating lease' can't crowd out the one
    'material weakness'."""
    skip = skip or []
    groups: dict[str, list[int]] = {}
    for mt in FOOTNOTE_TERMS.finditer(text):
        if any(a <= mt.start() < b for a, b in skip):
            continue
        key = re.sub(r"\d+", "#", mt.group(0).lower())
        groups.setdefault(key, []).append(mt.start())

    chosen: list[int] = []
    budget, per = max_chars, 2 * window
    queues = [list(v) for v in groups.values()]
    while queues and budget > per:
        nxt = []
        for q in queues:
            while q:
                pos = q.pop(0)
                if all(abs(pos - c) > per for c in chosen):
                    chosen.append(pos)
                    budget -= per
                    break
            if q:
                nxt.append(q)
            if budget <= per:
                break
        queues = nxt

    snippets = [text[max(0, p - window): p + window].strip() for p in sorted(chosen)]
    return "\n[...]\n".join(f"…{s}…" for s in snippets)


def _trim_to_risk_heading(text: str, span: tuple[int, int]) -> tuple[int, int]:
    """Inside a 20-F's Item 3, skip parts A-C (often long China-structure disclosures) and start at the
    'D. Risk Factors' heading: not a cross-reference, not in quotes, followed by a new sentence."""
    a, b = span
    for mt in _RF_HEADING.finditer(text, a, b):
        s, e = mt.start(), mt.end()
        if _is_xref(text, s, e) or re.search(r"[\"“”'‘’]", text[max(0, s - 6):s]):
            continue
        if re.match(r"\s[A-Z]", text[e:e + 2]):
            return s, b
    return span


def extract_sections(raw_text: str, form: str | None = "10-K") -> dict[str, str]:
    """Risk factors, MD&A and footnote snippets. form=None (an uploaded PDF) tries 10-K headings, then 20-F."""
    text = normalize(raw_text)

    def run(patterns: dict, is_20f: bool):
        out, spans = {}, []
        for name, (start, end) in patterns.items():
            body, span = extract_section(text, start, end)
            if span and is_20f and name == "risk_factors":
                span = _trim_to_risk_heading(text, span)
                body = text[span[0]:span[1]]
            out[name] = body[: SECTION_BUDGET[name]]
            if span:
                spans.append(span)
        return out, spans

    is_20f = form == "20-F"
    out, spans = run(SECTION_PATTERNS_20F if is_20f else SECTION_PATTERNS, is_20f)
    if form is None and not out["mdna"] and not out["risk_factors"]:
        out, spans = run(SECTION_PATTERNS_20F, True)
    out["footnotes"] = footnote_snippets(text, skip=spans)
    return out


def sections_from_paste(risk: str, mdna: str, notes: str) -> dict[str, str]:
    risk, mdna, notes = normalize(risk), normalize(mdna), normalize(notes)
    return {
        "risk_factors": risk[: SECTION_BUDGET["risk_factors"]],
        "mdna": mdna[: SECTION_BUDGET["mdna"]],
        "footnotes": notes[: SECTION_BUDGET["footnotes"]] if notes else footnote_snippets(mdna + " " + risk),
    }


# ---------------------------------------------------------------------------
# 6. Claude prompt + exportable report
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a forensic buy-side equity analyst writing an internal memo for a \
long-only fund that invests on Buffett/Fisher principles. You are skeptical of management, \
precise about accounting, and direct.

Rules:
- Ground every claim in the computed figures or the filing excerpts you are given.
- Anything inside quotation marks must be copied verbatim from the excerpts. Never invent, \
merge or tidy a quote.
- If the excerpts don't contain evidence for a point, say so plainly instead of guessing.
- Name numbers, years and line items. No filler, no hedging boilerplate."""


def build_memo_prompt(ticker: str, company: str, m: pd.DataFrame, flags: list[Flag],
                      sections: dict[str, str], filing_note: str, cur: str = "$") -> tuple[str, str]:
    flag_lines = "\n".join(f"- [{f.level.upper()}] {f.check}: {f.title}. {f.detail}" for f in flags)
    user = f"""Company: {company} ({ticker})
Filing: {filing_note}

<computed_metrics>
{metrics_markdown(m, cur)}

Owner earnings = net income + D&A − CapEx − increase in working capital.
Accruals ratio = (net income − operating cash flow) / total assets.
</computed_metrics>

<automated_flags>
{flag_lines or "- none"}
</automated_flags>

<item_1a_risk_factors>
{sections.get("risk_factors") or "[not provided]"}
</item_1a_risk_factors>

<item_7_mdna>
{sections.get("mdna") or "[not provided]"}
</item_7_mdna>

<footnote_snippets>
{sections.get("footnotes") or "[not provided]"}
</footnote_snippets>

Write the memo in markdown. Open with a three-sentence paragraph headed "**Bottom line.**", then \
exactly these four sections as H2 headings:

## 1. Numbers vs. Narrative
Set the cash-conversion figures (operating cash flow vs net income, accruals ratio, owner earnings vs \
GAAP, working-capital moves) against how MD&A explains them. Does management honestly explain why cash \
flow lagged or beat net income? Name specific gaps or omissions.

## 2. Hidden Accounting & Footnote Risks
Non-GAAP adjustments, off-balance-sheet leases, purchase obligations and commitments, customer or \
supplier concentration, reserves, capitalization policies. For each: what it is, its size if stated, \
and why it matters to owner earnings.

## 3. Moat & Pricing Power Verdict
Concrete evidence (price increases, gross-margin behaviour, renewal or retention rates, switching \
costs, competitive language in the risk factors) on whether the company can raise prices without \
losing customers. End with one line: "Verdict: Wide / Narrow / None / Unclear" and the reason.

## 4. Management Candor Score
First line exactly "**Score: X/10**". Then 2–4 verbatim quotes from the excerpts, each followed by one \
sentence on whether it is candid or evasive and why.

Keep it under 900 words."""
    return SYSTEM_PROMPT, user


def scores_markdown(mscore: dict | None, zscore: dict | None, fscore: dict | None, fflags: list[Flag]) -> str:
    """The second-opinion scores and filing record, for the downloadable report."""
    lines = []
    if mscore:
        lines.append(f"- Beneish M-Score ({fy_label(mscore['year'])}): {mscore['score']:.2f}, "
                     f"{mscore['label'].lower()} (likely-manipulator cut-off: −1.78)"
                     + (f"; set to neutral for missing data: {', '.join(mscore['imputed'])}" if mscore["imputed"] else ""))
    if zscore:
        lines.append(f"- Altman Z-Score ({fy_label(zscore['year'])}): {zscore['score']:.2f}, {zscore['label'].lower()} "
                     "(distress below 1.81, safe above 2.99)")
    if fscore:
        failed = [n for n, ok in fscore["tests"] if ok is False]
        lines.append(f"- Piotroski F-Score ({fy_label(fscore['year'])}): {fscore['score']} of {fscore['out_of']}, "
                     f"{fscore['label'].lower()}" + (f"; failed: {'; '.join(failed).lower()}" if failed else ""))
    lines += [f"- Filing record: {f.title}. {f.detail}" for f in fflags]
    if not lines:
        return ""
    return "\n## Second opinion: classic forensic scores\n\n" + "\n".join(lines) + "\n"


def build_report(ticker: str, company: str, m: pd.DataFrame, flags: list[Flag],
                 memo: str | None, filing_note: str | None, cur: str = "$",
                 thresholds: dict | None = None, source: str = "Yahoo Finance",
                 val: dict | None = None, financial: bool = False) -> str:
    th = thresholds or {"accrual_limit": 0.05, "bloat_margin": 0.05, "capex_limit": 0.80}
    labels = fy_labels(m)
    last = m.iloc[-1]
    cum = cumulative_oe_ratio(m)
    n = {lvl: sum(f.level == lvl for f in flags) for lvl in ("red", "amber", "green")}
    icon = {"red": "🔴 RED", "amber": "🟠 AMBER", "green": "🟢 PASS"}
    _, headline, blurb = verdict(flags, m)
    if financial:
        headline, blurb = ("Not a fit for this framework", "This is a financial company (bank, insurer, broker or "
                           "REIT). Its cash flow, CapEx and working capital don't mean what they mean elsewhere, so "
                           "treat the flags as noise.")

    out = [
        f"# {company} ({ticker}): 10-K Forensic & Owner Earnings Audit",
        "",
        f"Generated {dt.date.today():%d %b %Y}. Financials: {source}, {labels[0]}–{labels[-1]}. "
        f"Filing reviewed: {filing_note or 'none'}.",
        "",
        f"**Verdict: {headline}.** {blurb}",
        "",
        plain_english(m, flags, company, val, cur),
        "",
        "## Snapshot",
        "",
        f"- Owner earnings, {labels[-1]}: {fmt_money(last['owner_earnings'], cur)} "
        f"({fmt_x(last['oe_to_ni'])} GAAP net income of {fmt_money(last['net_income'], cur)})",
        f"- Cumulative owner earnings / net income, {len(m)} years: {fmt_pct(cum)}",
        f"- Accruals ratio, {labels[-1]}: {fmt_pct(last['accruals_ratio'])}",
        f"- CapEx / operating cash flow, {labels[-1]}: {fmt_pct(last['capex_intensity'])}",
        f"- Automated checks: {n['red']} red, {n['amber']} amber, {n['green']} pass",
    ]
    if val:
        p_oe = "n/a" if pd.isna(val["p_oe"]) else f"{val['p_oe']:.1f}x"
        out.append(
            f"- Market cap: {fmt_money(val['market_cap'], cur)}; owner-earnings yield {fmt_pct(val['oe_yield'])} "
            f"({fmt_pct(val['oe_yield_avg'])} on the {len(m)}-year average); price / owner earnings {p_oe}"
        )
        if val.get("treasury_10y"):
            out.append(f"- 10-year US Treasury yield: {fmt_pct(val['treasury_10y'])} "
                       f"(owner-earnings yield spread {fmt_pct(val['spread'], signed=True)})")
    out += [
        "",
        "## Owner earnings and earnings quality",
        "",
        metrics_markdown(m, cur),
        "",
        "## Automated red-flag checks",
        "",
        f"Thresholds: accruals > {th['accrual_limit']:.0%}; receivables/inventory growth more than "
        f"{th['bloat_margin']:.0%} pts above revenue growth with an excess build of at least "
        f"{th.get('materiality', 0.005):.1%} of revenue; CapEx > {th['capex_limit']:.0%} of operating cash flow.",
        "",
    ]
    out += [f"- {icon[f.level]} | {f.check}. {f.title}. {f.detail}" for f in flags]
    out += [
        "",
        "## 10-K cross-examination",
        "",
        memo.strip() if memo else "_Not run. Load a 10-K in Module C to add the filing analysis._",
        "",
        "---",
        "",
        f"CapEx basis: {'Greenwald maintenance-CapEx estimate (growth CapEx = average PP&E/sales x sales increase)' if m.attrs.get('capex_basis') == 'maintenance' else 'total CapEx (conservative)'}. "
        "Accruals are scaled by average total assets (Sloan, 1996). "
        "Method. Owner-earnings yield = latest owner earnings / current market cap, compared with the "
        "10-year Treasury yield as Buffett compares a business to a bond. "
        "Owner earnings = net income + D&A − CapEx − increase in working capital "
        "(Buffett, 1986 Berkshire letter). Total CapEx stands in for maintenance CapEx, which "
        "companies don't disclose, so owner earnings are conservative for fast-growing businesses. "
        f"Working-capital change is {m.attrs.get('wc_source', 'taken from the cash flow statement')}. "
        "Accruals ratio = (net income − operating cash flow) / average total assets.",
        "",
        "Educational research tool. Not investment advice.",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Banks, insurers and REITs: the numbers that describe them (owner earnings doesn't)
# ---------------------------------------------------------------------------

# us-gaap tags for the lines a bank or REIT is judged on, tried in order. Duration = flow over the year.
FIN_TAGS: dict[str, tuple[bool, list[str]]] = {
    "net_interest_income": (True, ["InterestIncomeExpenseNet", "InterestIncomeExpenseAfterProvisionForLoanLoss",
                                   "NetInterestIncome"]),
    "interest_income": (True, ["InterestAndDividendIncomeOperating", "InterestIncomeOperating"]),
    "provision": (True, ["ProvisionForLoanLeaseAndOtherLosses", "ProvisionForCreditLosses",
                         "ProvisionForLoanAndLeaseLosses", "CreditLossExpenseReversal"]),
    "noninterest_expense": (True, ["NoninterestExpense"]),
    "noninterest_income": (True, ["NoninterestIncome"]),
    "loans": (False, ["LoansAndLeasesReceivableNetReportedAmount", "LoansAndLeasesReceivableNetOfDeferredIncome",
                      "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss"]),
    "deposits": (False, ["Deposits"]),
    "re_gains": (True, ["GainLossOnSaleOfRealEstateInvestmentProperty", "GainsLossesOnSalesOfInvestmentRealEstate",
                        "GainLossOnSaleOfPropertiesNetOfApplicableIncomeTaxes", "GainLossOnSaleOfProperties",
                        "GainLossOnDispositionOfAssets1"]),
    "re_impairment": (True, ["ImpairmentOfRealEstate", "RealEstateImpairment"]),
    "re_depreciation": (True, ["DepreciationAndAmortizationOfRealEstate", "RealEstateDepreciationAndAmortization",
                               "DepreciationDepletionAndAmortization", "DepreciationAndAmortization"]),
    "premiums": (True, ["PremiumsEarnedNet"]),
    "claims": (True, ["PolicyholderBenefitsAndClaimsIncurredNet", "IncurredClaimsPropertyCasualtyAndLiability"]),
}


def fin_extras(facts: dict, currency: str | None = None) -> dict[str, pd.Series]:
    """Annual series for FIN_TAGS (first tag with data wins), in the company's reporting currency."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    unit = currency or "USD"
    out = {}
    for key, (duration, tags) in FIN_TAGS.items():
        for tag in tags:
            if tag in gaap:
                ser = _xbrl_annual(gaap[tag], duration, unit)
                if ser is not None and len(ser):
                    out[key] = ser
                    break
    return out


def cumulative_capex_ratio(m: pd.DataFrame) -> float:
    """CapEx over the whole window as a share of operating cash flow over the same years (one lumpy year doesn't
    decide it). NaN when operating cash flow was negative in total."""
    ocf, cap = m["ocf"].sum(min_count=1), m["capex_used"].sum(min_count=1)
    return float(cap / ocf) if pd.notna(ocf) and pd.notna(cap) and ocf > 0 else np.nan


def sic_sector(sic: int | None) -> str | None:
    """The leaderboard sector for an SEC industry (SIC) code, when Yahoo's profile isn't available."""
    if not sic:
        return None
    for lo, hi, sec in ((3570, 3579, "Tech"), (3600, 3699, "Tech"), (3820, 3829, "Tech"), (7370, 7379, "Tech"), (4800, 4899, "Communication"),
                        (2710, 2741, "Communication"), (7810, 7829, "Communication"), (7900, 7999, "Communication"), (3711, 3716, "Consumer cyclical"), (5200, 5399, "Consumer cyclical"),
                        (5500, 5599, "Consumer cyclical"), (5600, 5799, "Consumer cyclical"), (5800, 5899, "Consumer cyclical"), (5940, 5999, "Consumer cyclical"), (7000, 7099, "Consumer cyclical"),
                        (2300, 2399, "Consumer cyclical"), (3940, 3949, "Consumer cyclical"), (2000, 2199, "Consumer staples"), (2840, 2844, "Consumer staples"), (5400, 5499, "Consumer staples"),
                        (5912, 5912, "Consumer staples"), (2830, 2836, "Healthcare"), (3841, 3851, "Healthcare"), (8000, 8099, "Healthcare"), (8731, 8734, "Healthcare"),
                        (1300, 1399, "Energy"), (2900, 2999, "Energy"), (4610, 4619, "Energy"), (4900, 4999, "Utilities"), (1000, 1299, "Materials"),
                        (1400, 1499, "Materials"), (2600, 2699, "Materials"), (2800, 2829, "Materials"), (2850, 2899, "Materials"), (3200, 3399, "Materials"),
                        (1500, 1799, "Industrials"), (3400, 3569, "Industrials"), (3580, 3599, "Industrials"), (3717, 3799, "Industrials"), (3810, 3819, "Industrials"),
                        (4000, 4799, "Industrials"), (5000, 5199, "Industrials"), (7300, 7369, "Industrials"), (8700, 8730, "Industrials"), (8740, 8748, "Industrials"),
                        (6500, 6599, "Real estate"), (6798, 6798, "Real estate"), (6324, 6324, "Healthcare"),
                        (6000, 6499, "Financials")):
        if lo <= sic <= hi:
            return sec
    return None



def financial_kind(sector: str | None, industry: str | None, sic: int | None = None) -> str:
    """'REIT', 'Bank', 'Insurer', 'Life insurer' or 'Financial' (asset managers, brokers, exchanges, funds), from the SEC's SIC code
    when there is one, else Yahoo's sector and industry words."""
    if sic == 6798:
        return "REIT"
    if sic is not None and (6020 <= sic <= 6036 or sic in (6111, 6141, 6153)):
        return "Bank"
    if sic == 6311:  # life insurers: benefits run close to premiums by design, so the claims test doesn't fit
        return "Life insurer"
    if sic is not None and 6311 <= sic <= 6411:
        return "Insurer"
    txt = " ".join(x for x in (sector, industry) if x).lower()
    if "insurance - life" in txt or "life insurance" in txt:
        return "Life insurer"
    if "reit" in txt or "real estate investment" in txt or (sector or "").lower() == "real estate":
        return "REIT"
    if "bank" in txt or "savings" in txt or "credit services" in txt or "commercial banks" in txt:
        return "Bank"
    if "insurance" in txt or "insurer" in txt or "reinsur" in txt:
        return "Insurer"
    return "Financial"


def _div(a, b):
    try:
        return a / b if a is not None and b is not None and pd.notna(a) and pd.notna(b) and b != 0 else np.nan
    except TypeError:
        return np.nan


def financial_view(m: pd.DataFrame, kind: str, extras: dict | None, ttl_years: int = 4) -> dict:
    """The metrics that describe a bank, REIT or insurer, year by year, with a few plain checks.

    Returns {"rows": [(label, {fy: value}, fmt)], "checks": [(level, title, detail)]}. Built only from what the
    filings provide; a line the company doesn't report is left out rather than guessed."""
    ex = extras or {}
    idx = m.index[-ttl_years:]
    def series(key):
        s_ = ex.get(key)
        if s_ is None:
            return pd.Series(np.nan, index=idx)
        return s_.reindex(idx, method="nearest", tolerance=pd.Timedelta(days=20))
    ni, eq, ta = m["net_income"].reindex(idx), m["equity"].reindex(idx), m["total_assets"].reindex(idx)
    rows, checks = [], []
    avg_eq = (eq + eq.shift(1)) / 2
    roe = ni / avg_eq.fillna(eq)
    roa = ni / ((ta + ta.shift(1)) / 2).fillna(ta)
    rows.append(("Return on equity", roe, "pct"))
    rows.append(("Return on assets", roa, "pct"))
    rows.append(("Equity / assets", eq / ta, "pct"))
    div_paid = m["dividends"].reindex(idx).abs() if "dividends" in m else pd.Series(np.nan, index=idx)
    if kind == "Bank":
        nii, prov, nie, nonii = (series(k) for k in ("net_interest_income", "provision", "noninterest_expense",
                                                   "noninterest_income"))
        loans, deps = series("loans"), series("deposits")
        rev = nii + nonii.fillna(0) if nii.notna().any() else m["revenue"].reindex(idx)
        if nii.notna().any():
            rows.append(("Net interest income", nii, "money"))
            rows.append(("Net interest income / assets", nii / ta, "pct"))
        if nie.notna().any() and rev.notna().any():
            rows.append(("Efficiency ratio (costs / revenue)", nie / rev, "pct"))
        if prov.notna().any():
            rows.append(("Credit-loss provisions", prov, "money"))
            if loans.notna().any():
                rows.append(("Provisions / loans", prov / loans, "pct"))
        if loans.notna().any() and deps.notna().any():
            rows.append(("Loans / deposits", loans / deps, "pct"))
        p = (prov / loans).dropna()
        if len(p) >= 2:
            lvl = "red" if p.iloc[-1] > 2 * max(p.iloc[:-1].mean(), 1e-9) and p.iloc[-1] > 0.005 else \
                "amber" if p.iloc[-1] > 1.3 * max(p.iloc[:-1].mean(), 1e-9) and p.iloc[-1] > 0.003 else "green"
            checks.append((lvl, "Credit losses", f"Provisions at {p.iloc[-1]:.2%} of loans in {fy_label(p.index[-1])} "
                                                 f"(earlier years averaged {p.iloc[:-1].mean():.2%})."))
        e = (nie / rev).dropna()
        if len(e):
            lvl = "green" if e.iloc[-1] < 0.6 else "amber" if e.iloc[-1] < 0.7 else "red"
            checks.append((lvl, "Efficiency", f"Costs took {e.iloc[-1]:.0%} of revenue in {fy_label(e.index[-1])} "
                                              "(under 60% is lean for a bank)."))
        ld = (loans / deps).dropna()
        if len(ld):
            lvl = "green" if ld.iloc[-1] <= 0.9 else "amber" if ld.iloc[-1] <= 1.0 else "red"
            checks.append((lvl, "Funding", f"Loans are {ld.iloc[-1]:.0%} of deposits (above 100% means it leans on "
                                           "less stable funding than deposits)."))
    elif kind == "REIT":
        dep = series("re_depreciation")
        dep = dep.where(dep.notna(), m["da"].reindex(idx))
        gains, imp = series("re_gains").fillna(0), series("re_impairment").fillna(0)
        ffo = ni + dep - gains + imp
        rows.append(("Funds from operations (FFO)", ffo, "money"))
        rows.append(("Dividends paid", div_paid, "money"))
        payout = div_paid / ffo.where(ffo > 0)
        rows.append(("Dividends / FFO", payout, "pct"))
        if "shares" in m:
            sh = m["shares"].reindex(idx)
            rows.append(("FFO per share", ffo / sh, "per_share"))
        pay = payout.dropna()
        if len(pay):
            lvl = "green" if pay.iloc[-1] <= 0.9 else "amber" if pay.iloc[-1] <= 1.0 else "red"
            checks.append((lvl, "Dividend cover", f"Dividends took {pay.iloc[-1]:.0%} of FFO in "
                                                  f"{fy_label(pay.index[-1])} (over 100% means paying out more than "
                                                  "the properties earn)."))
        f_ = ffo.dropna()
        if len(f_) >= 2 and f_.iloc[0] > 0:
            g = (f_.iloc[-1] / f_.iloc[0]) ** (1 / (len(f_) - 1)) - 1 if f_.iloc[-1] > 0 else np.nan
            if pd.notna(g):
                checks.append(("green" if g >= 0 else "amber", "FFO trend",
                               f"FFO grew {g:+.1%} a year from {fy_label(f_.index[0])} to {fy_label(f_.index[-1])}."))
    elif kind in ("Insurer", "Life insurer"):
        prem, claims = series("premiums"), series("claims")
        if prem.notna().any():
            rows.append(("Premiums earned", prem, "money"))
        if kind == "Life insurer":
            prem = pd.Series(np.nan, index=idx)  # no claims test for a life insurer (see financial_kind)
        if prem.notna().any() and claims.notna().any():
            lr = claims / prem
            rows.append(("Loss ratio (claims / premiums)", lr, "pct"))
            l_ = lr.dropna()
            if len(l_):
                checks.append(("green" if l_.iloc[-1] < 0.7 else "amber" if l_.iloc[-1] < 0.85 else "red",
                               "Underwriting", f"Claims took {l_.iloc[-1]:.0%} of premiums in "
                                               f"{fy_label(l_.index[-1])}."))
    rows.append(("Dividends / net income", div_paid / ni.where(ni > 0), "pct"))
    r_ = roe.dropna()
    if len(r_):
        lvl = "green" if r_.iloc[-1] >= 0.10 else "amber" if r_.iloc[-1] >= 0.06 else "red"
        checks.insert(0, (lvl, "Profitability", f"Return on equity {r_.iloc[-1]:.1%} in {fy_label(r_.index[-1])} "
                                                "(10%+ is solid for a financial company)."))
    lev = (eq / ta).dropna()
    if len(lev) and kind in ("Bank", "Insurer", "Life insurer", "Financial"):
        lvl = "green" if lev.iloc[-1] >= 0.08 else "amber" if lev.iloc[-1] >= 0.05 else "red"
        checks.append((lvl, "Capital cushion", f"Equity is {lev.iloc[-1]:.1%} of assets (a thin cushion means small "
                                               "losses on assets can wipe out shareholders)."))
    return {"rows": [(lbl, ser, fmt) for lbl, ser, fmt in rows if ser.notna().any()], "checks": checks}


def financial_score(m: pd.DataFrame, view: dict, kind: str) -> dict | None:
    """A score out of 10 for a bank, REIT or insurer, from the numbers that describe it (the main score's tests
    don't fit them). Same idea as quality_score: each part scores 0 to 1 on a straight line between a weak and a
    strong value, parts that can't be measured are left out, and the rest are scaled up to 10."""
    rows = {lbl: ser.dropna() for lbl, ser, _ in view.get("rows", [])}

    def last(lbl):
        s_ = rows.get(lbl)
        return float(s_.iloc[-1]) if s_ is not None and len(s_) else None

    def growth(lbl):
        s_ = rows.get(lbl)
        if s_ is None or len(s_) < 2 or s_.iloc[0] <= 0 or s_.iloc[-1] <= 0:
            return None
        return float((s_.iloc[-1] / s_.iloc[0]) ** (1 / (len(s_) - 1)) - 1)
    got: list[tuple[str, float, float]] = []  # (what it measures, 0-1, weight)
    lev = last("Equity / assets")
    if kind == "REIT":
        eq = m["equity"].reindex(rows["Funds from operations (FFO)"].index) if "Funds from operations (FFO)" in rows \
            else None
        ffo = rows.get("Funds from operations (FFO)")
        if ffo is not None and eq is not None and len(ffo) and pd.notna(eq.iloc[-1]) and eq.iloc[-1] > 0:
            got.append(("FFO return on equity (3% scores nothing, 10%+ full marks)",
                        _lin(float(ffo.iloc[-1] / eq.iloc[-1]), 0.03, 0.10), 2.5))
        pay = last("Dividends / FFO")
        if pay is not None:
            got.append(("Dividend cover: dividends / FFO (110% scores nothing, 75% or less full marks)",
                        _lin(pay, 1.10, 0.75), 2.5))
        g = growth("Funds from operations (FFO)")
        if g is not None:
            got.append(("FFO growth a year (-5% scores nothing, +5% or more full marks)", _lin(g, -0.05, 0.05), 2.0))
        g = growth("FFO per share")
        if g is not None:
            got.append(("FFO per share growth a year, after new shares (-5% nothing, +5% full)",
                        _lin(g, -0.05, 0.05), 1.5))
        if lev is not None:
            got.append(("Equity / assets: how little it leans on debt (25% scores nothing, 50%+ full marks)",
                        _lin(lev, 0.25, 0.50), 1.5))
    else:
        roe = last("Return on equity")
        if roe is not None:
            got.append(("Return on equity (2% scores nothing, 15%+ full marks)", _lin(roe, 0.02, 0.15), 3.0))
        if lev is not None:
            got.append(("Capital cushion: equity / assets (4% scores nothing, 10%+ full marks)",
                        _lin(lev, 0.04, 0.10), 2.0))
        if kind == "Bank":
            eff = last("Efficiency ratio (costs / revenue)")
            if eff is not None:
                got.append(("Efficiency: costs / revenue (75% scores nothing, 50% or less full marks)",
                            _lin(eff, 0.75, 0.50), 2.0))
            p = rows.get("Provisions / loans")
            if p is not None and len(p) >= 2:
                base = max(float(p.iloc[:-1].mean()), 1e-9)
                got.append(("Credit losses: provisions against their usual level (double scores nothing)",
                            _lin(float(p.iloc[-1]) / base, 2.0, 1.0), 2.0))
            ld = last("Loans / deposits")
            if ld is not None:
                got.append(("Funding: loans / deposits (110% scores nothing, 80% or less full marks)",
                            _lin(ld, 1.10, 0.80), 1.0))
        elif kind == "Insurer":
            lr = last("Loss ratio (claims / premiums)")
            if lr is not None:
                got.append(("Underwriting: claims / premiums (90% scores nothing, 60% or less full marks)",
                            _lin(lr, 0.90, 0.60), 2.5))
        pni = last("Dividends / net income")
        if pni is not None:
            got.append(("Dividends / net income (120% scores nothing, 60% or less full marks)",
                        _lin(pni, 1.20, 0.60), 1.0))
        r_ = rows.get("Return on equity")
        if r_ is not None and len(r_) >= 3:
            got.append(("Profitable every year shown (share of years with a profit)", float((r_ > 0).mean()), 1.0))
    weight = sum(w for _, _, w in got)
    # Only with at least one test that's specific to the kind (a bank's costs or credit losses, a REIT's dividend
    # cover, an insurer's underwriting): returns and capital alone gave brokers and asset managers easy 10s.
    specific = {"Bank": ("Efficiency", "Credit losses", "Funding"), "REIT": ("Dividend cover", "FFO growth"),
                "Insurer": ("Underwriting",)}.get(kind, ())
    if len(got) < 3 or weight < 5 or not any(lab.startswith(specific) for lab, _, _ in got if specific):
        return None
    scale = 10.0 / weight
    parts = [{"label": lab, "max": round(w * scale, 2), "points": round(f * w * scale, 2)} for lab, f, w in got]
    score = round(min(10.0, sum(p_["points"] for p_ in parts)), 1)
    return {"score": score, "parts": parts, "kind": kind,
            "band": "Strong" if score >= 8 else "Solid" if score >= 6 else "Mixed" if score >= 4 else "Weak"}


# ---------------------------------------------------------------------------
# Market context for traders: volatility, beta and how the stock moves on its results
# ---------------------------------------------------------------------------

def trading_context(close: pd.Series, bench: pd.Series | None, earnings: list[str] | None,
                    today: pd.Timestamp | None = None) -> dict:
    """30-day and 1-year volatility, beta against the S&P 500, the two-day move around each recent earnings
    release (8-K Item 2.02 dates from the SEC) and an estimate of the next one. Daily closes, any index tz-naive."""
    out: dict = {}
    c = close.dropna()
    c = c[c > 0]
    if len(c) < 30:
        return out
    r = np.log(c).diff().dropna()
    out["hv30"] = float(r.tail(21).std() * np.sqrt(252))
    # The past year's range and change, as stock pages show it (Simply Wall St, GuruFocus): where the price sits
    last_day = c.index[-1]
    yr = c[c.index > last_day - pd.Timedelta(days=365)]
    if len(yr) >= 200:  # most of a year of trading days
        out["hi52"], out["lo52"] = float(yr.max()), float(yr.min())
        out["off_high"] = float(c.iloc[-1] / yr.max() - 1)
        start = c[c.index <= last_day - pd.Timedelta(days=365)]
        if len(start):
            out["ret_1y"] = float(c.iloc[-1] / start.iloc[-1] - 1)
    if len(r) >= 120:
        out["hv1y"] = float(r.tail(252).std() * np.sqrt(252))
    if bench is not None and len(bench.dropna()) > 60:
        rb = np.log(bench.dropna()[bench.dropna() > 0]).diff().dropna()
        j = pd.concat([r.rename("s"), rb.rename("b")], axis=1, join="inner").tail(252)
        if len(j) >= 120 and j["b"].var() > 0:
            out["beta"] = float(j["s"].cov(j["b"]) / j["b"].var())
    moves = []
    idx = c.index
    for d in sorted(set(earnings or [])):
        t = pd.Timestamp(d)
        before, after = idx[idx < t], idx[idx > t]
        if len(before) == 0 or len(after) == 0 or (t - before[-1]).days > 7:
            continue
        moves.append((t.date().isoformat(), float(c[after[0]] / c[before[-1]] - 1)))
    moves = moves[-8:]
    if len(moves) >= 3:
        out["moves"] = moves
        out["typical_move"] = float(np.median([abs(x) for _, x in moves]))
    ds = sorted(pd.Timestamp(d) for d in set(earnings or []))
    if len(ds) >= 3:
        gaps = [(b - a).days for a, b in zip(ds[-9:], ds[-8:])]
        gap = float(np.median(gaps)) if gaps else 0
        if 70 <= gap <= 200:
            nxt = ds[-1] + pd.Timedelta(days=round(gap))
            today = pd.Timestamp.today().normalize() if today is None else today
            out["next_est"] = nxt.date().isoformat()
            out["next_overdue"] = bool(nxt < today - pd.Timedelta(days=10))
        out["last_report"] = ds[-1].date().isoformat()
    return out


def priced_for_perfection(oe_yield, implied_growth, typical_move, hv30, n_red: int, cash_backing) -> tuple[str, str, list]:
    """Valuation + how violently it moves + accounting strain, in one plain line. (level, headline, reasons)."""
    rich_r, jumpy_r, weak_r = [], [], []
    if oe_yield is not None and pd.notna(oe_yield) and oe_yield < 0.02:
        rich_r.append(f"owner-earnings yield only {oe_yield:.1%}" if oe_yield > 0 else "no owner earnings to pay for "
                                                                                     "the price")
    if implied_growth is not None and pd.notna(implied_growth) and implied_growth > 0.15:
        rich_r.append(f"the price needs {implied_growth:.0%} a year of cash-flow growth")
    if typical_move is not None and pd.notna(typical_move) and typical_move >= 0.07:
        jumpy_r.append(f"moves about {typical_move:.0%} on a typical earnings release")
    if hv30 is not None and pd.notna(hv30) and hv30 >= 0.45:
        jumpy_r.append(f"{hv30:.0%} annualised volatility over the last month")
    if n_red:
        weak_r.append(f"{n_red} red flag{'s' if n_red > 1 else ''} in the accounting")
    if cash_backing is not None and pd.notna(cash_backing) and cash_backing < 0.6:
        weak_r.append(f"only {cash_backing:.0%} of profit backed by owner cash")
    rich, jumpy, weak = bool(rich_r), bool(jumpy_r), bool(weak_r)
    reasons = rich_r + jumpy_r + weak_r
    if rich and jumpy and weak:
        return "red", "Priced for perfection, with cracks underneath", reasons
    if rich and weak:
        return "red", "Expensive while the accounting shows strain", reasons
    if rich and jumpy:
        return "amber", "Priced for perfection: big moves on results, though the accounting holds up", reasons
    if weak and jumpy:
        return "amber", "Jumpy, with accounting strain", reasons
    if rich:
        return "amber", "Expensive, but steady and cash-backed", reasons
    if weak:
        return "amber", "Not priced for perfection, but the accounting needs a look", reasons
    if jumpy:
        return "amber", "Sound accounting, fair price, but it moves a lot", reasons
    return "green", "Room for error: fair price, steady trading and cash-backed profit", reasons
