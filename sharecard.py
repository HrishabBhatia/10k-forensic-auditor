"""A 1080 x 1350 score card for sharing a report (an Instagram post or story, LinkedIn), drawn with Pillow and the
bundled Inter font. Drawn at twice the size and scaled down, so the ring and text edges come out smooth."""
from __future__ import annotations

import os as _os
_FILE_MTIME = _os.path.getmtime(__file__)  # lets app.py spot a stale copy after a deploy

import functools
import io
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")
W, H, S = 1080, 1350, 2

NAVY_TOP, NAVY_BOTTOM = (8, 24, 46), (14, 42, 78)
TILE = (22, 48, 84)
RING_BG = (34, 60, 96)
WHITE, SOFT, MUTED = (255, 255, 255), (203, 213, 225), (148, 163, 184)
BAND_COL = {"Strong": (18, 183, 106), "Solid": (46, 144, 250), "Mixed": (247, 144, 9), "Weak": (240, 68, 56)}
LEVEL_COL = {"green": (50, 213, 131), "amber": (253, 176, 34), "red": (249, 112, 102), "gray": (152, 162, 179)}


@lru_cache(maxsize=32)
def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, f"Inter-{weight}.otf"), size * S)
    except OSError:  # font files missing: Pillow's own font still gives a readable card
        return ImageFont.load_default(size * S)


def _fit(d: ImageDraw.ImageDraw, text: str, weight: str, size: int, max_w: int, min_size: int = 30,
         lines: int = 2) -> tuple[list[str], ImageFont.FreeTypeFont]:
    """Wrap text into at most `lines` lines no wider than max_w, shrinking the font until it fits."""
    for sz in range(size, min_size - 1, -2):
        f = _font(weight, sz)
        out, cur = [], ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            if d.textlength(trial, font=f) <= max_w * S:
                cur = trial
            else:
                if cur:
                    out.append(cur)
                cur = word
        out.append(cur)
        if len(out) <= lines and all(d.textlength(x, font=f) <= max_w * S for x in out):
            return out, f
    f = _font(weight, min_size)
    words, cut = text.split(), []
    for word in words:  # last resort: one line, cut with an ellipsis
        if d.textlength(" ".join(cut + [word]) + "…", font=f) > max_w * S:
            break
        cut.append(word)
    return [" ".join(cut) + "…"], f


def _rounded(d: ImageDraw.ImageDraw, box, r, fill):
    d.rounded_rectangle([v * S for v in box], radius=r * S, fill=fill)


STORY_H = 1920  # 9:16, a full-screen Instagram story


def render(company: str, ticker: str, subtitle: str, score: float, band: str, head: str, level: str,
           stats: list[tuple[str, str]], rank_line: str | None, asof: str, logo_png: bytes | None = None,
           logo_light: bool = False, site: str = "10k-forensic-auditor.streamlit.app", story: bool = False,
           both: bool = False):
    """The card as a PNG: 1080 x 1350 (a post, 4:5) or, with story=True, 1080 x 1920 (a full-screen story, 9:16)
    with the same card centred and a line inviting people to check a company of their own. both=True returns
    (post, story) from a single drawing of the card."""
    img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))  # the card's content, drawn on a clear layer
    d = ImageDraw.Draw(img)

    pad = 84
    # brand line
    d.text((pad * S, 74 * S), "10-K FORENSIC AUDITOR", font=_font("SemiBold", 26), fill=MUTED)
    tag = "by Hrishab Raj Bhatia"
    d.text(((W - pad) * S - d.textlength(tag, font=_font("Regular", 26)), 74 * S), tag, font=_font("Regular", 26),
           fill=MUTED)

    # company block: logo tile, name, ticker line
    top = 150
    tile = 132
    _rounded(d, (pad, top, pad + tile, top + tile), 28, TILE if logo_light else WHITE)
    if logo_png:
        try:
            lg = Image.open(io.BytesIO(logo_png)).convert("RGBA")
            inner = (tile - 36) * S
            lg.thumbnail((inner, inner), Image.LANCZOS)
            img.paste(lg, ((pad * S + (tile * S - lg.width) // 2), (top * S + (tile * S - lg.height) // 2)), lg)
        except Exception:
            logo_png = None
    if not logo_png:
        ini = (company or ticker or "?").strip()[:1].upper()
        f = _font("ExtraBold", 64)
        d.text(((pad + tile / 2) * S, (top + tile / 2) * S), ini, font=f, fill=NAVY_TOP, anchor="mm")
    name_x = pad + tile + 34
    lines, nf = _fit(d, company, "ExtraBold", 56, W - pad - name_x, 34)
    ny = top + (6 if len(lines) == 2 else 22)
    for ln in lines:
        d.text((name_x * S, ny * S), ln, font=nf, fill=WHITE)
        ny += nf.size / S * 1.12
    d.text((name_x * S, (ny + 10) * S), subtitle, font=_font("SemiBold", 28), fill=SOFT)

    # score ring
    cx, cy, r, wdt = W / 2, 560, 196, 30
    box = [(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S]
    d.arc(box, 0, 360, fill=RING_BG, width=wdt * S)
    col = BAND_COL.get(band, BAND_COL["Solid"])
    sweep = max(0.0, min(10.0, score)) / 10 * 360
    if sweep > 0:
        d.arc(box, -90, -90 + sweep, fill=col, width=wdt * S)
        import math
        for ang in (-90, -90 + sweep):  # rounded ends
            a = math.radians(ang)
            ex, ey = cx + (r - wdt / 2) * math.cos(a), cy + (r - wdt / 2) * math.sin(a)
            d.ellipse([(ex - wdt / 2) * S, (ey - wdt / 2) * S, (ex + wdt / 2) * S, (ey + wdt / 2) * S], fill=col)
    d.text((cx * S, (cy - 18) * S), f"{score:.1f}", font=_font("ExtraBold", 150), fill=WHITE, anchor="mm")
    d.text((cx * S, (cy + 84) * S), "out of 10", font=_font("SemiBold", 30), fill=SOFT, anchor="mm")

    # band pill + verdict
    pf = _font("SemiBold", 28)
    bw = d.textlength(band, font=pf) / S + 48
    _rounded(d, (cx - bw / 2, 790, cx + bw / 2, 838), 24, col)
    d.text((cx * S, 814 * S), band, font=pf, fill=WHITE, anchor="mm")
    vl, vf = _fit(d, head, "SemiBold", 40, W - 2 * pad, 28, 1)
    d.text((cx * S, 892 * S), vl[0], font=vf, fill=LEVEL_COL.get(level, WHITE), anchor="mm")
    if rank_line:
        d.text((cx * S, 944 * S), rank_line, font=_font("Regular", 28), fill=SOFT, anchor="mm")

    # three stat tiles
    gap, ty, th = 22, 996, 164
    tw = (W - 2 * pad - 2 * gap) / 3
    for i, (val, lab) in enumerate(stats[:3]):
        x0 = pad + i * (tw + gap)
        _rounded(d, (x0, ty, x0 + tw, ty + th), 22, TILE)
        vv, vfnt = _fit(d, val, "ExtraBold", 50, tw - 28, 26, 1)
        d.text(((x0 + tw / 2) * S, (ty + 56) * S), vv[0], font=vfnt, fill=WHITE, anchor="mm")
        ll, lf = _fit(d, lab, "Regular", 24, tw - 28, 18, 2)
        yy = ty + 114 - (12 if len(ll) == 2 else 0)
        for ln in ll:
            d.text(((x0 + tw / 2) * S, yy * S), ln, font=lf, fill=MUTED, anchor="mm")
            yy += 27

    # footer
    d.line([(pad * S, 1206 * S), ((W - pad) * S, 1206 * S)], fill=RING_BG, width=2 * S)
    d.text((pad * S, 1232 * S), site, font=_font("SemiBold", 30), fill=WHITE)
    d.text((pad * S, 1278 * S), f"Free · SEC EDGAR and Yahoo Finance data · {asof} · Research, not investment advice",
           font=_font("Regular", 21), fill=MUTED)

    pngs = [_compose(img, False, site)]
    if story or both:
        pngs.append(_compose(img, True, site))
    if both:
        return pngs[0], pngs[1]
    return pngs[-1] if story else pngs[0]


@functools.lru_cache(maxsize=2)
def _gradient(full_h: int) -> Image.Image:
    """The navy background, top to bottom, built as one strip and stretched (much faster than a line per row).
    The same two sizes every time, so built once per server and copied (callers draw on the copy)."""
    strip = Image.new("RGB", (1, full_h * S))
    px = strip.load()
    for y in range(full_h * S):
        t = y / (full_h * S)
        px[0, y] = tuple(round(a + (b - a) * t) for a, b in zip(NAVY_TOP, NAVY_BOTTOM))
    return strip.resize((W * S, full_h * S), Image.NEAREST)


def _compose(layer: Image.Image, story: bool, site: str) -> bytes:
    full_h = STORY_H if story else H
    base = _gradient(full_h).copy()
    oy = (full_h - H) // 2 - (40 if story else 0)
    base.paste(layer, (0, oy * S), layer)
    if story:
        bd = ImageDraw.Draw(base)
        bd.text((W / 2 * S, 150 * S), "Is the profit real cash?", font=_font("ExtraBold", 54), fill=WHITE, anchor="mm")
        bd.text((W / 2 * S, 1730 * S), "Check any US-listed company, free", font=_font("SemiBold", 36), fill=SOFT,
                anchor="mm")
        bd.text((W / 2 * S, 1790 * S), site, font=_font("ExtraBold", 40), fill=WHITE, anchor="mm")
    out = base.reduce(S)  # drawn at S times the size and averaged down: smooth edges, 5-10x faster than LANCZOS
    buf = io.BytesIO()
    out.save(buf, "PNG", compress_level=6)  # optimize=True made files ~10% smaller but took longer than the drawing
    return buf.getvalue()
