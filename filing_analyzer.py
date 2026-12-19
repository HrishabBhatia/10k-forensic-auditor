"""
filing_analyzer.py: a free, rule-based cross-examination of a 10-K or 20-F.

No AI and no API key. Every quote is copied verbatim from the filing, so it
cannot be invented. The scores are transparent heuristics built on published
research:

- Readability: Gunning Fog index. Li (2008, Journal of Accounting and
  Economics) found firms with lower earnings file harder-to-read annual reports.
- Tone: uncertainty-word density, using a short word list modelled on the
  Loughran & McDonald (2011) finance dictionaries.
- Coverage: whether MD&A actually discusses each accounting red flag the
  numbers raised.
- Non-GAAP reliance: how often MD&A leans on "adjusted" measures.
"""
from __future__ import annotations

import os as _os

# When this file was loaded; app.py reloads the module if the file on disk is newer.
_FILE_MTIME = _os.path.getmtime(__file__)

import re

import numpy as np
import pandas as pd

from forensics import Flag, fmt_money, fmt_pct, fy_label

# ---------------------------------------------------------------------------
# Text utilities
# ---------------------------------------------------------------------------

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


_PAGE_FURNITURE = re.compile(r"\b\d{1,3}\s+Table of Contents\b|\bTable of Contents\b")
_CAPS_PREFIX = re.compile(r"^(?:[A-Z][A-Z&,'\-]+\s+){2,}(?=[A-Z][a-z])")
_NUM_TOKEN = re.compile(r"^[\$\(]*[\d][\d,.]*[%\)]*$")


def _is_table(s: str) -> bool:
    """Flattened financial tables look like sentences full of bare numbers."""
    toks = s.split()
    nums = sum(bool(_NUM_TOKEN.match(t)) for t in toks)
    return (nums >= 6 and nums / max(len(toks), 1) > 0.18) or s.count("$") >= 4 or \
        bool(re.search(r"\b(?:19|20)\d\d\s+(?:19|20)\d\d\b", s)) or "following table" in s.lower()


def sentences(text: str) -> list[str]:
    text = _PAGE_FURNITURE.sub(" ", text or "")
    out = []
    for raw in _SENT_SPLIT.split(text):
        sent = _CAPS_PREFIX.sub("", raw.strip())
        if 40 <= len(sent) <= 700 and not _is_table(sent):
            out.append(sent)
    return out


def words(text: str) -> list[str]:
    return _WORD.findall(text or "")


def _syllables(word: str) -> int:
    w = word.lower().strip("'")
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    return max(1, len(re.findall(r"[aeiouy]{1,2}", w)))


def fog_index(text: str, sample_chars: int = 60_000) -> float:
    """Gunning Fog = 0.4 x (words per sentence + % of words with 3+ syllables)."""
    sample = (text or "")[:sample_chars]
    sents = sentences(sample)
    ws = words(sample)
    if not sents or len(ws) < 200:
        return np.nan
    complex_words = sum(1 for w in ws if _syllables(w) >= 3 and not w[0].isupper())
    return 0.4 * (len(ws) / len(sents) + 100 * complex_words / len(ws))


# Short lists modelled on Loughran & McDonald (2011); not the full dictionaries.
UNCERTAINTY = {
    "approximately", "approximate", "assume", "assumed", "assumption", "assumptions", "believe", "believes",
    "believed", "could", "contingency", "contingent", "depend", "depends", "dependent", "estimate", "estimated",
    "estimates", "fluctuate", "fluctuates", "fluctuation", "fluctuations", "indefinite", "may", "maybe", "might",
    "nearly", "possible", "possibly", "predict", "probable", "probably", "risk", "risks", "risky", "roughly",
    "seldom", "sometimes", "somewhat", "suggest", "uncertain", "uncertainty", "uncertainties", "unclear",
    "unknown", "unpredictable", "variability", "variable", "volatile", "volatility",
}
HEDGES = {"may", "might", "could", "possibly", "potentially", "approximately", "generally", "substantially",
          "certain", "various", "believe", "anticipate", "expect", "intend", "seek"}


def _density(text: str, vocab: set[str]) -> float:
    ws = [w.lower() for w in words(text)]
    return 100 * sum(w in vocab for w in ws) / len(ws) if ws else np.nan


def _quote(s: str, limit: int = 340) -> str:
    s = s.strip()
    return f"“{s[:limit].rstrip()}…”" if len(s) > limit else f"“{s}”"


def _find(sents: list[str], pattern: str, limit: int = 2, need_number: bool = False) -> list[str]:
    rx = re.compile(pattern, re.I)
    out, seen = [], set()
    for s in sents:
        if rx.search(s) and (not need_number or re.search(r"\d", s)):
            key = s[:80]
            if key not in seen:
                out.append(s)
                seen.add(key)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 1. Numbers vs narrative
# ---------------------------------------------------------------------------

FLAG_TOPICS = {
    "Accruals ratio": r"cash (?:provided|generated|flows?) (?:by|from) operat|operating cash flow|net cash provided",
    "Cash divergence": r"cash (?:provided|generated|flows?) (?:by|from) operat|operating cash flow|net cash provided",
    "Working capital bloat|Receivables": r"receivable|days sales outstanding|collection",
    "Working capital bloat|Inventory": r"inventor",
    "CapEx intensity": r"capital expenditure|capex|purchases? of property|investments? in (?:property|infrastructure)",
    "Stock-based comp": r"stock-based compensation|share-based compensation|equity compensation",
    "Owner earnings": r"capital expenditure|working capital|free cash flow",
}


# An accruals flag asks why cash trailed profit, so a sentence only counts as an explanation when it ties
# operating cash flow to its drivers (working capital, timing, taxes) or compares it with net income.
_CASH = r"(?:operating (?:activities|cash)|cash (?:provided|generated|flows?|from operations))"
_DRIVERS = (r"(?:receivable|inventor|working capital|prepaid|payable|deferred revenue|timing|collection|"
            r"tax(?:es)? paid|payments? (?:for|of) tax|net income|partially offset|offset by|supply agreement)")
ACCRUAL_EXPLAIN = rf"{_CASH}.{{0,220}}{_DRIVERS}|{_DRIVERS}.{{0,220}}{_CASH}"


def _topic_for(f: Flag) -> str | None:
    if f.check in ("Accruals ratio", "Cash divergence"):
        return ACCRUAL_EXPLAIN
    if f.check == "Working capital bloat":
        return FLAG_TOPICS["Working capital bloat|Receivables" if "Receivable" in f.title else
                           "Working capital bloat|Inventory"]
    return FLAG_TOPICS.get(f.check)


HYPO = re.compile(r"\b(?:could|may|might|would|if)\b", re.I)
# Sentences that mention cash flow or working capital without describing what actually happened:
# impairment-model inputs, fair-value estimates, tax boilerplate and cross-references.
_NOISE = re.compile(r"cash flow models?|discounted cash flow|estimated (?:future )?(?:operating )?cash flows|present value|"
                    r"undistributed earnings|indefinitely reinvest|\b(?:refer to|see) notes?\b|"
                    # new accounting rules mention inventory or receivables without saying anything about them
                    r"\bASU\s*\d|accounting standards? update|\bFASB\b|\bIASB\b|\bIFRS\s*\d|"
                    r"(?:new|recently (?:issued|adopted)) accounting (?:standard|pronouncement|guidance)|"
                    r"will require (?:the company|us|entities|companies) to disclose|"
                    # inventory valuation policy ("stated at the lower of cost or net realizable value")
                    r"lower of (?:cost|average cost)|net reali[sz]able value", re.I)


_CHANGE = re.compile(r"\b(?:increas|decreas|grew|grow|rose|rise|fell|fall|declin|higher|lower|build|built|reduc|"
                     r"day(?:s)? (?:sales|inventory)|turnover|levels? of)", re.I)


_CAUSE = re.compile(r"due to|driven by|because|as a result|primarily|reflect|ahead of|in anticipation|attributable",
                    re.I)


def _facts(sents: list[str], pattern: str, limit: int, need_number: bool = False) -> list[str]:
    """Factual, on-topic sentences: no hypotheticals, no model inputs, no cross-references."""
    return [s for s in _find(sents, pattern, limit=limit * 6, need_number=need_number)
            if not HYPO.search(s) and not _NOISE.search(s)][:limit]


def numbers_vs_narrative(m: pd.DataFrame, flags: list[Flag], mdna_sents: list[str], cur: str) -> tuple[list[str], float]:
    last = m.iloc[-1]
    d = fy_label(m.index[-1])
    lines = []
    gap = last["ocf"] - last["net_income"]
    lines.append(
        f"In {d}, operating cash flow was {fmt_money(last['ocf'], cur)} against net income of "
        f"{fmt_money(last['net_income'], cur)}, so cash {'beat' if gap >= 0 else 'lagged'} profit by "
        f"{fmt_money(abs(gap), cur)}."
    )
    if not mdna_sents:  # nothing to check against: don't call management "silent" about a section we never read
        lines.append("Management's discussion wasn't found in this filing, so the flags can't be checked against "
                     "it. Paste it under **Paste sections** to run this part.")
        return lines, 0.0
    cause = r"due to|driven by|primarily|result(?:ed|ing)? (?:from|of)|reflect|because|increase|decrease"
    cash_talk = (_facts(mdna_sents, ACCRUAL_EXPLAIN, limit=1)
                 or [x for x in _facts(mdna_sents, FLAG_TOPICS["Accruals ratio"], limit=6, need_number=True)
                     if re.search(cause, x, re.I)])
    if cash_talk:
        lines.append(f"Management's own explanation of cash flow: {_quote(cash_talk[0])}")
    else:
        lines.append("No sentence in the MD&A sections read explains operating cash flow with figures. Check the "
                     "liquidity section of the filing before treating that as a gap.")

    concerns = [f for f in flags if f.level in ("red", "amber")]
    covered = 0.0
    for f in concerns:
        topic = _topic_for(f)
        if not topic:
            continue
        hits = [h for h in _find(mdna_sents, topic, limit=12) if not _NOISE.search(h)]
        factual = [h for h in hits if not HYPO.search(h)]
        if f.check == "Owner earnings":  # needs actual figures, not a passing mention of working capital
            factual = [h for h in factual if re.search(r"\d", h)]
        # A build-up is only explained by a sentence about what changed, not a valuation policy that names the item
        # (a change, plus a figure or a stated cause: "rose 40%", "increased due to..." -- not "we reduce the carrying
        # value when...", which is policy)
        explained = factual if f.check != "Working capital bloat" else [
            h for h in factual if _CHANGE.search(h) and (re.search(r"\d", h) or _CAUSE.search(h))]
        explained.sort(key=lambda h: not re.search(r"\d", h))
        if explained:
            covered += 1
            lines.append(f"Flag “{f.title}”: MD&A does address it. {_quote(explained[0], 260)}")
        elif factual:
            covered += 0.5
            item = "receivables" if "Receivable" in f.title else "inventory"
            lines.append(f"Flag “{f.title}”: MD&A mentions {item} but doesn't explain the build-up. "
                         f"{_quote(factual[0], 220)}")
        elif hits:
            covered += 0.5
            lines.append(f"Flag “{f.title}”: MD&A only mentions it as a hypothetical risk, not as something that "
                         f"happened. {_quote(hits[0], 220)}")
        else:
            lines.append(f"Flag “{f.title}”: **MD&A is silent on it.** The numbers raise the issue and "
                         "management doesn't discuss it.")
    coverage = covered / len(concerns) if concerns else 1.0
    if not concerns:
        lines.append("No accounting flags fired, so there was nothing for management to explain away.")
    return lines, coverage


# ---------------------------------------------------------------------------
# 2. Hidden accounting & footnote risks
# ---------------------------------------------------------------------------

RISK_PATTERNS = [
    ("Non-GAAP measures", r"non-gaap|adjusted (?:ebitda|earnings|operating income|net income|eps|free cash flow)", False),
    ("Purchase obligations and commitments", r"(?:purchase obligations?|unconditional purchase|purchase commitments?).*\$\s?[\d.,]+|\$\s?[\d.,]+.*(?:purchase obligations?|purchase commitments?)", False),
    ("Lease obligations", r"(?:operating|finance) lease (?:liabilities|obligations|commitments).*\$\s?[\d.,]+|\$\s?[\d.,]+.*(?:operating|finance) lease (?:liabilities|obligations)", False),
    ("Customer concentration",
     r"(?:customer|customers|distributor|distributors|reseller|resellers|client|clients)\b.{0,80}?"
     r"(?:accounted|represented|comprised)\s+(?:for\s+)?(?:approximately\s+)?\d", True),
    ("Supplier dependence",
     r"(?:single|sole|limited number of)[- ](?:source|supplier|suppliers|manufacturers?|foundr)|"
     r"depend\w* (?:up)?on (?:a limited number of |third[- ]party )?(?:suppliers|manufacturers|contract manufacturers|foundr)", False),
    ("Geographic concentration",
     r"(?:U\.S\.|United States|China|international|Canadian|countr\w+|region\w*|operations)\b.{0,80}?"
     r"\d+(?:\.\d+)?\s?%.{0,30}of (?:our )?(?:total |net |consolidated )?(?:revenue|sales|net sales)", True),
    ("Off-balance-sheet arrangements", r"off-balance[ -]sheet", False),
    ("Material weakness in controls",
     r"(?:identified|disclosed|remediat\w*|have|has|had)\s+(?:a|two|three|certain|the|these)?\s*material weakness|"
     r"material weakness(?:es)?\s+(?:was|were|has been|have been)\s+identified", False),
    ("Impairments and restructuring", r"impairment (?:charge|of goodwill|loss)|goodwill impairment|restructuring charge", True),
    ("Legal and tax contingencies",
     r"(?:litigation|lawsuit|class action|legal proceedings|loss contingenc|tax (?:dispute|assessment)|notice of deficiency|"
     r"internal revenue service|antitrust).{0,160}\$\s?[\d.,]+", True),
]
_BOILERPLATE = re.compile(r"risk that a material weakness|no material weakness|not identified any|a material weakness is a "
                          r"deficiency|could result in a material weakness|if we (?:fail|identify)", re.I)


def hidden_risks(sents: list[str]) -> list[str]:
    lines = []
    for name, pat, need_num in RISK_PATTERNS:
        pool = [x for x in sents if not re.search(r"\b(?:refer to|see) Notes?\b", x, re.I)]
        if name == "Material weakness in controls":
            pool = [x for x in pool if not _BOILERPLATE.search(x)]
        hits = _find(pool, pat, limit=1, need_number=need_num)
        if not hits:
            continue
        s = hits[0]
        if name == "Off-balance-sheet arrangements" and re.search(r"\b(?:no|not have any|do not)\b", s, re.I):
            lines.append(f"**{name}:** the filing says there are none. {_quote(s, 220)}")
        else:
            lines.append(f"**{name}:** {_quote(s)}")
    if not lines:
        lines.append("No non-GAAP measures, large commitments, concentration disclosures or control weaknesses "
                     "were found in the sections read.")
    return lines


# ---------------------------------------------------------------------------
# 3. Moat & pricing power
# ---------------------------------------------------------------------------

POWER = (r"(?:we|our) (?:raised|increased|implemented|took) (?:our )?(?:prices|pricing|price increases)|"
         r"higher (?:average )?(?:selling )?prices|higher pricing|pricing power|favorable pricing|pricing initiatives|"
         r"price/mix|price, product and (?:geographic )?mix|(?:membership|subscription) fee increase|"
         r"increase in (?:the )?(?:membership|annual|subscription) fees?|renewal rates? (?:was|were|of|remained)|"
         r"retention rates? (?:was|were|of|remained)|net revenue retention|switching costs?|brand loyalty|"
         r"recurring revenue|average selling prices? (?:increased|rose|grew)")
PRESSURE = (r"intense competition|highly competitive|significant competition|pricing pressure|price competition|"
            r"competitive pressure|commoditi|lower prices|reduce (?:our )?prices|price reductions?|margin pressure")


def moat(m: pd.DataFrame, all_sents: list[str], risk_sents: list[str]) -> tuple[list[str], str]:
    lines = []
    gm = m["gross_margin"].dropna() if "gross_margin" in m else pd.Series(dtype=float)
    gm_trend = np.nan
    if len(gm) >= 2:
        gm_trend = gm.iloc[-1] - gm.iloc[0]
        lines.append(
            f"Gross margin went from {fmt_pct(gm.iloc[0])} in {fy_label(gm.index[0])} to {fmt_pct(gm.iloc[-1])} in "
            f"{fy_label(gm.index[-1])} ({gm_trend * 100:+.1f} pts). "
            + ("Holding or widening margins while growing is the clearest sign of pricing power."
               if gm_trend >= -0.01 else "Shrinking margins suggest the company is absorbing cost or price pressure.")
        )
    neg = re.compile(r"adverse|declin|lower|decrease|negativ|exclud|calculation|defined as|trailing|may not|could|"
                     r"might|if we|unable|fail|loss of|risk|competitor", re.I)
    cands = [x for x in all_sents if re.search(POWER, x, re.I) and not neg.search(x)]
    cands.sort(key=lambda x: not re.search(r"\d", x))  # sentences with numbers first, order otherwise kept
    power, seen = [], set()
    for x in cands:
        if x[:80] not in seen:
            power.append(x)
            seen.add(x[:80])
        if len(power) == 3:
            break
    pressure = _find(risk_sents or all_sents, PRESSURE, limit=2)
    for s in power:
        lines.append(f"Evidence for: {_quote(s, 280)}")
    for s in pressure:
        lines.append(f"Evidence against: {_quote(s, 280)}")

    pos, neg = len(power), len(pressure)
    pts, why = 0.0, []
    if not np.isnan(gm_trend):
        t = 3 if gm_trend >= 0.05 else 2 if gm_trend >= 0.02 else 1 if gm_trend >= -0.01 else -1 if gm_trend < -0.03 else 0
        pts += t
        why.append(f"margin trend {t:+g}")
        if gm.iloc[-1] >= 0.40:
            pts += 1
            why.append("40%+ gross margin +1")
    renewals = [float(x) for x in re.findall(r"(?:renewal|retention) rates? (?:was|were|of|remained)[^.%]{0,40}?(\d{2}(?:\.\d)?)%",
                                             " ".join(all_sents), re.I)]
    if renewals and max(renewals) >= 85:
        pts += 1.5
        why.append(f"{max(renewals):g}% renewal/retention rate +1.5")
    pts += min(pos, 3)
    why.append(f"pricing evidence +{min(pos, 3)}")
    if neg:
        pts -= 0.5 * min(neg, 2)
        why.append(f"competitive pressure −{0.5 * min(neg, 2):g}")
    v = "Wide" if pts >= 3.5 else "Narrow" if pts >= 2 else "None" if pts <= 0 and (np.isnan(gm_trend) or gm_trend < -0.03) else "Unclear"
    reason = f"{pts:g} points ({', '.join(why)}); 3.5+ is wide, 2+ is narrow"
    lines.append(f"**Verdict: {v}.** Based on {reason}.")
    return lines, v


# ---------------------------------------------------------------------------
# 4. Management candor score
# ---------------------------------------------------------------------------

def candor(mdna: str, mdna_sents: list[str], coverage: float) -> tuple[float, list[str]]:
    fog = fog_index(mdna)
    unc = _density(mdna, UNCERTAINTY)
    n_words = max(len(words(mdna)), 1)
    nongaap = len(re.findall(r"non-gaap|\badjusted (?:ebitda|earnings|operating|net|eps)", mdna, re.I))
    nongaap_rate = nongaap / n_words * 10_000

    def band(v, cuts, scores):
        if np.isnan(v):
            return 1.5
        for c, sc in zip(cuts, scores):
            if v <= c:
                return sc
        return scores[-1]

    s_read = band(fog, [18, 20, 22, 24], [2.5, 2.0, 1.5, 1.0, 0.5])
    s_unc = band(unc, [1.0, 1.4, 1.8, 2.4], [2.5, 2.0, 1.5, 1.0, 0.5])
    s_cov = 2.5 * coverage
    s_ng = band(nongaap_rate, [0.5, 3, 8], [2.5, 2.0, 1.5, 1.0])
    score = round(s_read + s_unc + s_cov + s_ng, 1)

    lines = [
        f"**Score: {score}/10**",
        "",
        "| Component | Measure | Points |",
        "|---|---|---:|",
        f"| Readability (Fog index; plain English ≈ 12, typical 10-K ≈ 19–21) | "
        f"{'n/a' if np.isnan(fog) else f'{fog:.1f}'} | {s_read:.1f} / 2.5 |",
        f"| Uncertainty words per 100 words | {'n/a' if np.isnan(unc) else f'{unc:.2f}'} | {s_unc:.1f} / 2.5 |",
        f"| Red/amber flags that MD&A actually discusses | {coverage:.0%} | {s_cov:.1f} / 2.5 |",
        f"| Non-GAAP mentions per 10,000 words | {nongaap_rate:.1f} | {s_ng:.1f} / 2.5 |",
        "",
    ]
    concrete = [s for s in mdna_sents if re.search(r"\$\s?[\d.,]+|\d+(?:\.\d+)?%", s)
                and re.search(r"increase|decrease|due to|driven by|primarily|because", s, re.I)]
    if concrete:
        best = max(concrete[:200], key=lambda s: len(re.findall(r"\d", s)) - 3 * _hedge_count(s))
        lines += [f"**Most candid line** (specific numbers and a stated cause): {_quote(best)}", ""]
    hedgy = sorted(mdna_sents[:400], key=_hedge_count, reverse=True)
    if hedgy and _hedge_count(hedgy[0]) >= 3:
        lines += [f"**Most hedged line** ({_hedge_count(hedgy[0])} hedge words): {_quote(hedgy[0])}", ""]
    return score, lines


def _hedge_count(s: str) -> int:
    return sum(w.lower() in HEDGES for w in words(s))


# ---------------------------------------------------------------------------
# Assemble the memo
# ---------------------------------------------------------------------------

def analyze(company: str, ticker: str, m: pd.DataFrame, flags: list[Flag], sections: dict[str, str],
            filing_note: str, cur: str = "$", form: str = "10-K") -> str:
    mdna = sections.get("mdna", "") or ""
    risk = sections.get("risk_factors", "") or ""
    notes = sections.get("footnotes", "") or ""
    mdna_sents, risk_sents = sentences(mdna), sentences(risk)
    all_sents = mdna_sents + sentences(notes.replace("[...]", ". ")) + risk_sents

    nvn, coverage = numbers_vs_narrative(m, flags, mdna_sents, cur)
    risks = hidden_risks(all_sents)
    moat_lines, moat_v = moat(m, mdna_sents + risk_sents, risk_sents)
    score, candor_lines = candor(mdna, mdna_sents, coverage) if mdna else (np.nan, [
        f"**Score: n/a.** {'Item 5 (operating and financial review)' if form == '20-F' else 'Item 7 (MD&A)'} "
        "wasn't found, so there's nothing to grade. Paste it under Paste sections."])

    n_red = sum(f.level == "red" for f in flags)
    n_amber = sum(f.level == "amber" for f in flags)
    shown = " and ".join(p for p in (f"{n_red} red flag{'s' if n_red != 1 else ''}" if n_red else "",
                                     f"{n_amber} amber warning{'s' if n_amber != 1 else ''}" if n_amber else "") if p)
    silent = sum(1 for line in nvn if "MD&A is silent" in line)
    total = n_red + n_amber
    skipped = ("" if not silent else
               ", and MD&A doesn't discuss it" if total == 1 else
               ", and MD&A doesn't discuss any of them" if silent >= total else
               f", and MD&A skips {silent} of them")
    bottom = (
        f"**Bottom line.** {company}'s numbers show {shown or 'no red or amber flags'}{skipped}. "
        f"Moat verdict from the filing: **{moat_v}**"
        f"{'' if np.isnan(score) else f', and disclosure quality scores **{score}/10**'}. "
        f"Every quote below is copied from the {form}, so check the full context before relying on it."
    )
    out = [
        bottom, "",
        "## 1. Numbers vs. Narrative", *[f"- {x}" for x in nvn], "",
        "## 2. Hidden Accounting & Footnote Risks", *[f"- {x}" for x in risks], "",
        "## 3. Moat & Pricing Power Verdict", *[f"- {x}" for x in moat_lines], "",
        "## 4. Management Candor Score", *candor_lines, "",
        f"_Free rule-based analysis of {filing_note}. No AI was used; scores are transparent heuristics "
        "(Fog index per Li 2008; uncertainty words modelled on Loughran & McDonald 2011)._",
    ]
    return "\n".join(out)
