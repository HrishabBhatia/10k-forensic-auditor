"""One-page PDF summary of an audit: the verdict and score, the red flags, the key numbers and the classic forensic
scores, on a single A4 page someone can print, keep or send before buying a stock. Built with fpdf2 and the app's
own Inter fonts; it's only generated when someone asks for it, so reports don't get slower."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from fpdf import FPDF

_FILE_MTIME = os.path.getmtime(__file__)
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")

C = {"green": (15, 159, 110), "amber": (217, 119, 6), "red": (220, 53, 69), "gray": (91, 107, 127),
     "blue": (14, 102, 240), "ink": (15, 23, 42), "soft": (51, 65, 85), "muted": (91, 107, 127),
     "line": (227, 232, 239), "navy": (10, 17, 32), "bg": (244, 246, 250), "white": (255, 255, 255)}
LEVEL_WORD = {"red": "Red flag", "amber": "Watch", "green": "Pass"}


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip(" ,;:.") + "…"


class _Page(FPDF):
    def __init__(self):
        super().__init__(format="A4", unit="mm")
        self.set_auto_page_break(False)
        self.set_margins(16, 14, 16)
        # TrueType copies of the app's Inter fonts (PDF viewers expect TrueType outlines in an embedded font)
        for style, f in (("", "Inter-Regular.ttf"), ("B", "Inter-SemiBold.ttf")):
            self.add_font("Inter", style, os.path.join(FONT_DIR, f))
        self.add_font("InterX", "", os.path.join(FONT_DIR, "Inter-ExtraBold.ttf"))

    def ink(self, key: str):
        self.set_text_color(*C[key])

    def kicker(self, y: float, text: str) -> float:
        self.set_xy(16, y)
        self.set_font("Inter", "B", 8)
        self.ink("blue")
        self.cell(0, 4, text.upper(), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(*C["line"])
        self.line(16, y + 5.2, 194, y + 5.2)
        return y + 7.5


def _short(v: float, cur: str) -> str:
    a = abs(v)
    t = (f"{a / 1e12:.1f}T" if a >= 1e12 else f"{a / 1e9:.1f}B" if a >= 1e9 else f"{a / 1e6:.0f}M" if a >= 1e6
         else f"{a:,.0f}")
    return ("-" if v < 0 else "") + cur + t


def _bars(pdf: "_Page", kicker_y: float, bars: list, w: float, cur: str) -> None:
    """Net income (dark) beside owner earnings (blue) for each year, on one scale, with a zero line."""
    y = pdf.kicker(kicker_y, "Reported profit against owner cash, by year")
    H, x0, cw = 16.0, 16.0, w * 0.64
    hi = max([max(b[1], b[2], 0) for b in bars] + [0])
    lo = max([max(-b[1], -b[2], 0) for b in bars] + [0])
    span = (hi + lo) or 1.0
    zero = y + 3 + H * hi / span
    gw = cw / len(bars)
    bw = min(gw * 0.3, 9)
    pdf.set_draw_color(*C["line"])
    pdf.line(x0, zero, x0 + cw, zero)
    for i, (lab, ni, oe) in enumerate(bars):
        gx = x0 + i * gw + (gw - 2 * bw - 1.2) / 2
        for j, (v, col) in enumerate(((ni, "navy"), (oe, "blue"))):
            h = abs(v) / span * H
            pdf.set_fill_color(*C[col])
            pdf.rect(gx + j * (bw + 1.2), zero - h if v >= 0 else zero, bw, max(h, 0.3), "F")
        pdf.set_xy(x0 + i * gw, y + 3 + H + 1.2)
        pdf.set_font("Inter", "", 7.2)
        pdf.ink("muted")
        pdf.cell(gw, 3.5, str(lab), align="C")
    # legend and the latest pair, to the right of the chart
    lx = x0 + cw + 8
    for k, (name, col) in enumerate((("Net income (reported profit)", "navy"), ("Owner earnings (cash)", "blue"))):
        pdf.set_fill_color(*C[col])
        pdf.rect(lx, y + 4 + k * 6, 3, 3, "F")
        pdf.set_xy(lx + 5, y + 3.3 + k * 6)
        pdf.set_font("Inter", "", 7.8)
        pdf.ink("soft")
        pdf.cell(w - cw - 14, 4.4, name)
    lab, ni, oe = bars[-1]
    pdf.set_xy(lx, y + 15)
    pdf.set_font("Inter", "", 7.6)
    pdf.ink("muted")
    pdf.multi_cell(w - cw - 10, 3.6, f"{lab}: profit {_short(ni, cur)}, owner earnings {_short(oe, cur)}. Blue bars "
                   "as tall as the dark ones mean the profit is backed by cash.", align="L")
    pdf.set_y(max(pdf.get_y(), y + 3 + H + 4.5))


def one_pager(d: dict) -> bytes:
    """d: company, ticker, years, currency, source, url, price, mcap, sector, rank, score (or None), band,
    score_label, level, head, sub, checks ('5 of 7'), data_check, flags [(level, title, detail)],
    numbers [(label, value)], classic [(label, value, note)], ttm (str or None)."""
    pdf = _Page()
    pdf.add_page()
    w = 178

    # Header band
    pdf.set_fill_color(*C["navy"])
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_xy(16, 8)
    pdf.set_font("Inter", "B", 8)
    pdf.set_text_color(147, 197, 253)
    pdf.cell(0, 4, "10-K FORENSIC AUDITOR  ·  ONE-PAGE SUMMARY", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    name = str(d.get("company") or d.get("ticker") or "Company")
    size = 19 if len(name) <= 30 else 15 if len(name) <= 42 else 12.5
    pdf.set_font("InterX", "", size)
    pdf.ink("white")
    while pdf.get_string_width(name) > 146 and len(name) > 8:  # long names shrink, then get clipped
        name = name[:-2].rstrip() + "…" if not name.endswith("…") else name[:-2].rstrip() + "…"
    pdf.cell(150, 10, name)
    pdf.set_font("InterX", "", 19)
    pdf.set_text_color(147, 197, 253)
    pdf.cell(28, 10, str(d.get("ticker") or ""), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    pdf.set_font("Inter", "", 8.5)
    pdf.set_text_color(203, 213, 225)
    meta = " · ".join(x for x in (d.get("sector"), d.get("years"), d.get("currency"),
                                  f"Data: {d['source']}" if d.get("source") else None) if x)
    pdf.cell(0, 5, _clip(meta, 120))

    # Verdict block
    y = 40
    lvl = d.get("level") or "gray"
    pdf.set_fill_color(*C["bg"])
    pdf.set_draw_color(*C["line"])
    pdf.rect(16, y, w, 34, "DF")
    pdf.set_fill_color(*C.get(lvl, C["gray"]))
    pdf.rect(16, y, 2.2, 34, "F")
    pdf.set_xy(22, y + 4)
    if d.get("score") is not None:
        pdf.set_font("InterX", "", 30)
        pdf.set_text_color(*C.get(lvl, C["gray"]))
        pdf.cell(30, 13, f"{d['score']:.1f}")
        pdf.set_xy(22, y + 18)
        pdf.set_font("Inter", "B", 8)
        pdf.ink("muted")
        pdf.cell(30, 4, "OUT OF 10")
        pdf.set_xy(22, y + 23)
        pdf.set_font("Inter", "", 8)
        pdf.cell(30, 4, _clip(d.get("score_label") or d.get("band") or "", 22))
        tx = 56
    else:
        tx = 22
    pdf.set_xy(tx, y + 4)
    pdf.set_font("InterX", "", 13)
    pdf.ink("ink")
    pdf.cell(194 - tx - 4, 7, _clip(d.get("head") or "", 60), new_x="LMARGIN", new_y="NEXT")
    pdf.set_xy(tx, y + 12)
    pdf.set_font("Inter", "", 8.8)
    pdf.ink("soft")
    pdf.multi_cell(194 - tx - 4, 4.3, _clip(d.get("sub") or "", 330), align="L")
    pdf.set_xy(tx, y + 27.5)
    pdf.set_font("Inter", "B", 8)
    pdf.ink("muted")
    pdf.cell(194 - tx - 4, 4, _clip(" · ".join(x for x in (d.get("checks"), d.get("rank")) if x), 110))

    # Price strip
    y = 78
    facts = [(k, v) for k, v in (("Share price", d.get("price")), ("Market cap", d.get("mcap")),
                                 ("Data check", d.get("data_check"))) if v]
    if facts:
        widths = [36 if k != "Data check" else 0 for k, _ in facts]
        rest = w - sum(widths)
        widths = [x or rest for x in widths]
        x = 16
        for (k, v), cw in zip(facts, widths):
            pdf.set_xy(x, y)
            pdf.set_font("Inter", "B", 7.5)
            pdf.ink("muted")
            pdf.cell(cw, 4, k.upper())
            pdf.set_xy(x, y + 4.4 if k != "Data check" else y + 5)
            pdf.set_font("Inter", "B", 10.5 if k != "Data check" else 8.4)
            pdf.ink("ink")
            if k == "Data check":  # a sentence: wrap it over two lines at most
                pdf.multi_cell(cw - 2, 3.8, _clip(v, 120), align="L")
            else:
                pdf.cell(cw - 2, 6, _clip(v, 22))
            x += cw
        y += 15

    # Flags
    fin = d.get("financial")
    if fin:  # a bank, REIT or insurer is judged on its own checks; show every one, passes included
        y = pdf.kicker(y, f"{fin} checks")
        flags = [f for f in (d.get("flags") or []) if f[0] in ("red", "amber", "green")][:7]
    else:
        y = pdf.kicker(y, "Accounting checks: the red flags and warnings")
        flags = [f for f in (d.get("flags") or []) if f[0] in ("red", "amber")][:6]
    if not flags:
        pdf.set_xy(16, y)
        pdf.set_font("Inter", "", 9)
        pdf.ink("soft")
        pdf.cell(w, 5, "No red flags or warnings in the accounting checks.", new_x="LMARGIN", new_y="NEXT")
        y += 7
    for lvl_f, title, detail in flags:
        pdf.set_fill_color(*C[lvl_f])
        pdf.ellipse(17, y + 1.3, 2.4, 2.4, "F")
        pdf.set_xy(21, y)
        pdf.set_font("Inter", "B", 9)
        pdf.ink("ink")
        label = f"{LEVEL_WORD[lvl_f]}: {title}"
        pdf.cell(w - 5, 5, _clip(label, 82), new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(21)
        pdf.set_font("Inter", "", 8.2)
        pdf.ink("soft")
        pdf.multi_cell(w - 5, 3.9, _clip(detail, 230), align="L")
        y = pdf.get_y() + 1.6
        if y > 190:
            break

    # Key numbers, two columns
    y = pdf.kicker(y + 1, "Key numbers")
    nums = (d.get("numbers") or [])[:14]
    half = (len(nums) + 1) // 2
    for col, chunk in enumerate((nums[:half], nums[half:])):
        yy = y
        for label, value in chunk:
            x = 16 + col * (w / 2 + 2)
            pdf.set_xy(x, yy)
            pdf.set_font("Inter", "", 8.6)
            pdf.ink("soft")
            pdf.cell(w / 2 - 30, 5.2, _clip(label, 44))
            pdf.set_font("Inter", "B", 8.6)
            pdf.ink("ink")
            pdf.cell(26, 5.2, _clip(value, 18), align="R")
            pdf.set_draw_color(*C["line"])
            pdf.line(x, yy + 5.6, x + w / 2 - 4, yy + 5.6)
            yy += 6.1
    y = y + 6.1 * half + 2
    if d.get("ttm"):
        pdf.set_xy(16, y)
        pdf.set_font("Inter", "", 8.2)
        pdf.ink("muted")
        pdf.multi_cell(w, 4, _clip(str(d.get("ttm") or ""), 240), align="L")
        y = pdf.get_y() + 1
    yoy = d.get("yoy") or {}
    if yoy.get("items"):
        pdf.set_xy(16, y)
        pdf.set_font("Inter", "", 8.2)
        pdf.ink("muted")
        pdf.multi_cell(w, 4, _clip(f"{yoy.get('label')}: " + ", ".join(f"{n} {t}" for n, t, _ in yoy["items"])
                                   + ".", 260), align="L")
        y = pdf.get_y() + 1

    # Profit against owner cash, year by year: the whole idea of the score in one small picture
    bars = [b for b in (d.get("bars") or []) if b[1] is not None and b[2] is not None][-6:]
    if len(bars) >= 2 and y + 33 < 222:
        _bars(pdf, kicker_y=y + 2, bars=bars, w=w, cur=str(d.get("cur_sym") or "$"))
        y = pdf.get_y() + 1

    # Classic scores
    classic = [c for c in (d.get("classic") or []) if c[1]]
    if classic and y < 250:
        y = pdf.kicker(y + 1, "Second opinion: classic forensic scores")
        cw = w / len(classic)
        for i, (label, value, note) in enumerate(classic):
            pdf.set_xy(16 + i * cw, y)
            pdf.set_font("Inter", "B", 7.5)
            pdf.ink("muted")
            pdf.cell(cw - 3, 4, label.upper())
            pdf.set_xy(16 + i * cw, y + 4)
            pdf.set_font("InterX", "", 13)
            pdf.ink("ink")
            pdf.cell(cw - 3, 7, value)
            pdf.set_xy(16 + i * cw, y + 11)
            pdf.set_font("Inter", "", 7.8)
            pdf.ink("soft")
            pdf.multi_cell(cw - 4, 3.6, _clip(note, 90), align="L")

    # How to read it, for someone holding the printout without the site (left out when it wouldn't fit above the
    # footer: a crowded page keeps its flags and numbers instead)
    if fin:
        how = (f"Owner earnings and the cash-flow checks don't describe a {fin.lower()}: its operating cash flow "
               "swings with deposits, loans and investments, not with how well it runs. "
               + ("So this one is scored out of 10 on its own lines instead: returns, capital, costs, credit losses "
                  "and funding for a bank; dividend cover and FFO for a REIT; underwriting for an insurer. 8 or more "
                  "is strong, 6 to 8 solid, 4 to 6 mixed, under 4 weak. " if d.get("score") is not None else
                  "There isn't a fair score for this kind of company from public filings, so read the checks above "
                  "line by line. ") + "A weak line is a question to ask, not proof of trouble.")
    else:
        how = ("The score (out of 10, the same scale for every company) asks one question: is reported profit backed "
               "by real cash? 8 or more is strong, 6 to 8 solid, 4 to 6 mixed, under 4 weak. Owner earnings is "
               "Buffett's measure of the cash a business could hand its owners: operating cash flow minus the "
               "spending needed to keep it running and the stock it pays staff with. A red flag is a pattern that "
               "often comes before trouble, not proof of it. A strong score doesn't mean the stock is cheap: compare "
               "the owner-earnings yield with what a Treasury bond pays.")
    y = max(pdf.get_y() + 6, 236)
    pdf.set_font("Inter", "", 7.8)
    n_lines = len(pdf.multi_cell(w, 3.7, how, align="L", dry_run=True, output="LINES"))
    if y + 7.5 + n_lines * 3.7 <= 277:
        y = pdf.kicker(y, "How to read this")
        pdf.set_xy(16, y)
        pdf.set_font("Inter", "", 7.8)
        pdf.ink("soft")
        pdf.multi_cell(w, 3.7, how, align="L")

    # Footer
    pdf.set_draw_color(*C["line"])
    pdf.line(16, 279, 194, 279)
    pdf.set_xy(16, 281)
    pdf.set_font("Inter", "", 7.4)
    pdf.ink("muted")
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    pdf.cell(w * 0.62, 4, _clip(f"Full audit: {d.get('url', '')}", 90))
    pdf.cell(w * 0.38, 4, f"Generated {stamp}", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    pdf.cell(w, 4, "From public filings (SEC EDGAR) and Yahoo Finance prices. Research, not investment advice.")
    return bytes(pdf.output())


def _footer(pdf: "_Page", w: float, url: str) -> None:
    pdf.set_draw_color(*C["line"])
    pdf.line(16, 279, 194, 279)
    pdf.set_xy(16, 281)
    pdf.set_font("Inter", "", 7.4)
    pdf.ink("muted")
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    pdf.cell(w * 0.62, 4, _clip(url, 90))
    pdf.cell(w * 0.38, 4, f"Generated {stamp}", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    pdf.cell(w, 4, "From public filings (SEC EDGAR) and Yahoo Finance prices. Research, not investment advice.")


def _fit(pdf: "_Page", text: str, width: float) -> str:
    """Clip text to what fits in `width` mm at the current font, with an ellipsis."""
    t = " ".join(str(text or "").split())
    if pdf.get_string_width(t) <= width:
        return t
    while t and pdf.get_string_width(t + "…") > width:
        t = t[:-1]
    return t.rstrip(" ,;:.") + "…"


def portfolio_pager(d: dict) -> bytes:
    """A portfolio check on one A4 page. d: n, lead (plain sentence), weighted (bool), url, rows [{ticker, name,
    weight, score, band, level, head, issue, cash, flags, error}], mix [(sector, share 0-1)], alts [(holding,
    its score, [(ticker, score)])]."""
    pdf = _Page()
    pdf.add_page()
    w = 178
    pdf.set_fill_color(*C["navy"])
    pdf.rect(0, 0, 210, 30, "F")
    pdf.set_xy(16, 8)
    pdf.set_font("Inter", "B", 8)
    pdf.set_text_color(147, 197, 253)
    pdf.cell(0, 4, "10-K FORENSIC AUDITOR  ·  PORTFOLIO CHECK", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(16)
    pdf.set_font("InterX", "", 18)
    pdf.ink("white")
    n = int(d.get("n") or len(d.get("rows") or []))
    pdf.cell(w, 10, f"Your portfolio: {n} {'company' if n == 1 else 'companies'}", new_x="LMARGIN", new_y="NEXT")

    y = 35
    if d.get("lead"):
        pdf.set_xy(16, y)
        pdf.set_font("Inter", "", 9.2)
        pdf.ink("soft")
        pdf.multi_cell(w, 4.6, _clip(d["lead"], 420), align="L")
        y = pdf.get_y() + 3

    # The table, weakest first
    y = pdf.kicker(y, "Each holding, weakest first")
    weighted = bool(d.get("weighted"))
    cols = [("#", 6, "R"), ("Ticker", 15, "L"), ("Company", 38 if weighted else 44, "L")]
    if weighted:
        cols.append(("Weight", 13, "R"))
    cols += [("Score", 12, "R"), ("Verdict", 34, "L"), ("Biggest issue", 0, "L"), ("Cash", 12, "R"),
             ("Red/amb", 13, "R")]
    fixed = sum(c[1] for c in cols)
    cols = [(h, cw or (w - fixed), a) for h, cw, a in cols]
    pdf.set_xy(16, y)
    pdf.set_font("Inter", "B", 7.2)
    pdf.ink("muted")
    for h, cw, a in cols:
        pdf.cell(cw, 5, h.upper(), align=a)
    y += 6
    rows = (d.get("rows") or [])[:15]
    rh = 6.6 if len(rows) <= 10 else 5.6
    for i, r in enumerate(rows, 1):
        pdf.set_draw_color(*C["line"])
        pdf.line(16, y - 0.6, 16 + w, y - 0.6)
        pdf.set_xy(16, y)
        lvl = r.get("level") or "gray"
        cells = [str(i), str(r.get("ticker") or ""), r.get("name") or ""]
        if weighted:
            cells.append(f"{r['weight']:.1f}%" if r.get("weight") is not None else "–")
        if r.get("error"):
            for (h, cw, a), v in zip(cols[:len(cells)], cells):
                pdf.set_font("Inter", "B" if h == "Ticker" else "", 7.8)
                pdf.ink("ink")
                pdf.cell(cw, rh, _fit(pdf, v, cw - 1.6), align=a)
            pdf.set_font("Inter", "", 7.6)
            pdf.ink("muted")
            pdf.cell(w - sum(c[1] for c in cols[:len(cells)]), rh, _clip(r["error"], 80))
            y += rh
            continue
        sc = r.get("score")
        cells += [f"{sc:.1f}" if sc is not None else "–", r.get("head") or "", r.get("issue") or "None found",
                  f"{r['cash']:.0%}" if r.get("cash") is not None else "–", str(r.get("flags") or "–")]
        for (h, cw, a), v in zip(cols, cells):
            if h == "Score":
                pdf.set_font("Inter", "B", 8)
                pdf.set_text_color(*C.get(lvl, C["gray"]))
            elif h == "Ticker":
                pdf.set_font("Inter", "B", 7.8)
                pdf.ink("ink")
            else:
                pdf.set_font("Inter", "", 7.6)
                pdf.ink("soft" if h != "#" else "muted")
            pdf.cell(cw, rh, _fit(pdf, v, cw - 1.6), align=a)
        y += rh
    y += 3

    # Sector mix as one bar
    mix = [(k, v) for k, v in (d.get("mix") or []) if v > 0]
    if mix and y < 230:
        y = pdf.kicker(y, "Sector mix " + ("by amount held" if weighted else "by number of holdings"))
        shades = [(14, 102, 240), (90, 162, 255), (10, 17, 32), (124, 141, 166), (169, 200, 255), (51, 65, 85),
                  (203, 213, 225), (30, 58, 138), (148, 163, 184), (96, 165, 250), (71, 85, 105)]
        x = 16.0
        for i, (k, v) in enumerate(mix):
            pdf.set_fill_color(*shades[i % len(shades)])
            pdf.rect(x, y, w * v, 3.2, "F")
            x += w * v
        x, yl = 16.0, y + 5.4
        pdf.set_font("Inter", "", 7.8)
        pdf.ink("soft")
        for i, (k, v) in enumerate(mix):
            lab = f"{k} {v:.0%}"
            lw = pdf.get_string_width(lab) + 9
            if x + lw > 16 + w:
                x, yl = 16.0, yl + 4.6
            pdf.set_fill_color(*shades[i % len(shades)])
            pdf.rect(x, yl + 0.7, 2.6, 2.6, "F")
            pdf.set_xy(x + 3.6, yl)
            pdf.cell(lw - 3.6, 4, lab)
            x += lw
        y = yl + 7

    # Stronger names in the same sector, to compare against
    alts = d.get("alts") or []
    if alts and y < 240:
        y = pdf.kicker(y, "Cleaner accounting in the same sector, to compare against")
        pdf.set_font("Inter", "", 7.8)
        for hold, hs, lst in alts[:5]:
            if y > 262:
                break
            pdf.set_xy(16, y)
            pdf.ink("ink")
            pdf.set_font("Inter", "B", 7.8)
            pdf.cell(34, 4.6, f"{hold} ({hs:.1f})")
            pdf.set_font("Inter", "", 7.8)
            pdf.ink("soft")
            pdf.cell(w - 34, 4.6, _clip("  ·  ".join(f"{t} {s:.1f}" for t, s in lst), 110))
            y += 5
        y += 1

    # How to read it
    how = ("Score out of 10, the same scale for every company: is reported profit backed by real cash? 8 or more is "
           "strong, 6 to 8 solid, 4 to 6 mixed, under 4 weak. Cash is owner earnings as a share of net income over the "
           "years checked. Banks, REITs and insurers are scored on their own lines. A red flag is a pattern that often "
           "comes before trouble, not proof of it, and a high score doesn't make a stock cheap.")
    yh = y + 3
    pdf.set_font("Inter", "", 7.6)
    n_lines = len(pdf.multi_cell(w, 3.6, how, align="L", dry_run=True, output="LINES"))
    if yh + 7.5 + n_lines * 3.6 <= 277:
        yh = pdf.kicker(yh, "How to read this")
        pdf.set_xy(16, yh)
        pdf.set_font("Inter", "", 7.6)
        pdf.ink("soft")
        pdf.multi_cell(w, 3.6, how, align="L")
    _footer(pdf, w, f"Open it again: {d.get('url', '')}")
    return bytes(pdf.output())
