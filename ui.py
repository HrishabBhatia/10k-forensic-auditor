"""
Look and feel for the 10-K Forensic Auditor: one stylesheet plus small HTML builders.

Design: a dark photographic hero and company band over a light, card-based page, with one blue accent.
Green and red only ever mean good and bad. Real imagery only: company logos, live price sparklines,
screenshots of the app itself, and two credited Unsplash photographs.
Every animation is subtle and switched off for people who ask their OS for reduced motion.
"""
from __future__ import annotations

import os as _os

# When this file was loaded; app.py reloads the module if the file on disk is newer.
_FILE_MTIME = _os.path.getmtime(__file__)

import html
import re

GITHUB_URL = "https://github.com/HrishabBhatia/10k-forensic-auditor"
TRADE_RISK_LAB_URL = "https://trade-risk-lab.streamlit.app"
AUTHOR = "Hrishab Raj Bhatia"
ASSETS = "https://raw.githubusercontent.com/HrishabBhatia/10k-forensic-auditor/main/assets"
# Free under the Unsplash License; credited in the footer.
# Both sit under a 55-97% dark overlay, so 1600px at quality 60 looks the same as 2200px at 75 and is half the bytes;
# phones get a 900px copy (see the media query in CSS). auto=format serves AVIF or WebP to browsers that take them.
HERO_PHOTO = "https://images.unsplash.com/photo-1631216166880-9e9b51577962?w=1600&q=60&auto=format&fit=crop"
BAND_PHOTO = "https://images.unsplash.com/photo-1560221328-12fe60f83ab8?w=1600&q=55&auto=format&fit=crop"
HERO_SMALL = HERO_PHOTO.replace("w=1600", "w=900")
BAND_SMALL = BAND_PHOTO.replace("w=1600", "w=900")
CREDITS = [("Tomas Eidsvold", "https://unsplash.com/photos/brown-concrete-building-during-daytime-Vhr4lk8gNBk"),
           ("Nicholas Cappello", "https://unsplash.com/photos/close-up-photo-of-monitor-displaying-graph-Wb63zqJ5gnE")]

e = html.escape

CSS = """
<style>
@property --p {syntax: '<number>'; inherits: false; initial-value: 0;}
:root {
  --navy:#0A1120; --bg:#F4F6FA; --card:#FFFFFF; --line:#E3E8EF; --line2:#CBD5E1;
  --text:#0F172A; --soft:#334155; --muted:#5B6B7F; --blue:#0E66F0; --blue-d:#0A55CC; --sky:#5AA2FF;
  --g:#0F9F6E; --a:#D97706; --r:#DC3545; --ease:cubic-bezier(.2,.8,.2,1);
  --shadow:0 1px 2px rgba(15,23,42,.05), 0 4px 16px rgba(15,23,42,.04);
  --gutter:max(20px, calc(50vw - 610px));
}
.stApp {background: var(--bg) !important;}
[data-testid="stHeader"], [data-testid="stDecoration"] {display: none !important;}
[data-testid="stMain"] {overflow-x: hidden;}
/* stylesheet-only blocks take no space (removes the gap above the hero) */
[data-testid="stElementContainer"]:has([data-testid="stMarkdownContainer"] > style:first-child) {display: none;}
.block-container {max-width: 1220px; padding-top: 0 !important; padding-bottom: 0 !important;}

/* ---------- motion (subtle) ---------- */
@keyframes fadeUp {from {opacity:0; transform:translateY(12px);} to {opacity:1; transform:none;}}
@keyframes ringfill {from {--p: 0;}}
@keyframes shimmer {0% {background-position:100% 50%;} 100% {background-position:0 50%;}}
@keyframes spin {to {transform: rotate(360deg);}}

/* ---------- full-bleed dark bands (hero, company header) ---------- */
.st-key-hero, .st-key-band {
  width: 100vw !important; max-width: 100vw; margin-left: calc(50% - 50vw) !important;
  padding: 18px var(--gutter) 0 var(--gutter); color: #fff; position: relative;
}
.st-key-hero {
  background: linear-gradient(90deg, rgba(7,12,24,.95) 0%, rgba(7,12,24,.86) 42%, rgba(7,12,24,.55) 100%),
              url(%HERO%) center 30% / cover no-repeat, var(--navy);
  padding-bottom: 76px;
}
.st-key-band {
  background: linear-gradient(90deg, rgba(7,12,24,.97) 0%, rgba(7,12,24,.9) 55%, rgba(7,12,24,.78) 100%),
              url(%BAND%) center / cover no-repeat, var(--navy);
  padding-bottom: 24px;
}
@media (max-width: 640px) {
  .st-key-hero {padding-bottom: 44px;
    background: linear-gradient(90deg, rgba(7,12,24,.95) 0%, rgba(7,12,24,.86) 42%, rgba(7,12,24,.55) 100%),
                url(%HERO_SMALL%) center 30% / cover no-repeat, var(--navy);}
  .st-key-band {background: linear-gradient(90deg, rgba(7,12,24,.97) 0%, rgba(7,12,24,.9) 55%, rgba(7,12,24,.78) 100%),
                url(%BAND_SMALL%) center / cover no-repeat, var(--navy);}
}

/* ---------- top nav ---------- */
.topnav {display:flex; align-items:center; justify-content:space-between; gap:16px; padding:4px 0 6px;}
.brand {display:flex; align-items:center; gap:10px; font-weight:750; font-size:1.02rem; letter-spacing:-.01em; color:#fff;}
.brand .mark {height:30px; padding:0 8px; border-radius:8px; display:grid; place-items:center; flex:none;
              background:var(--blue); color:#fff; font-weight:850; font-size:.78rem; letter-spacing:.02em;}
.brand .dim {color:rgba(255,255,255,.6); font-weight:500;}
.brand-text {display:flex; flex-direction:column; gap:1px; line-height:1.2;}
.brand .byline {color:rgba(255,255,255,.66); font-weight:500; font-size:.8rem; letter-spacing:0;}
.brand .byline b {color:#fff; font-weight:650;}
.navlinks {display:flex; align-items:center; gap:24px; font-size:.9rem;}
.navlinks a {color:rgba(255,255,255,.72) !important; text-decoration:none !important; transition:color .2s;}
.navlinks a:hover {color:#fff !important;}
.navlinks a.pill-link {border:1px solid rgba(255,255,255,.3); padding:6px 14px; border-radius:8px;}
.navlinks a.pill-link:hover {border-color:#fff;}
@media (max-width: 640px) {.navlinks a:not(.pill-link) {display:none;} .brand .dim {display:none;}}

/* ---------- hero copy ---------- */
.eyebrow {display:inline-block; font-size:.74rem; font-weight:700; letter-spacing:.14em; text-transform:uppercase;
          color:var(--sky); margin-top:58px;}
.hero-h1 {font-size:clamp(2.4rem, 5.2vw, 4.25rem); line-height:1.03; letter-spacing:-.04em; font-weight:800;
          color:#fff; max-width:780px; margin:14px 0 18px; animation: fadeUp .7s var(--ease) both;}
.hero-h1 .accent {color:var(--sky);}
.hero-lede {color:rgba(255,255,255,.8); font-size:1.14rem; line-height:1.6; max-width:610px; margin:0;
            animation: fadeUp .7s .08s var(--ease) both;}

/* ---------- search ---------- */
.st-key-searchbar {max-width:800px; margin-top:22px; animation: fadeUp .7s .14s var(--ease) both;}
.st-key-searchbar_compact {margin:6px 0 2px;}
[class*="st-key-searchbar"] {position: relative; z-index: 60;}
[class*="st-key-searchbar"] [data-testid="stElementContainer"], [class*="st-key-searchbar"] [data-testid="stColumn"] {overflow: visible !important;}
[class*="st-key-searchbar"] [data-testid="stForm"] {border:0; padding:0;}
[class*="st-key-searchbar"] [data-testid="InputInstructions"] {display:none;}
.st-key-hero [data-testid="stTextInputRootElement"], .st-key-band [data-testid="stTextInputRootElement"] {
  background: rgba(255,255,255,.08) !important; border: 1px solid rgba(255,255,255,.24) !important; border-radius:10px;
  transition: border-color .2s, box-shadow .2s, background .2s;}
.st-key-hero input, .st-key-band input {color:#fff !important; -webkit-text-fill-color:#fff !important; caret-color:#fff;}
.st-key-hero input::placeholder, .st-key-band input::placeholder {color:rgba(255,255,255,.55) !important;
  -webkit-text-fill-color:rgba(255,255,255,.55) !important;}
.st-key-hero [data-testid="stTextInputRootElement"]:focus-within, .st-key-band [data-testid="stTextInputRootElement"]:focus-within {
  border-color: var(--sky) !important; box-shadow: 0 0 0 3px rgba(90,162,255,.25);}
.st-key-searchbar [data-testid="stTextInputRootElement"] {height:56px;}
.st-key-searchbar input {height:100%; font-size:1.04rem; padding-left:16px;}
.st-key-searchbar button {min-height:56px; border-radius:10px;}
.st-key-searchbar_compact [data-testid="stTextInputRootElement"] {height:46px;}
.st-key-searchbar_compact input {height:100%;}
.st-key-searchbar_compact button {min-height:46px; border-radius:10px;}
.st-key-hero [data-testid="stPopover"] button, .st-key-band [data-testid="stPopover"] button {
  background: rgba(255,255,255,.08) !important; border-color: rgba(255,255,255,.22) !important; color:#fff !important;}
.st-key-hero [data-testid="stPopover"] button *, .st-key-band [data-testid="stPopover"] button * {color:#fff !important;}

/* ---------- buttons ---------- */
button[data-testid^="stBaseButton-primary"] {background: var(--blue) !important; border: 1px solid var(--blue) !important;
  color:#fff !important; font-weight:650 !important; transition: background .2s, transform .15s var(--ease), box-shadow .2s;}
button[data-testid^="stBaseButton-primary"] * {color:#fff !important;}
button[data-testid^="stBaseButton-primary"]:hover {background: var(--blue-d) !important; transform: translateY(-1px);
  box-shadow: 0 8px 20px -10px rgba(14,102,240,.8);}
button[data-testid^="stBaseButton-secondary"] {background:#fff; border-color: var(--line2); color: var(--text);
  transition: border-color .2s, color .2s, transform .15s var(--ease), box-shadow .2s;}
button[data-testid^="stBaseButton-secondary"]:hover {border-color: var(--blue); color: var(--blue); transform: translateY(-1px);}

/* ---------- chips (dark inside bands, light elsewhere) ---------- */
[class*="st-key-chips"] button {border-radius:8px !important; min-height:32px !important; padding:3px 12px !important;}
[class*="st-key-chips"] button p {font-size:.84rem !important; font-weight:600 !important;}
.st-key-hero [class*="st-key-chips"] button, .st-key-band [class*="st-key-chips"] button {
  background-color: rgba(255,255,255,.07) !important; border: 1px solid rgba(255,255,255,.2) !important; color:#fff !important;}
.st-key-hero [class*="st-key-chips"] button *, .st-key-band [class*="st-key-chips"] button * {color:#fff !important;}
.st-key-hero [class*="st-key-chips"] button:hover, .st-key-band [class*="st-key-chips"] button:hover {
  background-color: rgba(255,255,255,.16) !important; border-color: rgba(255,255,255,.45) !important; transform:none;}
.chip-label {font-size:.76rem; color:rgba(255,255,255,.62); font-weight:650; padding-right:2px;}
.light .chip-label, .chip-label.light {color: var(--muted);}
.st-key-chips_quick {margin-top:12px; animation: fadeUp .7s .2s var(--ease) both;}

/* ---------- section headers ---------- */
.section {margin:72px 0 0;}
.kicker {font-size:.74rem; font-weight:800; letter-spacing:.16em; text-transform:uppercase; color:var(--blue);}
.section-h {font-size:clamp(1.6rem, 3.2vw, 2.4rem); font-weight:800; letter-spacing:-.03em; margin:8px 0 8px; color:var(--text);}
.section-sub {color:var(--muted); font-size:1.02rem; line-height:1.6; max-width:680px; margin:0 0 26px;}
.center {text-align:center;} .center .section-sub {margin-left:auto; margin-right:auto;}
.sec {display:flex; align-items:baseline; gap:12px; margin:30px 0 12px; color:var(--text); font-size:.82rem;
      font-weight:800; letter-spacing:.14em; text-transform:uppercase;}
.sec .num {color:var(--line2); font-size:1.5rem; font-weight:800; letter-spacing:0;}

/* ---------- cards ---------- */
.grid3 {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:18px;}
.grid5 {display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:14px;}
.card {background:var(--card); border:1px solid var(--line); border-radius:14px; padding:22px; box-shadow:var(--shadow);
       transition: transform .3s var(--ease), box-shadow .3s, border-color .3s; animation: fadeUp .6s var(--ease) both;}
.card:hover {transform:translateY(-3px); box-shadow:0 14px 34px -18px rgba(15,23,42,.28); border-color:#D3DCE8;}
.card-t {font-weight:750; font-size:1.06rem; margin-bottom:6px; color:var(--text);}
.card p {color:var(--muted); font-size:.93rem; line-height:1.6; margin:0;}
.card code {display:inline-block; font-size:.76rem; color:var(--soft); background:#F1F5F9; border:1px solid var(--line);
            padding:2px 7px; border-radius:6px; margin:0 0 8px; white-space:normal;}
.ico {width:40px; height:40px; border-radius:10px; display:grid; place-items:center; margin-bottom:14px;
      background:#EAF2FF; color:var(--blue);}
.ico.amber {background:#FEF3E2; color:var(--a);} .ico.green {background:#E7F7F1; color:var(--g);}
.step-n {font-size:.78rem; font-weight:800; color:var(--blue); letter-spacing:.12em; margin-bottom:10px;}
@media (max-width: 1100px) {.grid5 {grid-template-columns:repeat(3,minmax(0,1fr));}}
@media (max-width: 820px) {.grid3, .grid5 {grid-template-columns:1fr;}}

/* product preview cards: real screenshots of the app */
.shot {padding:0; overflow:hidden;}
.shot .frame {background:#E9EFF8; padding:18px 18px 0; height:230px; overflow:hidden; border-bottom:1px solid var(--line);}
.shot .frame img {width:100%; border-radius:10px 10px 0 0; box-shadow:0 10px 30px -12px rgba(15,23,42,.35);
                  display:block; transition: transform .5s var(--ease);}
.shot:hover .frame img {transform: translateY(-6px);}
.shot .body {padding:18px 22px 22px;}

/* ---------- market snapshot cards ---------- */
[class*="st-key-stock_"] {background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px 16px 12px;
  box-shadow:var(--shadow); transition: transform .3s var(--ease), box-shadow .3s, border-color .3s; animation: fadeUp .6s var(--ease) both;}
[class*="st-key-stock_"]:hover {transform:translateY(-3px); box-shadow:0 14px 34px -18px rgba(15,23,42,.28); border-color:#C9D6EA;}
[class*="st-key-stock_"] button {width:100%; min-height:36px; border-radius:8px;}
.sc-top {display:flex; align-items:center; gap:11px;}
.logo {width:38px; height:38px; border-radius:10px; border:1px solid var(--line); background:#fff; object-fit:contain;
       padding:5px; flex:none; display:grid; place-items:center; font-weight:800; color:var(--soft); font-size:1rem;}
.sc-tick {font-weight:800; color:var(--text); font-size:.98rem; letter-spacing:.01em;}
.sc-name {color:var(--muted); font-size:.82rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.sc-row {display:flex; align-items:flex-end; justify-content:space-between; gap:10px; margin-top:12px;}
.sc-price {font-weight:750; font-size:1.25rem; color:var(--text); letter-spacing:-.01em;}
.up {color:var(--g); font-weight:700; font-size:.86rem;} .down {color:var(--r); font-weight:700; font-size:.86rem;}
.spark {display:block; width:100%; height:42px; margin:8px 0 4px;}
.note {font-size:.85rem; color:var(--muted); line-height:1.5; margin:4px 0;}
.ttm {background:#fff; border:1px solid var(--line, #E2E8F0); border-radius:12px; padding:12px 16px; margin:8px 0 4px;}
.ttm-h {font-size:.78rem; font-weight:650; letter-spacing:.04em; text-transform:uppercase; color:var(--muted);}
.ttm-row {display:flex; flex-wrap:wrap; gap:6px 28px; margin-top:6px;}
.ttm-v {font-size:1.15rem; font-weight:700; color:#0F172A; font-variant-numeric:tabular-nums;}
.ttm-l {font-size:.78rem; color:var(--muted);}
.ttm-note {font-size:.84rem; margin-top:8px; color:var(--muted);}
.ttm-note.amber {color:#8A4B00;} .ttm-note.green {color:#166534;}
.v-score {font-size:.8rem; color:var(--muted); margin-top:6px;}
.v-rank {font-size:.8rem; font-weight:650; color:var(--blue); margin-top:4px;}
.vs-head {display:flex; align-items:center; gap:12px; margin:6px 0 10px; font-size:1.05rem;}
.st-key-hist_sync {position:absolute !important; width:0; height:0; overflow:hidden; margin:0; padding:0;}
.jump {display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px; margin:2px 0 4px; font-size:.84rem;}
.jump span {color:var(--muted); font-weight:600; margin-right:2px;}
.jump a {color:var(--text) !important; text-decoration:none !important; border:1px solid var(--line); background:#fff;
  border-radius:999px; padding:3px 10px; font-weight:600; transition:border-color .15s, color .15s;}
.jump a:hover {border-color:var(--blue); color:var(--blue) !important;}
.pf-h {font-size:1.05rem; font-weight:700; color:var(--text); margin:22px 0 2px;}
.pf-alt {display:inline-block; min-width:190px; font-size:.9rem; color:var(--soft);}
.pf-alt b {color:var(--text);}
.mix {margin:10px 0 6px;}
.mix-h {font-size:.78rem; font-weight:600; color:var(--muted); text-transform:uppercase; letter-spacing:.06em; margin-bottom:6px;}
.mix-bar {display:flex; height:10px; border-radius:999px; overflow:hidden; background:var(--line);}
.mix-bar i {display:block; height:100%;}
.mix-leg {display:flex; flex-wrap:wrap; gap:4px 14px; margin-top:8px; font-size:.84rem; color:var(--soft);}
.mix-leg span {display:inline-flex; align-items:center; gap:6px; white-space:nowrap;}
.mix-leg i {width:9px; height:9px; border-radius:3px; display:inline-block;}
.mix-leg b {font-weight:600; color:var(--text);}
.yoy {display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px; margin:10px 0 2px; font-size:.84rem;}
.yoy > span {color:var(--muted); font-weight:600; margin-right:2px;}
.yoy b {font-weight:600;}
.yoy i {font-style:normal; border:1px solid var(--line); background:#fff; border-radius:999px; padding:3px 10px;
  color:var(--soft); white-space:nowrap;}
.yoy i.good b {color:var(--g);} .yoy i.bad {border-color:#F3C2C7; background:#FFF6F7;} .yoy i.bad b {color:var(--r);}
.sec {scroll-margin-top:14px;}
.st-key-tk_list_wrap {position:absolute !important; width:0; height:0; overflow:hidden; margin:0; padding:0;}
.vs-mid {text-align:center; font-weight:800; color:var(--muted); letter-spacing:.04em; text-transform:uppercase;
  font-size:.8rem;}
.vs-logo {width:40px; height:40px; border-radius:10px; flex:none; padding:5px; border:1px solid var(--line);
  display:grid; place-items:center; font-weight:800; color:var(--navy); background:#fff;}
/* Home-page leaderboard */
.st-key-lb_group [data-testid="stButtonGroup"] > div {flex-wrap: wrap; overflow-x: visible; row-gap: 8px;}
.lbwrap {background:#fff; border:1px solid var(--line); border-radius:14px; overflow-x:auto; -webkit-overflow-scrolling:touch;
  margin:4px 0 8px;}
table.lb {width:100%; min-width:760px; border-collapse:collapse; font-size:.92rem;}
table.lb th {text-align:left; font-weight:650; color:#475467; font-size:.74rem; text-transform:uppercase;
  letter-spacing:.04em; padding:11px 12px; border-bottom:1px solid #E4E7EC; background:#F9FAFB; white-space:nowrap;}
table.lb td {padding:10px 12px; border-bottom:1px solid #F2F4F7; vertical-align:middle;}
table.lb tr:last-child td {border-bottom:none;}
table.lb tbody tr {transition:background .15s ease;} table.lb tbody tr:hover {background:#F8FAFF;}
table.lb td.num {font-variant-numeric:tabular-nums; white-space:nowrap;}
table.lb td.rk {color:#667085; font-weight:700; width:44px; font-variant-numeric:tabular-nums;}
.lb-co {display:flex; align-items:center; gap:10px; min-width:0;}
.lb-co .logo {width:30px; height:30px; border-radius:8px; flex:none; padding:3px;}
.lb-co a {text-decoration:none; color:var(--text); font-weight:700;} .lb-co a:hover {color:var(--blue);}
.lb-co .sub {display:block; color:#667085; font-size:.8rem; font-weight:400;}
.lb-sc {display:flex; align-items:center; gap:9px; white-space:nowrap;}
.lb-sc b {font-size:1.02rem; min-width:2.1em; font-variant-numeric:tabular-nums;}
.lb-bar {width:84px; height:7px; border-radius:99px; background:#EEF2F6; overflow:hidden; flex:none;}
.lb-bar i {display:block; height:100%; border-radius:99px;}
.lb-bar i.Strong {background:#12B76A;} .lb-bar i.Solid {background:#2E90FA;} .lb-bar i.Mixed {background:#F79009;}
.lb-bar i.Weak {background:#F04438;}
.lb-band {font-size:.78rem; color:#667085;}
.lb-load {background:#fff; border:1px solid var(--line); border-radius:14px; padding:18px 20px; color:var(--muted);
  font-size:.92rem;}
.lb-load .track {height:6px; border-radius:99px; background:#EEF2F6; overflow:hidden; margin-top:10px;}
.lb-load .track i {display:block; height:100%; background:var(--blue); border-radius:99px; transition:width .4s ease;}
@media (max-width: 640px) {table.lb {font-size:.84rem;} table.lb td, table.lb th {padding:8px 8px;}}
.subhead {font-size:1.02rem; font-weight:650; color:#0F172A; margin:26px 0 2px;}
.note.warn {color:#8A4B00; background:#FFF8EB; border-left:3px solid #D97706; padding:8px 12px; border-radius:6px;}

/* ---------- research band (dark, full bleed) ---------- */
.research {margin:80px calc(50% - 50vw) 0; padding:64px var(--gutter); color:#fff;
  background: linear-gradient(90deg, rgba(7,12,24,.96), rgba(7,12,24,.88) 60%, rgba(7,12,24,.8)), url(%BAND%) center/cover, var(--navy);}
.research .kicker {color:var(--sky);} .research .section-h {color:#fff;} .research .section-sub {color:rgba(255,255,255,.72);}
.rcard {border:1px solid rgba(255,255,255,.14); background:rgba(255,255,255,.04); border-radius:14px; padding:22px;}
.rcard .yr {font-size:.78rem; font-weight:800; letter-spacing:.12em; color:var(--sky);}
.rcard .t {font-weight:750; font-size:1.08rem; margin:8px 0 6px;}
.rcard p {color:rgba(255,255,255,.72); font-size:.92rem; line-height:1.6; margin:0;}
.stats {display:flex; flex-wrap:wrap; gap:18px 56px; margin-top:38px; padding-top:28px; border-top:1px solid rgba(255,255,255,.12);}
.stat b {display:block; font-size:1.7rem; font-weight:800; letter-spacing:-.02em; color:#fff;}
.stat span {color:rgba(255,255,255,.62); font-size:.86rem;}

/* ---------- company header (inside the dark band) ---------- */
.cohead {display:flex; align-items:center; justify-content:space-between; gap:18px; flex-wrap:wrap; margin:18px 0 6px;
         padding-top:18px; border-top:1px solid rgba(255,255,255,.1);}
.co-left {display:flex; align-items:center; gap:16px; min-width:0;}
.co-logo {width:62px; height:62px; border-radius:14px; background:#fff; padding:8px; object-fit:contain; flex:none;
          display:grid; place-items:center; font-weight:850; font-size:1.5rem; color:var(--navy);}
.coname {font-size:clamp(1.45rem,3vw,2.05rem); font-weight:800; letter-spacing:-.025em; line-height:1.12; color:#fff;}
.cometa {display:flex; flex-wrap:wrap; gap:7px; margin-top:8px; align-items:center;}
.tag {font-size:.75rem; padding:3px 9px; border-radius:6px; background:rgba(255,255,255,.08);
      border:1px solid rgba(255,255,255,.14); color:rgba(255,255,255,.85); white-space:nowrap;}
.tag.tick {background:var(--blue); border-color:var(--blue); color:#fff; font-weight:800; letter-spacing:.04em;}
.co-right {text-align:right;}
.co-price {font-size:2rem; font-weight:800; letter-spacing:-.02em; color:#fff; line-height:1.1;}
.co-price small {font-size:.9rem; color:rgba(255,255,255,.6); font-weight:600; margin-left:4px;}
.co-chg {font-size:.95rem; font-weight:700; margin-top:4px;}
.co-chg.up {color:#34D399;} .co-chg.down {color:#F87171;}
.co-sub {font-size:.82rem; color:rgba(255,255,255,.6); margin-top:4px;}
@media (max-width: 640px) {.co-right {text-align:left;}}

/* ---------- verdict ---------- */
.verdict {display:flex; gap:22px; align-items:center; padding:22px 24px; border-radius:16px; border:1px solid var(--line);
          background:var(--card); box-shadow:var(--shadow); margin:4px 0 14px; animation: fadeUp .5s var(--ease) both;}
.v-green {--c:#0F9F6E; border-left:6px solid #0F9F6E;} .v-amber {--c:#D97706; border-left:6px solid #D97706;}
.v-red {--c:#DC3545; border-left:6px solid #DC3545;} .v-gray {--c:#64748B; border-left:6px solid #64748B;}
.ring {width:90px; height:90px; flex:none; border-radius:50%; position:relative; display:grid; place-items:center;
       background:conic-gradient(var(--c) calc(var(--p) * 1%), #E8EDF4 0); animation: ringfill 1.2s .2s var(--ease) both;}
.ring::before {content:""; position:absolute; inset:8px; border-radius:50%; background:#fff;}
.ring .rv {position:relative; text-align:center; line-height:1.05;}
.ring .rv b {display:block; font-size:1.4rem; font-weight:800; color:var(--text);}
.ring .rv small {font-size:.6rem; color:var(--muted); text-transform:uppercase; letter-spacing:.1em; font-weight:700;}
.v-icon {width:62px; height:62px; flex:none; border-radius:50%; display:grid; place-items:center; font-weight:900;
         font-size:1.4rem; background:#EEF2F7; color:var(--c);}
.v-label {font-size:.72rem; text-transform:uppercase; letter-spacing:.16em; color:var(--c); font-weight:800;}
.v-head {font-size:clamp(1.25rem,2.4vw,1.55rem); font-weight:800; letter-spacing:-.02em; margin:3px 0 4px; color:var(--text);}
.v-sub {color:var(--soft); font-size:.98rem; line-height:1.5;}

/* ---------- plain-English callout ---------- */
.plain {display:flex; gap:14px; align-items:flex-start; padding:18px 20px; border-radius:14px; background:#F8FAFD;
        border:1px solid var(--line); line-height:1.7; font-size:1.0rem; margin-bottom:8px; color:var(--soft);
        animation: fadeUp .5s .08s var(--ease) both;}
.plain .pi {flex:none; width:32px; height:32px; border-radius:9px; display:grid; place-items:center;
            background:#EAF2FF; color:var(--blue); margin-top:2px;}
.plain b {color:var(--text);}

/* ---------- metrics ---------- */
[data-testid="stMetric"] {background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px 18px 14px;
  box-shadow:var(--shadow); height:100%; transition: transform .25s var(--ease), border-color .25s, box-shadow .25s;
  animation: fadeUp .5s var(--ease) both;}
[data-testid="stMetric"]:hover {transform:translateY(-2px); border-color:#C9D6EA; box-shadow:0 12px 28px -18px rgba(15,23,42,.3);}
[data-testid="stColumn"]:nth-child(2) [data-testid="stMetric"] {animation-delay:.05s;}
[data-testid="stColumn"]:nth-child(3) [data-testid="stMetric"] {animation-delay:.1s;}
[data-testid="stColumn"]:nth-child(4) [data-testid="stMetric"] {animation-delay:.15s;}
[data-testid="stMetricLabel"] p {color:var(--muted) !important; font-size:.82rem !important; font-weight:600 !important;}
[data-testid="stMetricValue"] {font-weight:800 !important; letter-spacing:-.02em; color:var(--text);}
.st-key-kpis_fin [data-testid="stMetricValue"] {color:#94A3B8;}
.livebadge {display:inline-flex; align-items:center; gap:7px; font-size:12.5px; font-weight:600;
  color:var(--muted, #64748B); margin:2px 0 10px;}
.co-right .livebadge {color:rgba(226,232,240,.78); margin:6px 0 0; justify-content:flex-end;}
.livebadge .dot {width:7px; height:7px; border-radius:50%; background:#94A3B8; flex:none;}
.livebadge.on .dot {background:#16C784; box-shadow:0 0 0 0 rgba(22,199,132,.55); animation:livepulse 2s infinite;}
@keyframes livepulse {0% {box-shadow:0 0 0 0 rgba(22,199,132,.55);} 70% {box-shadow:0 0 0 7px rgba(22,199,132,0);}
  100% {box-shadow:0 0 0 0 rgba(22,199,132,0);}}
@media (prefers-reduced-motion: reduce) {.livebadge.on .dot {animation:none;}}
.st-key-kpis_fin [data-testid="stMetric"] {background:#F8FAFC; border-style:dashed;}
/* Reverse-DCF scenario table and the score breakdown tables */
.muted {color:#667085; font-size:.86rem;}
.tblwrap {overflow-x:auto; -webkit-overflow-scrolling:touch;} table.cmp {min-width:980px;}
/* Markdown tables (the report preview under Export) scroll sideways on phones instead of being cut off */
[data-testid="stMarkdownContainer"] table, [data-testid="stHtml"] table {display:block; max-width:100%; overflow-x:auto;}
table.cmp td a {text-decoration:none;}
ul.events {margin:4px 0 10px 18px; padding:0; font-size:.9rem;} ul.events li {margin:3px 0;}
table.dcf, table.scoretbl {width:100%; border-collapse:collapse; margin:10px 0 6px; font-size:.92rem;}
table.dcf th, table.scoretbl th {text-align:left; font-weight:650; color:#475467; border-bottom:1px solid #E4E7EC;
  padding:8px 10px; font-size:.82rem; text-transform:uppercase; letter-spacing:.02em;}
table.dcf td, table.scoretbl td {padding:9px 10px; border-bottom:1px solid #F2F4F7; vertical-align:top;}
table.scoretbl td.num {font-variant-numeric:tabular-nums; white-space:nowrap;}
.tab-wait {min-height:420px; padding:16px 2px; color:var(--soft); font-size:.9rem; display:flex; gap:10px; align-items:flex-start;}
.tab-wait .spin {width:14px; height:14px; border-radius:50%; border:2px solid #D0D5DD; border-top-color:#0E66F0;
  animation:spin .8s linear infinite; flex:none; margin-top:2px;}
table.mtbl {background:var(--card, #fff);}
/* Year-by-year numbers: figures right-aligned, the row names stay put while the years scroll sideways on phones */
[data-testid="stMarkdownContainer"] table.mtbl {display:table; width:100%;}  /* full width; .tblwrap scrolls on phones */
table.mtbl th:not(:first-child), table.mtbl td.num {text-align:right;}
table.mtbl td:first-child {color:#344054; white-space:nowrap;}
table.mtbl td:first-child, table.mtbl th:first-child {position:sticky; left:0; background:var(--card, #fff); z-index:1;}
table.mtbl tr.hl td {background:#F3F8FF; font-weight:700; color:#0F172A;}
table.mtbl tbody tr:hover td {background:#F8FAFC;} table.mtbl tbody tr.hl:hover td {background:#EAF3FF;}
.pill {display:inline-block; padding:2px 9px; border-radius:999px; font-size:.78rem; font-weight:650;}
.datacheck {display:flex; gap:9px; align-items:baseline; font-size:.86rem; color:var(--soft); line-height:1.5;
  background:var(--card); border:1px solid var(--line); border-radius:10px; padding:9px 13px; margin:2px 0 14px;}
.datacheck .dot {flex:none; width:9px; height:9px; border-radius:50%; background:#98A2B3; transform:translateY(-1px);}
.datacheck.green .dot {background:#12B76A;} .datacheck.amber .dot {background:#F79009;}
.pill.green {background:#E7F6EC; color:#0B7A3E;} .pill.amber {background:#FFF4E0; color:#A15C00;}
.pill.red {background:#FDECEC; color:#B42318;} .pill.gray {background:#F2F4F7; color:#475467;}
@media (max-width: 640px) {table.dcf, table.scoretbl {font-size:.82rem;} table.dcf th, table.dcf td,
  table.scoretbl th, table.scoretbl td {padding:7px 6px;}}
/* Phones: two metric cards per row instead of one, so the key numbers fit on one screen */
@media (max-width: 640px) {
  .st-key-kpis [data-testid="stHorizontalBlock"], .st-key-kpis_fin [data-testid="stHorizontalBlock"],
  .st-key-vals [data-testid="stHorizontalBlock"], .st-key-scores [data-testid="stHorizontalBlock"] {flex-flow: row wrap !important; gap: 10px !important;}
  .st-key-kpis [data-testid="stColumn"], .st-key-kpis_fin [data-testid="stColumn"], .st-key-vals [data-testid="stColumn"], .st-key-scores [data-testid="stColumn"] {
    flex: 1 1 calc(50% - 5px) !important; width: calc(50% - 5px) !important; min-width: calc(50% - 5px) !important;}
  .st-key-kpis [data-testid="stMetric"], .st-key-kpis_fin [data-testid="stMetric"], .st-key-vals [data-testid="stMetric"], .st-key-scores [data-testid="stMetric"] {
    padding: 12px 12px 10px; height: 100%;}
  .st-key-kpis [data-testid="stMetricValue"], .st-key-kpis_fin [data-testid="stMetricValue"],
  .st-key-vals [data-testid="stMetricValue"], .st-key-scores [data-testid="stMetricValue"] {font-size: 1.5rem !important;}
  /* half-width cards: let labels and the small grey line wrap instead of cutting off with "…" */
  .st-key-kpis [data-testid="stMetricLabel"] *, .st-key-kpis_fin [data-testid="stMetricLabel"] *,
  .st-key-vals [data-testid="stMetricLabel"] *, .st-key-scores [data-testid="stMetricLabel"] *, .st-key-kpis [data-testid="stMetricDelta"] *,
  .st-key-kpis_fin [data-testid="stMetricDelta"] *, .st-key-vals [data-testid="stMetricDelta"] *, .st-key-scores [data-testid="stMetricDelta"] * {
    white-space: normal !important; overflow: visible !important; text-overflow: clip !important;}
  .st-key-kpis [data-testid="stMetricLabel"] p, .st-key-kpis_fin [data-testid="stMetricLabel"] p,
  .st-key-vals [data-testid="stMetricLabel"] p, .st-key-scores [data-testid="stMetricLabel"] p {font-size: .76rem !important; line-height: 1.25;}
  .st-key-kpis [data-testid="stMetricDelta"], .st-key-kpis_fin [data-testid="stMetricDelta"],
  .st-key-vals [data-testid="stMetricDelta"], .st-key-scores [data-testid="stMetricDelta"] {height: auto !important; font-size: .74rem;}
  /* Report pages: search box, arrow button and Settings on one row */
  .st-key-searchbar_compact [data-testid="stHorizontalBlock"] {flex-flow: row nowrap !important; gap: 8px !important;}
  .st-key-searchbar_compact [data-testid="stColumn"]:first-child {flex: 1 1 auto !important; width: auto !important;
    min-width: 0 !important;}
  .st-key-searchbar_compact [data-testid="stColumn"]:last-child {flex: 0 0 auto !important; width: auto !important;
    min-width: 0 !important;}
  .st-key-searchbar_compact [data-testid="stPopover"] button [data-testid="stMarkdownContainer"] {display: none;}
}

/* ---------- tabs ---------- */
.stTabs [role="tablist"] {gap:4px; background:var(--card); border:1px solid var(--line); padding:5px; border-radius:12px;
  box-shadow:var(--shadow); overflow-x:auto;}
.stTabs [role="tab"] {height:42px; padding:0 18px; border-radius:8px; transition: background .2s, color .2s; white-space:nowrap;}
.stTabs [role="tab"]:hover {background:#F1F5F9;}
.stTabs [role="tab"][aria-selected="true"] {background:#EAF2FF; color:var(--blue);}
.stTabs [role="tab"] p {font-weight:650; font-size:.94rem;}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
.stTabs [role="tabpanel"] {padding-top:16px; animation: fadeUp .4s var(--ease) both;}

/* ---------- content blocks ---------- */
.formula {font-size:1.0rem; padding:14px 18px; border-radius:12px; border:1px solid var(--line); background:var(--card);
          margin-bottom:14px; color:var(--soft); box-shadow:var(--shadow);}
.formula b {color:var(--blue);} .formula .op {color:var(--muted); padding:0 6px;}
[data-testid="stPlotlyChart"] {background:var(--card); border:1px solid var(--line); border-radius:14px; padding:6px 0 2px;
  overflow:hidden; box-shadow:var(--shadow); animation: fadeUp .5s var(--ease) both;}
[data-testid="stDataFrame"] {border-radius:12px; overflow:hidden; border:1px solid var(--line);}
[data-testid="stExpander"] details {border-radius:12px !important; border-color:var(--line) !important; background:var(--card);}
[data-testid="stExpander"] summary:hover {color:var(--blue);}
.flag {border-radius:12px; padding:14px 16px; margin-bottom:12px; border:1px solid var(--line); border-left:5px solid;
       background:var(--card); box-shadow:var(--shadow); transition: transform .2s var(--ease); animation: fadeUp .45s var(--ease) both;}
.flag:hover {transform:translateX(2px);}
.flag-red {border-left-color:var(--r);} .flag-amber {border-left-color:var(--a);} .flag-green {border-left-color:var(--g);}
.flag-check {font-size:.72rem; text-transform:uppercase; letter-spacing:.08em; color:var(--muted); font-weight:700;}
.flag-title {font-weight:700; font-size:1.02rem; margin:7px 0 4px; color:var(--text);}
.flag-detail {font-size:.92rem; color:var(--soft); line-height:1.55;}
.pill {display:inline-block; font-size:.66rem; font-weight:800; letter-spacing:.08em; padding:2px 8px; border-radius:5px;
       margin-right:8px; color:#fff;}
.flag-red .pill {background:var(--r);} .flag-amber .pill {background:var(--a);} .flag-green .pill {background:var(--g);}
.lead-in {color:var(--soft); line-height:1.65; margin-bottom:10px;}
.st-key-memo, .st-key-report {padding:10px 14px; background:var(--card); border-radius:14px !important; box-shadow:var(--shadow);}
.st-key-memo h1, .st-key-report h1 {font-size:1.5rem !important; font-weight:800 !important; letter-spacing:-.02em;}
.st-key-memo h2, .st-key-report h2 {font-size:1.18rem !important; font-weight:750 !important; padding-top:1.1rem !important;
  margin-top:.4rem; border-top:1px solid var(--line);}
.st-key-memo h3, .st-key-report h3 {font-size:1.04rem !important; font-weight:700 !important;}
.st-key-memo li, .st-key-report li, .st-key-memo p, .st-key-report p {line-height:1.65; color:var(--soft);}
.st-key-memo strong, .st-key-report strong {color:var(--text);}

/* ---------- loading skeleton ---------- */
.skel {border-radius:14px; background:linear-gradient(90deg,#E9EEF5 25%,#F5F7FB 37%,#E9EEF5 63%);
       background-size:400% 100%; animation: shimmer 1.3s ease infinite;}
.skel-grid {display:grid; grid-template-columns:repeat(4,1fr); gap:14px; margin-top:16px;}
.skel-note {display:flex; align-items:center; gap:10px; color:var(--muted); font-size:.92rem; margin:22px 0 14px;}
.spin {width:15px; height:15px; border-radius:50%; border:2px solid #D6E4FF; border-top-color:var(--blue);
       animation: spin .8s linear infinite;}

/* ---------- footer (dark, full bleed) ---------- */
.foot {margin:80px calc(50% - 50vw) 0; padding:40px var(--gutter) 34px; background:var(--navy); color:rgba(255,255,255,.62);
       font-size:.86rem; line-height:1.7;}
.foot .cols {display:flex; flex-wrap:wrap; justify-content:space-between; gap:18px 40px;}
.foot b {color:#fff;} .foot a {color:rgba(255,255,255,.75) !important; text-decoration:none !important;}
.foot a:hover {color:#fff !important;}
.foot .fine {margin-top:22px; padding-top:18px; border-top:1px solid rgba(255,255,255,.1); font-size:.78rem; color:rgba(255,255,255,.45);}

@media (prefers-reduced-motion: reduce) {
  .hero-h1, .hero-lede, .st-key-searchbar, .st-key-chips_quick, .card, [class*="st-key-stock_"], .verdict, .ring, .plain,
  [data-testid="stMetric"], .stTabs [role="tabpanel"], [data-testid="stPlotlyChart"], .flag, .skel {animation: none !important;}
  .card, [class*="st-key-stock_"], [data-testid="stMetric"], .flag, button, .shot .frame img {transition: none !important;}
  .card:hover, [class*="st-key-stock_"]:hover, [data-testid="stMetric"]:hover, .flag:hover, button:hover,
  .shot:hover .frame img {transform: none !important;}
}
</style>
""".replace("%HERO_SMALL%", HERO_SMALL).replace("%BAND_SMALL%", BAND_SMALL).replace("%HERO%", HERO_PHOTO).replace(
    "%BAND%", BAND_PHOTO)


def _svg(paths: str, size: int = 20) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>')


ICON = {
    "info": _svg('<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>', 18),
    "gauge": _svg('<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>'),
    "trend": _svg('<path d="M22 7 13.5 15.5 8.5 10.5 2 17"/><path d="M16 7h6v6"/>'),
    "coins": _svg('<circle cx="8" cy="8" r="6"/><path d="M18.09 10.37A6 6 0 1 1 10.34 18"/><path d="M7 6h1v4"/>'),
    "flag": _svg('<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/>'),
    "scale": _svg('<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/>'
                  '<path d="M7 21h10"/><path d="M12 3v18"/><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>'),
}


def nav() -> str:
    return (
        '<nav class="topnav" aria-label="Site">'
        '<div class="brand"><span class="mark" aria-hidden="true">10-K</span>'
        '<span class="brand-text"><span>Forensic Auditor <span class="dim">· owner earnings &amp; red flags</span></span>'
        f'<span class="byline">by <b>{AUTHOR}</b></span></span></div>'
        '<div class="navlinks"><a href="#leaderboard">Leaderboard</a><a href="#how-it-works">How it works</a>'
        '<a href="#methodology">Methodology</a>'
        f'<a class="pill-link" href="{GITHUB_URL}" target="_blank" rel="noopener">GitHub ↗</a></div></nav>'
    )


def hero_copy() -> str:
    return (
        '<div class="eyebrow">Free · Open source · Live SEC data</div>'
        '<div class="hero-h1" role="heading" aria-level="1">Find out if a company\'s profit is '
        '<span class="accent">real cash</span>.</div>'
        '<p class="hero-lede">Buffett\'s owner earnings, Sloan\'s accruals test and a quote-by-quote read of the '
        'latest 10-K or 20-F, for any US-listed company, foreign ones included. No account, no API key.</p>'
    )


def chip_logo_css(logos: dict[str, str], key_prefix: str, light: set | None = None) -> str:
    """Company logos on chip buttons: a white tile behind each logo so dark marks stay visible (a dark tile for a
    white logo)."""
    rules = []
    for sym, url in logos.items():
        if not url:
            continue
        sel = f".st-key-{key_prefix}_{re.sub(r'[^A-Za-z0-9_-]', '', sym)} button"
        tile = LOGO_DARK_TILE if light and sym in light else "#fff"
        rules.append(f"{sel} {{padding-left:36px !important; background-image:url({url}), linear-gradient({tile},{tile}) !important;"
                     f"background-size:16px 16px, 22px 22px !important; background-position:12px center, 9px center !important;"
                     f"background-repeat:no-repeat !important;}}")
    return "<style>" + "".join(rules) + "</style>" if rules else ""


LOGO_DARK_TILE = "#0F172A"


def is_light_logo(png: bytes) -> bool:
    """True for a white logo on a transparent background (Coca-Cola's, Disney's and Visa's on the logo service),
    which disappears on a white tile. A logo drawn on its own white square (Apple's) is not light."""
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(png)).convert("RGBA").resize((32, 32))
        px = list(im.getdata())
        clear = sum(1 for p in px if p[3] < 40)
        solid = [p for p in px if p[3] >= 40]
        if not solid or clear < 0.2 * len(px):
            return False
        lum = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b, _ in solid) / len(solid)
        return lum > 215
    except Exception:
        return False


def logo_tag(url: str | None, name: str, cls: str, light: bool = False) -> str:
    if url:
        # a background instead of <img>: if the logo fails to load, the tile stays plain; white logos get a dark tile
        bg = LOGO_DARK_TILE if light else "#fff"
        return (f'<div class="{cls}{" dark" if light else ""}" aria-hidden="true" style="background:{bg} url(\'{e(url)}\') '
                f'center/contain no-repeat; background-origin:content-box"></div>')
    initial = re.sub(r"^the\s+", "", (name or "?").strip(), flags=re.I)[:1].upper()
    return f'<div class="{cls}" aria-hidden="true">{e(initial)}</div>'


def sparkline(values: list[float], uid: str) -> str:
    vals = [v for v in values if v == v]
    if len(vals) < 2:
        return '<svg class="spark" aria-hidden="true"></svg>'
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    w, h = 200, 42
    pts = [(i * w / (len(vals) - 1), h - 3 - (v - lo) / span * (h - 6)) for i, v in enumerate(vals)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    color = "#0E66F0"  # neutral: the day's move is shown in green/red beside the price
    area = f"0,{h} {line} {w},{h}"
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" '
            f'aria-label="One-month price trend, {"up" if vals[-1] >= vals[0] else "down"} over the month">'
            f'<defs><linearGradient id="g{uid}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="{color}" stop-opacity=".18"/>'
            f'<stop offset="1" stop-color="{color}" stop-opacity="0"/></linearGradient></defs>'
            f'<polygon points="{area}" fill="url(#g{uid})"/>'
            f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="1.8" vector-effect="non-scaling-stroke"/></svg>')


def stock_card(sym: str, name: str, logo: str | None, quote: dict | None, light: bool = False) -> str:
    top = (f'<div class="sc-top">{logo_tag(logo, name, "logo", light)}<div style="min-width:0">'
           f'<div class="sc-tick">{e(sym)}</div><div class="sc-name">{e(name)}</div></div></div>')
    if not quote:
        return top + '<div class="sc-row"><div class="note">Price unavailable right now</div></div>'
    chg = quote["change"]
    cls, arrow = ("up", "▲") if chg >= 0 else ("down", "▼")
    return (top + f'<div class="sc-row"><div class="sc-price">${quote["price"]:,.2f}</div>'
            f'<div class="{cls}">{arrow} {abs(chg):.2%}</div></div>' + sparkline(quote["series"], sym))


def lb_loading(done: int, total: int, partial: bool = False) -> str:
    pct = round(100 * done / total) if total else 0
    if partial:  # the table is already showing the companies scored so far
        msg = (f"Scoring all {total} companies with the same tests as a full audit: {done} done. The table fills in "
               "as they finish, and the order can still change until they're all in.")
    else:
        msg = (f"Scoring {total} companies with the same tests as a full audit ({done} of {total} done). This only "
               "happens after the site restarts or the score model changes; then it stays ready for everyone.")
    return (f'<div class="lb-load" role="status">{msg}<div class="track"><i style="width:{max(pct, 3)}%"></i></div>'
            '</div>')


def leaderboard_table(items: list[dict]) -> str:
    """Ranked companies: rank, logo and name (linking to the full audit), score with a bar, verdict, cash backing,
    red/amber flags and owner-earnings yield. Colour is never the only signal: the band is written next to the bar."""
    rows = []
    for it in items:
        band = ("Strong" if it["score"] >= 8 else "Solid" if it["score"] >= 6 else "Mixed" if it["score"] >= 4
                else "Weak")
        rows.append(
            f'<tr><td class="rk">{it["rank"]}</td>'
            f'<td><div class="lb-co">{logo_tag(it["logo"], it["name"], "logo", it.get("light", False))}<div style="min-width:0">'
            f'<a href="{e(it["link"])}" target="_top">{e(it["ticker"])}</a> '
            f'<span class="sub">{e(it["name"])} · {e(it["group"])}</span></div></div></td>'
            f'<td><div class="lb-sc"><b>{it["score"]:.1f}</b><span class="lb-bar" aria-hidden="true">'
            f'<i class="{band}" style="width:{it["score"] * 10:.0f}%"></i></span><span class="lb-band">{band}</span></div></td>'
            f'<td><span class="pill {e(it["level"])}">{e(it["head"])}</span></td>'
            f'<td class="num">{e(it["cash"])}</td><td class="num">{e(it["flags"])}</td>'
            f'<td class="num">{e(it["yield"])}</td></tr>')
    head = ("<tr><th>#</th><th>Company</th><th>Score / 10</th><th>Verdict</th><th>Cash backing</th>"
            "<th>Red / amber</th><th>Owner-earnings yield</th></tr>")
    if not rows:
        rows = ['<tr><td colspan="7" class="muted">No companies scored in this group yet.</td></tr>']
    return f'<div class="lbwrap"><table class="lb"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table></div>'


def sector_mix(mix: dict[str, float], weighted: bool = False) -> str:
    """A portfolio's sectors as one stacked bar with a legend, by weight when amounts were given, else by count."""
    tot = sum(mix.values())
    if not tot:
        return ""
    items = sorted(mix.items(), key=lambda kv: -kv[1])
    shades = ["#0E66F0", "#5AA2FF", "#0A1120", "#7C8DA6", "#A9C8FF", "#334155", "#CBD5E1", "#1E3A8A", "#94A3B8",
              "#60A5FA", "#475569", "#E2E8F0"]
    bar = "".join(f'<i style="width:{v / tot * 100:.2f}%;background:{shades[i % len(shades)]}" title="{e(k)}"></i>'
                  for i, (k, v) in enumerate(items))
    leg = "".join(f'<span><i style="background:{shades[i % len(shades)]}"></i>{e(k)} <b>{v / tot:.0%}</b></span>'
                  for i, (k, v) in enumerate(items))
    top_k, top_v = items[0]
    warn = ("" if top_v / tot <= 0.5 else
            f'<div class="note">All of it is in one sector ({e(top_k)}), so one industry\'s bad year hits the lot.</div>'
            if len(items) == 1 else
            f'<div class="note">More than half of the portfolio is in one sector ({e(top_k)}), so one industry\'s '
            'bad year hits most of it.</div>')
    return (f'<div class="mix"><div class="mix-h">Sector mix {"by amount held" if weighted else "by number of holdings"}'
            f'</div><div class="mix-bar" role="img" aria-label="Sector mix">{bar}</div><div class="mix-leg">{leg}</div>'
            f'</div>{warn}')


def portfolio_table(items: list[dict], weighted: bool = False) -> str:
    """The portfolio check: one row per holding, weakest first, with its biggest issue spelled out. Banks, REITs
    and insurers carry their own score (marked); a company that couldn't be checked says why."""
    def pct(v):
        return "–" if v is None or v != v else f"{v:.1%}" if abs(v) < 0.1 else f"{v:.0%}"
    rows = []
    for i, it in enumerate(items, 1):
        co = (f'<div class="lb-co">{logo_tag(it["logo"], it["name"], "logo", it.get("light", False))}'
              f'<div style="min-width:0"><a href="{e(it["link"])}" target="_top">{e(it["ticker"])}</a> '
              f'<span class="sub">{e(it["name"])}</span></div></div>')
        wcell = (f'<td class="num">{it["weight"]:.1f}%</td>' if weighted and it.get("weight") is not None
                 else '<td class="num">–</td>' if weighted else "")
        if it.get("error"):
            rows.append(f'<tr><td class="rk">{i}</td><td>{co}</td>{wcell}<td colspan="6" class="muted">'
                        f'{e(it["error"])}</td></tr>')
            continue
        sc = it["score"]
        if sc is None:
            score = '<span class="muted">not scored</span>'
        else:
            band = "Strong" if sc >= 8 else "Solid" if sc >= 6 else "Mixed" if sc >= 4 else "Weak"
            kind = "" if it["kind"] in (None, "main") else f'<span class="lb-band">{e(it["kind"])} score</span>'
            score = (f'<div class="lb-sc"><b>{sc:.1f}</b><span class="lb-bar" aria-hidden="true"><i class="{band}" '
                     f'style="width:{sc * 10:.0f}%"></i></span><span class="lb-band">{band}</span>{kind}</div>')
        main = it["kind"] in (None, "main")
        issue = e(it["issue"]) if it["issue"] else '<span class="muted">–</span>'
        rows.append(
            f'<tr><td class="rk">{i}</td><td>{co}</td>{wcell}<td>{score}</td>'
            f'<td><span class="pill {e(it["level"])}">{e(it["head"]) or "–"}</span></td><td>{issue}</td>'
            f'<td class="num">{pct(it["cash"]) if main else "–"}</td><td class="num">{e(it["flags"] or "–")}</td>'
            f'<td class="num">{pct(it["yield"]) if main else "–"}</td></tr>')
    head = ("<tr><th>#</th><th>Company</th>" + ("<th>Weight</th>" if weighted else "") +
            "<th>Score / 10</th><th>Verdict</th><th>Biggest issue</th>"
            "<th>Cash backing</th><th>Red / amber</th><th>Owner-earnings yield</th></tr>")
    return (f'<div class="lbwrap"><table class="lb pf"><thead>{head}</thead><tbody>{"".join(rows)}</tbody>'
            f'</table></div>')


def section_head(kicker: str, title: str, sub: str = "", center: bool = False, anchor: str = "") -> str:
    a = f' id="{anchor}"' if anchor else ""
    return (f'<div class="section{" center" if center else ""}"{a}><div class="kicker">{kicker}</div>'
            f'<div class="section-h">{title}</div>' + (f'<p class="section-sub">{sub}</p>' if sub else "") + "</div>")


def product_cards() -> str:
    cards = [
        ("screenshot-verdict.png", "The verdict, in plain English",
         "Every audit opens with one verdict, a score out of 10 built the same way for every company, and a summary of what matters."),
        ("screenshot-owner-earnings.png", "Profit against real cash",
         "Owner earnings next to GAAP profit for every year, plus a bridge from net income to the cash owners keep."),
        ("screenshot-red-flags.png", "Red flags, explained",
         "Accruals, receivables, inventory, CapEx and stock comp, each with the numbers behind the call."),
    ]
    body = "".join(
        f'<div class="card shot"><div class="frame"><img src="{ASSETS}/{img}" alt="Screenshot: {e(t)}" loading="lazy"></div>'
        f'<div class="body"><div class="card-t">{t}</div><p>{d}</p></div></div>' for img, t, d in cards)
    return section_head("See it in action", "Every company, audited and explained",
                        "Screenshots from a real audit. Search any ticker above to run your own.") + f'<div class="grid3">{body}</div>'


def research_band() -> str:
    items = [
        ("1968", "Altman Z-Score", "Edward Altman combined five balance-sheet ratios into a score that separated "
                                   "companies heading for bankruptcy from healthy ones two years ahead."),
        ("1986", "Owner earnings", "Warren Buffett's Berkshire Hathaway letter defines the cash an owner can take out: "
                                   "net income plus depreciation, minus the spending needed to stay in place."),
        ("1996", "The accruals anomaly", "Richard Sloan showed in The Accounting Review that profits running ahead of "
                                         "cash tend to be followed by weaker earnings and returns."),
        ("1999", "Beneish M-Score", "Messod Beneish found eight ratios that ran higher at companies later caught "
                                    "manipulating earnings, years before the frauds came out."),
        ("2000", "Piotroski F-Score", "Joseph Piotroski's nine pass/fail tests sorted cheap stocks into the ones "
                                      "getting stronger and the ones getting weaker."),
        ("2001", "Maintenance CapEx", "Bruce Greenwald's Value Investing separates spending to grow from spending to "
                                      "stand still, which is fairer to fast-growing companies."),
    ]
    cards = "".join(f'<div class="rcard"><div class="yr">{y}</div><div class="t">{t}</div><p>{d}</p></div>'
                    for y, t, d in items)
    stats = [("Live", "Yahoo Finance + SEC EDGAR"), ("10 yrs", "of as-filed SEC history"),
             ("$0", "no account, no API key"), ("Every", "quote straight from the 10-K")]
    s = "".join(f'<div class="stat"><b>{a}</b><span>{b}</span></div>' for a, b in stats)
    return (f'<div class="research"><div class="kicker">Built on research</div>'
            f'<div class="section-h">Tests with a track record</div>'
            f'<p class="section-sub">Each check comes from published work investors have used for decades, not a black box.</p>'
            f'<div class="grid3">{cards}</div><div class="stats">{s}</div></div>')


def how_it_works() -> str:
    steps = [
        ("Search a company", "Type a ticker like NVDA or a name like Costco. Statements load live from Yahoo Finance, "
                             "with the SEC's own XBRL filings as backup."),
        ("Read the verdict", "Owner earnings, accruals and working-capital tests roll up into one verdict and a "
                             "plain-English summary, with the Beneish, Altman and Piotroski scores as a second opinion."),
        ("Cross-examine the 10-K", "One click pulls the latest annual report. See whether management explains the red "
                                   "flags, what the footnotes hide, and how candid the writing is."),
    ]
    body = "".join(f'<div class="card"><div class="step-n">STEP {i}</div><div class="card-t">{t}</div><p>{d}</p></div>'
                   for i, (t, d) in enumerate(steps, 1))
    return section_head("How it works", "From ticker to verdict in three steps", anchor="how-it-works") + \
        f'<div class="grid3">{body}</div>'


def methodology() -> str:
    cards = [
        ("coins", "", "Owner earnings",
         "<code>NI + D&amp;A − CapEx − ΔWC</code><br>Buffett (1986). Optional Greenwald split strips out growth CapEx: "
         "average PP&amp;E-to-sales × the rise in sales."),
        ("gauge", "amber", "Accruals ratio",
         "<code>(NI − OCF) ÷ avg. assets</code><br>Above 5% means profit is outrunning cash, which predicts weaker "
         "future earnings (Sloan, 1996)."),
        ("trend", "amber", "Working-capital bloat",
         "Receivables or inventory growing 5+ points faster than revenue, flagged only when the excess build is at "
         "least 0.5% of revenue."),
        ("flag", "", "CapEx &amp; stock comp",
         "CapEx above 80% of operating cash flow is a red line. Stock comp above 15% of OCF is flagged, since cash "
         "flow adds it back while owners pay through dilution."),
        ("scale", "green", "Owner-earnings yield",
         "<code>Owner earnings ÷ market cap</code><br>Compared with the 10-year Treasury the way Buffett compares a "
         "business to a bond."),
    ]
    body = "".join(f'<div class="card"><div class="ico {c}">{ICON[i]}</div><div class="card-t">{t}</div><p>{d}</p></div>'
                   for i, c, t, d in cards)
    return (section_head("Methodology", "Every test, in one line", anchor="methodology") +
            f'<div class="grid5">{body}</div><p class="note" style="margin-top:14px"><b>The verdict:</b> owner earnings, '
            'accruals and cash divergence decide whether profit is real cash; working capital, CapEx and stock comp are '
            'warnings around it, and only turn the verdict red when a cash test agrees or three fire at once. '
            'The Beneish, Altman and Piotroski scores and the SEC filing record sit alongside as a second opinion. '
            '<b>The score out of 10</b> is built the same way for every company: cash backing 3 points, red-flag '
            'checks 2.5, accruals 1.5, and Beneish, Altman and Piotroski 1 each (a part that can\'t be measured is '
            'left out and the rest scaled up). It never contradicts the verdict: with "concerns" it stays under 4.9, '
            'with a warning under 7.9, and points above 3 (or 6) count for less, so companies still rank. '
            f'Thresholds are adjustable under Settings. Full write-up in the '
            f'<a href="{GITHUB_URL}#readme" target="_blank" rel="noopener">README</a>.</p>')


def footer() -> str:
    credits = " and ".join(f'<a href="{u}" target="_blank" rel="noopener">{n}</a>' for n, u in CREDITS)
    return (
        '<footer class="foot"><div class="cols">'
        '<div><b>10-K Forensic Auditor</b><br>Built by ' + AUTHOR + '</div>'
        '<div>Data: Yahoo Finance &amp; SEC EDGAR<br>Logos: Financial Modeling Prep</div>'
        f'<div><a href="{GITHUB_URL}" target="_blank" rel="noopener">Source code</a><br>'
        '<a href="#methodology">Methodology</a><br>'
        f'Also by me: <a href="{TRADE_RISK_LAB_URL}" target="_blank" rel="noopener">Trade Risk Lab</a></div></div>'
        f'<div class="fine">Educational research tool, not investment advice. Photos by {credits} on Unsplash.</div>'
        '</footer>'
    )


def skeleton(ticker: str) -> str:
    blocks = "".join('<div class="skel" style="height:98px"></div>' for _ in range(4))
    return (
        f'<div class="skel-note" role="status"><span class="spin" aria-hidden="true"></span>'
        f'Pulling {e(ticker)}\'s annual statements…</div>'
        '<div class="skel" style="height:118px"></div>'
        f'<div class="skel-grid">{blocks}</div>'
        '<div class="skel" style="height:300px;margin-top:16px"></div>'
    )


def live_badge(live: bool, text: str) -> str:
    """Green pulsing dot while the market is open, grey once it has closed."""
    return f'<div class="livebadge{" on" if live else ""}"><span class="dot" aria-hidden="true"></span>{e(text)}</div>'


def data_check_line(level: str, text: str) -> str:
    """One line under the header saying whether Yahoo's numbers match the company's SEC filings."""
    return (f'<div class="datacheck {e(level)}"><span class="dot"></span>'
            f'<span><b>Data check.</b> {e(text)}</span></div>')


def ttm_card(title: str, items: list[tuple[str, str]], note: str | None = None, level: str = "gray") -> str:
    """The latest twelve months from the quarterly filings: a strip of figures under the data check."""
    cells = "".join(f'<div class="ttm-cell"><div class="ttm-v">{e(v)}</div><div class="ttm-l">{e(lab)}</div></div>'
                    for v, lab in items)
    foot = f'<div class="ttm-note {e(level)}">{e(note)}</div>' if note else ""
    return f'<div class="ttm"><div class="ttm-h">{e(title)}</div><div class="ttm-row">{cells}</div>{foot}</div>'


def company_header(company: str, ticker: str, tags: list[str], source: str, logo: str | None,
                   price: str | None, change: float | None, sub: str | None,
                   status: str | None = None, live: bool = False, logo_light: bool = False) -> str:
    chips = "".join(f'<span class="tag">{e(t)}</span>' for t in tags if t)
    right = ""
    if price:
        chg = ""
        if change is not None and change == change:
            cls, arrow = ("up", "▲") if change >= 0 else ("down", "▼")
            chg = f'<div class="co-chg {cls}">{arrow} {abs(change):.2%} {"today" if live else "last session"}</div>'
        right = (f'<div class="co-right"><div class="co-price">{e(price)}</div>{chg}'
                 + (f'<div class="co-sub">{e(sub)}</div>' if sub else "")
                 + (live_badge(live, status) if status else "") + "</div>")
    return (
        f'<div class="cohead"><div class="co-left">{logo_tag(logo, company, "co-logo", logo_light)}<div style="min-width:0">'
        f'<div class="coname" role="heading" aria-level="2">{e(company)}</div>'
        f'<div class="cometa"><span class="tag tick">{e(ticker)}</span>{chips}'
        f'<span class="tag">Source: {e(source)}</span></div></div></div>{right}</div>'
    )


def sec(num: str, title: str, anchor: str | None = None) -> str:
    aid = f' id="{e(anchor)}"' if anchor else ""
    return f'<div class="sec"{aid}><span class="num">{num}</span>{e(title)}</div>'


def jump_links(sections: list[tuple[str, str]]) -> str:
    """A row of links to the report's sections, so a long page doesn't have to be scrolled to find one."""
    if len(sections) < 3:
        return ""
    links = "".join(f'<a href="#{e(a)}">{e(name)}</a>' for name, a in sections)
    return f'<nav class="jump" aria-label="On this page"><span>On this page</span>{links}</nav>'


def yoy_strip(d: dict | None) -> str:
    """The latest year against the one before, as a row of small pills: green for a good move, red for one worth a
    look, plain for the rest."""
    if not d or not d.get("items"):
        return ""
    pills = "".join(f'<i class="{e(tone)}">{e(name)} <b>{e(txt)}</b></i>' for name, txt, tone in d["items"])
    return f'<div class="yoy" role="list" aria-label="Latest year against the year before"><span>{e(d["label"])}</span>{pills}</div>'


def verdict_card(level: str, head: str, sub: str, passed: int, total: int, score: dict | None = None,
                 rank: str | None = None) -> str:
    """The verdict, with the company's score out of 10 in the ring (the same scale for every company) and, when
    given, its place on the home-page leaderboard."""
    if level == "gray" or total == 0 or not score:
        lead = ('<div class="v-icon" aria-hidden="true">i</div>' if level == "gray" or total == 0 else
                f'<div class="ring" style="--p:{round(100 * passed / total)}" role="img" '
                f'aria-label="{passed} of {total} checks passed"><div class="rv"><b>{passed}/{total}</b>'
                f'<small>passed</small></div></div>')
        extra = ""
    else:
        sc = score["score"]
        lead = (f'<div class="ring" style="--p:{round(sc * 10)}" role="img" aria-label="Score {sc:.1f} out of 10">'
                f'<div class="rv"><b>{sc:.1f}</b><small>out of 10</small></div></div>')
        extra = (f'<div class="v-score">{e(score["note"])}</div>' if score.get("note") else
                 f'<div class="v-score">{e(score["band"])} · {passed} of {total} checks pass · '
                 f'breakdown under Scores &amp; filings</div>')
        if rank:
            extra += f'<div class="v-rank">{e(rank)}</div>'
    return (f'<div class="verdict v-{level}" role="status">{lead}<div><div class="v-label">Verdict</div>'
            f'<div class="v-head">{e(head)}</div><div class="v-sub">{e(sub)}</div>{extra}</div></div>')


def plain_box(text: str) -> str:
    return (f'<div class="plain"><div class="pi">{ICON["info"]}</div>'
            f'<div><b>In plain English.</b> {e(text)}</div></div>')


def formula() -> str:
    return ('<div class="formula"><b>Owner earnings</b><span class="op">=</span>Net income<span class="op">+</span>'
            'D&amp;A<span class="op">−</span>CapEx<span class="op">−</span>Δ Working capital</div>')


# ---------------------------------------------------------------------------
# Live ticker search (custom component): suggestions with logos as you type
# ---------------------------------------------------------------------------

SEARCH_HTML = """
<div class="tk-root">
  <div class="tk-row">
    <div class="tk-box">
      <span class="tk-ico" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7.5"/><path d="m20.5 20.5-4.2-4.2"/></svg></span>
      <img class="tk-logo" alt="" hidden>
      <input class="tk-input" type="text" autocomplete="off" spellcheck="false" role="combobox"
             aria-expanded="false" aria-autocomplete="list" aria-controls="tk-list" aria-label="Search a company or ticker">
      <kbd class="tk-kbd" aria-hidden="true">/</kbd>
    </div>
    <button class="tk-go" type="button" aria-label="Analyze"><span class="tk-go-t">Analyze</span> <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg></button>
  </div>
  <ul class="tk-list" id="tk-list" role="listbox" hidden></ul>
</div>
"""

SEARCH_CSS = """
.tk-root {position: relative; font-family: inherit; --h: 56px;}
.tk-root.compact {--h: 46px;}
.tk-row {display: flex; gap: 10px; align-items: stretch;}
.tk-box {flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; height: var(--h); padding: 0 12px 0 14px;
  border-radius: 10px; background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.24);
  transition: border-color .2s, box-shadow .2s, background .2s;}
.tk-box:focus-within {border-color: #5AA2FF; box-shadow: 0 0 0 3px rgba(90,162,255,.25); background: rgba(255,255,255,.11);}
.tk-ico {color: rgba(255,255,255,.6); display: grid; place-items: center; flex: none;}
.tk-logo {width: 26px; height: 26px; border-radius: 6px; background: #fff; padding: 2px; object-fit: contain; flex: none;}
.tk-input {flex: 1; min-width: 0; background: transparent; border: 0; outline: 0; color: #fff; font: inherit;
  font-size: 1.03rem; letter-spacing: .01em;}
.compact .tk-input {font-size: .95rem;}
.tk-input::placeholder {color: rgba(255,255,255,.55);}
.tk-kbd {font: 600 .72rem/1 inherit; color: rgba(255,255,255,.55); border: 1px solid rgba(255,255,255,.25);
  border-radius: 5px; padding: 3px 7px; flex: none;}
.tk-go {flex: none; height: var(--h); padding: 0 24px; border-radius: 10px; border: 0; background: #0E66F0; color: #fff;
  font: inherit; font-weight: 650; font-size: .95rem; display: flex; align-items: center; justify-content: center; gap: 8px;
  cursor: pointer; transition: background .2s, transform .15s, box-shadow .2s;}
.tk-go:hover {background: #0A55CC; transform: translateY(-1px); box-shadow: 0 8px 20px -10px rgba(14,102,240,.8);}
.tk-go:focus-visible {outline: 3px solid #5AA2FF; outline-offset: 2px;}
.tk-list {box-sizing: border-box; position: absolute; left: 0; top: calc(var(--h) + 8px); z-index: 1000; margin: 0; padding: 6px; list-style: none;
  background: #fff; border: 1px solid #E3E8EF; border-radius: 12px; box-shadow: 0 24px 60px -18px rgba(15,23,42,.5);
  max-height: 440px; overflow-y: auto; animation: tkIn .14s ease-out both;}
@keyframes tkIn {from {opacity: 0; transform: translateY(-4px);} to {opacity: 1; transform: none;}}
.tk-head {font-size: .68rem; font-weight: 800; letter-spacing: .12em; text-transform: uppercase; color: #5B6B7F;
  padding: 8px 10px 6px;}
.tk-opt {display: flex; align-items: center; gap: 12px; padding: 8px 10px; border-radius: 8px; cursor: pointer; color: #0F172A;}
.tk-opt[aria-selected="true"] {background: #EEF4FF;}
.tk-lg {width: 34px; height: 34px; border-radius: 8px; border: 1px solid #E3E8EF; background: #fff; display: grid;
  place-items: center; flex: none; overflow: hidden; font-weight: 800; color: #334155; font-size: .86rem;}
.tk-lg img {width: 26px; height: 26px; object-fit: contain;}
.tk-lg.dark, .tk-logo.dark {background: #0F172A; border-color: #0F172A;}
.tk-score {flex: none; font-weight: 700; font-size: 12px; line-height: 1; padding: 4px 7px; border-radius: 999px;
  color: #fff; font-variant-numeric: tabular-nums; margin-left: 6px;}
.tk-score.Strong {background: #039855;} .tk-score.Solid {background: #1570EF;} .tk-score.Mixed {background: #DC6803;}
.tk-score.Weak {background: #D92D20;}
.tk-t {font-weight: 800; min-width: 58px; font-size: .92rem; letter-spacing: .01em;}
.tk-t mark, .tk-n mark {background: none; color: #0E66F0;}
.tk-n {color: #5B6B7F; font-size: .9rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0;}
.tk-arrow {color: #0E66F0; opacity: 0; flex: none; font-weight: 700;}
.tk-opt[aria-selected="true"] .tk-arrow {opacity: 1;}
.tk-empty {padding: 12px 10px; color: #5B6B7F; font-size: .9rem;}
/* Compare boxes sit on the light page: a plain white field, no Analyze button, no "/" hint */
.tk-root.pick .tk-box {background: #fff; border-color: #CBD5E1;}
.tk-root.pick .tk-box:focus-within {background: #fff; border-color: #0E66F0; box-shadow: 0 0 0 3px rgba(14,102,240,.15);}
.tk-root.pick .tk-ico {color: #64748B;}
.tk-root.pick .tk-input {color: #0F172A; font-weight: 600;}
.tk-root.pick .tk-input::placeholder {color: #94A3B8; font-weight: 400;}
.tk-root.pick .tk-go, .tk-root.pick .tk-kbd {display: none;}
.tk-root.pick .tk-logo {border: 1px solid #E3E8EF;}
@media (max-width: 640px) {.tk-row {flex-direction: column;} .tk-kbd {display: none;} .tk-list {top: calc(var(--h) + 8px);}
  .tk-root.compact .tk-row {flex-direction: row;} .tk-root.compact .tk-go {padding: 0 15px;}
  .tk-root.compact .tk-go-t {display: none;} .tk-root.compact .tk-list {top: calc(var(--h) + 6px);}}
@media (prefers-reduced-motion: reduce) {.tk-list, .tk-go {animation: none; transition: none;}}
"""

SEARCH_JS = """
export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const d = data || {};
  if (Array.isArray(d.list) && d.list.length) window.__tkList = d.list;
  else if (!window.__tkList && (window.__tkAsked || 0) < 3
           && !(window.__tkAskAt && Date.now() - window.__tkAskAt < 4000)) {
    // On a visit's first page the full list arrives at the end of the page in a hidden element ("defer"): wait
    // for it, and only ask the server if it hasn't come. Several boxes can share one page: one asks for all.
    window.__tkAsked = (window.__tkAsked || 0) + 1;
    window.__tkAskAt = Date.now();
    setTimeout(() => { if (!window.__tkList) setTriggerValue('need', Date.now()); }, d.defer ? 6000 : 30);
  }
  let list = window.__tkList || d.popular || [];
  const popular = d.popular || [];
  const scores = (d.scores && typeof d.scores === 'object') ? d.scores : {};
  const root = parentElement.querySelector('.tk-root');
  const box = root.querySelector('.tk-box');
  const input = root.querySelector('.tk-input');
  const logo = root.querySelector('.tk-logo');
  const ico = root.querySelector('.tk-ico');
  const go = root.querySelector('.tk-go');
  const ul = root.querySelector('.tk-list');
  root.classList.toggle('compact', !!d.compact);
  root.classList.toggle('pick', d.mode === 'pick');
  if (d.mode === 'pick') input.setAttribute('aria-label', d.placeholder || 'Pick a company');
  input.placeholder = d.placeholder || 'Search a company or ticker';
  const LOGO = (t) => 'https://financialmodelingprep.com/image-stock/' + encodeURIComponent(t) + '.png';
  let bySymbol = new Map(list.map((r) => [r[0], r[1]]));
  function fresh() {  // another box on the page may have received the full list after this one was drawn
    if (window.__tkList && list !== window.__tkList) { list = window.__tkList; bySymbol = new Map(list.map((r) => [r[0], r[1]])); }
  }
  let results = [], active = -1;
  const ac = new AbortController(), on = (el, ev, fn) => el.addEventListener(ev, fn, { signal: ac.signal });

  function search(raw) {
    fresh();
    const q = raw.trim().toLowerCase();
    if (!q) return [];
    const qc = q.replace(/[^a-z0-9]/g, '');  // 'coca cola' finds 'Coca-Cola': spaces and punctuation don't count
    const hits = [];
    for (let i = 0; i < list.length; i++) {  // ~8,000 rows: a full pass per keystroke is well under 1 ms
      const t = list[i][0], n = list[i][1], tl = t.toLowerCase(), nl = n.toLowerCase();
      let s = -1;
      if (tl === q) s = 0;
      else if (tl.startsWith(q) || nl.startsWith(q) || (qc.length > 2 && nl.replace(/[^a-z0-9]/g, '').startsWith(qc))) s = 1;
      else if ((' ' + nl).includes(' ' + q)) s = 3; else if (q.length > 2 && nl.includes(q)) s = 4;
      if (s >= 0) hits.push([s, i, t, n]);
    }
    hits.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    return hits.slice(0, 8).map((h) => [h[2], h[3]]);
  }

  // Companies this browser looked at recently, kept between visits (Alpha Spread's "Recently viewed"), shown
  // above the popular ones when the box is empty. Browser storage can be missing or blocked: then there are none.
  const RKEY = 'tk_recent_v1';
  function getRecent() {
    try { const v = JSON.parse(localStorage.getItem(RKEY) || '[]');
      return Array.isArray(v) ? v.filter((x) => typeof x === 'string' && /^[A-Z.\\-]{1,10}$/.test(x)).slice(0, 6) : []; }
    catch (e) { return []; }
  }
  function addRecent(t) {
    try { localStorage.setItem(RKEY, JSON.stringify([t, ...getRecent().filter((x) => x !== t)].slice(0, 6))); }
    catch (e) { /* private mode or storage blocked */ }
  }
  if (d.current) addRecent(String(d.current).toUpperCase());

  function marked(text, q) {
    const span = document.createElement('span');
    const i = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1;
    if (i < 0) { span.textContent = text; return span; }
    span.append(text.slice(0, i));
    const m = document.createElement('mark'); m.textContent = text.slice(i, i + q.length); span.append(m);
    span.append(text.slice(i + q.length));
    return span;
  }

  // White logos on transparent backgrounds (Coca-Cola, Disney, Visa) vanish on a white tile: check each one once
  // in a small canvas and give it a dark tile instead.
  const LIGHT = new Map();
  function markLight(img, el, t) {
    const apply = (v) => el.classList.toggle('dark', !!v);
    if (LIGHT.has(t)) { apply(LIGHT.get(t)); return; }
    img.addEventListener('load', () => {
      let v = false;
      try {
        const c = document.createElement('canvas'); c.width = c.height = 32;
        const x = c.getContext('2d'); x.drawImage(img, 0, 0, 32, 32);
        const d = x.getImageData(0, 0, 32, 32).data;
        let clear = 0, n = 0, lum = 0;
        for (let i = 0; i < d.length; i += 4) {
          if (d[i + 3] < 40) { clear++; continue; }
          n++; lum += 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
        }
        v = n > 0 && clear >= 0.2 * (d.length / 4) && lum / n > 215;
      } catch (e) { v = false; }
      LIGHT.set(t, v);
      if (img.dataset.t === t) apply(v);
    }, { once: true });
  }

  function logoTile(t, n) {
    const tile = document.createElement('span'); tile.className = 'tk-lg';
    const img = document.createElement('img'); img.alt = ''; img.loading = 'lazy'; img.crossOrigin = 'anonymous';
    img.dataset.t = t; markLight(img, tile, t); img.src = LOGO(t);
    img.onerror = () => { tile.textContent = (n || t).replace(/^the\\s+/i, '').charAt(0).toUpperCase(); };
    tile.appendChild(img);
    return tile;
  }

  const VS = /^\\s*([A-Za-z0-9&'.\\- ]{1,40}?)\\s+(?:vs\\.?|v\\.?|versus)\\s+([A-Za-z0-9&'.\\- ]{1,40}?)\\s*$/i;
  const PICK = d.mode === 'pick';  // a compare box: picking fills it instead of opening the report
  const side = (x) => { x = x.trim().replace(/\\s+/g, ' '); return /^[A-Za-z]{1,5}([.\\-][A-Za-z]{1,2})?$/.test(x) ? x.toUpperCase() : x; };

  function render() {
    const q = input.value.trim();
    const vs = PICK ? null : q.match(VS);
    if (vs) {  // 'AAPL vs MSFT': a head-to-head, not a company search
      results = []; ul.textContent = '';
      const li = document.createElement('li'); li.className = 'tk-empty'; li.setAttribute('role', 'presentation');
      li.textContent = 'Press Enter to compare ' + side(vs[1]) + ' and ' + side(vs[2]) + ' head to head.';
      ul.appendChild(li); ul.hidden = false; input.setAttribute('aria-expanded', 'true');
      return;
    }
    fresh();
    const rec = q ? [] : getRecent().filter((t) => t !== String(d.current || '').toUpperCase())
      .map((t) => [t, bySymbol.get(t) || t]).slice(0, 4);
    results = q ? search(q) : [...rec, ...popular.filter((p) => !rec.some((r) => r[0] === p[0]))].slice(0, 8);
    ul.textContent = '';
    if (!q && !results.length) { close(); return; }
    const head = document.createElement('li'); head.className = 'tk-head'; head.setAttribute('role', 'presentation');
    head.textContent = q ? 'Companies' : (rec.length ? 'Recently viewed' : 'Popular'); ul.appendChild(head);
    if (!results.length) {
      const li = document.createElement('li'); li.className = 'tk-empty'; li.setAttribute('role', 'presentation');
      li.textContent = 'No match in the US list. Press Enter to search by name.'; ul.appendChild(li);
    }
    results.forEach(([t, n], i) => {
      if (!q && rec.length && i === rec.length) {
        const h2 = document.createElement('li'); h2.className = 'tk-head'; h2.setAttribute('role', 'presentation');
        h2.textContent = 'Popular'; ul.appendChild(h2);
      }
      const li = document.createElement('li');
      li.className = 'tk-opt'; li.id = 'tk-opt-' + i; li.setAttribute('role', 'option');
      li.setAttribute('aria-selected', i === active ? 'true' : 'false');
      const tt = document.createElement('span'); tt.className = 'tk-t'; tt.appendChild(marked(t, q));
      const nn = document.createElement('span'); nn.className = 'tk-n'; nn.appendChild(marked(n, q));
      const ar = document.createElement('span'); ar.className = 'tk-arrow'; ar.textContent = '\\u2192';
      li.append(logoTile(t, n), tt, nn);
      const sc = scores[t];
      if (sc) {  // its leaderboard score, so people see the result before they open it
        const b = document.createElement('span'); b.className = 'tk-score ' + sc[1];
        b.textContent = Number(sc[0]).toFixed(1); b.title = sc[1] + ': ' + Number(sc[0]).toFixed(1) + ' out of 10';
        li.append(b);
      }
      li.append(ar);
      li.addEventListener('mousedown', (e) => { e.preventDefault(); pick(t); });
      li.addEventListener('mousemove', () => { if (active !== i) { active = i; paint(); } });
      ul.appendChild(li);
    });
    ul.style.width = box.offsetWidth + 'px';
    ul.hidden = false; input.setAttribute('aria-expanded', 'true');
  }

  function paint() {
    ul.querySelectorAll('.tk-opt').forEach((li, i) => li.setAttribute('aria-selected', i === active ? 'true' : 'false'));
    if (active >= 0) { input.setAttribute('aria-activedescendant', 'tk-opt-' + active);
      const el = ul.querySelector('#tk-opt-' + active); if (el) el.scrollIntoView({ block: 'nearest' }); }
    else input.removeAttribute('aria-activedescendant');
  }

  function close() { ul.hidden = true; active = -1; input.setAttribute('aria-expanded', 'false'); }

  function showLogo() {
    fresh();
    const t = input.value.trim().toUpperCase();
    if (t && bySymbol.has(t)) {
      logo.onerror = () => { logo.hidden = true; ico.hidden = false; };
      logo.crossOrigin = 'anonymous'; logo.dataset.t = t; logo.classList.remove('dark'); markLight(logo, logo, t);
      logo.src = LOGO(t); logo.hidden = false; ico.hidden = true;
    } else { logo.hidden = true; ico.hidden = false; }
  }

  function pick(t) { input.value = t; showLogo(); close(); addRecent(t); setTriggerValue('picked', t); }

  function submit() {
    const q0 = input.value.trim();
    if (!PICK && VS.test(q0)) { close(); return setTriggerValue('submitted', q0); }
    if (active >= 0 && results[active]) return pick(results[active][0]);
    const q = input.value.trim();
    if (!q) { input.focus(); return; }
    const exact = bySymbol.has(q.toUpperCase()) ? q.toUpperCase() : null;
    if (exact) return pick(exact);
    if (results.length) return pick(results[0][0]);
    close(); setTriggerValue('submitted', q);
  }

  on(input, 'input', () => { active = -1; showLogo(); render(); });
  on(input, 'focus', () => render());
  on(input, 'blur', () => setTimeout(close, 120));
  on(input, 'keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (ul.hidden) render(); active = Math.min(active + 1, results.length - 1); paint(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); active = Math.max(active - 1, -1); paint(); }
    else if (e.key === 'Enter') { e.preventDefault(); submit(); }
    else if (e.key === 'Escape') { close(); input.blur(); }
  });
  on(go, 'click', () => submit());
  on(window, 'resize', () => { if (!ul.hidden) ul.style.width = box.offsetWidth + 'px'; });
  on(document, 'keydown', (e) => {
    const tag = (e.target && e.target.tagName) || '';
    if (e.key === '/' && !['INPUT', 'TEXTAREA'].includes(tag) && !e.target.isContentEditable && d.shortcut) {
      e.preventDefault(); input.focus();
    }
  });
  if (PICK) {  // show the pick the server holds (it changes when the page's pair changes), not over typing
    const v = d.value || '';
    if (root.dataset.v !== v) { input.value = v; root.dataset.v = v; }
  }
  showLogo();
  return () => ac.abort();
}
"""


# "My portfolio", kept in the visitor's own browser (localStorage), never on the server: the portfolio page saves
# the list it just checked, the home page offers it back, and each report has an "Add to my portfolio" button.
PFMEM_HTML = '<div class="pfm"></div>'
PFMEM_CSS = """
.pfm {font-family: Inter, system-ui, sans-serif; font-size: .9rem; color: var(--text, #0F172A);}
.pfm:empty {display: none;}
.pfm .card {display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; background: #fff;
  border: 1px solid var(--line, #E3E8EF); border-radius: 12px; padding: 12px 14px; margin: 4px 0 2px;}
.pfm .lab {color: var(--muted, #5B6B7F); font-weight: 600; font-size: .78rem; text-transform: uppercase;
  letter-spacing: .06em;}
.pfm .list {flex: 1 1 220px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-weight: 600;}
.pfm button {font: inherit; font-weight: 600; cursor: pointer; border-radius: 8px; padding: 7px 14px;
  border: 1px solid var(--blue, #0E66F0); background: var(--blue, #0E66F0); color: #fff;}
.pfm button:hover {background: var(--blue-d, #0A55CC);}
.pfm button.ghost {background: #fff; color: var(--blue, #0E66F0);}
.pfm button.ghost:hover {background: #F1F6FF;}
.pfm button.link {border: 0; background: none; color: var(--muted, #5B6B7F); padding: 7px 4px; font-weight: 500;}
.pfm button.link:hover {color: var(--text, #0F172A); text-decoration: underline;}
.pfm .ok {color: var(--g, #0F9F6E); font-weight: 600;}
.pfm .row {display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px;}
"""
PFMEM_JS = """
export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const d = data || {}, KEY = 'tk_pf_v1', MAX = 15;
  const root = parentElement.querySelector('.pfm');
  const get = () => { try { return String(localStorage.getItem(KEY) || ''); } catch (e) { return ''; } };
  const put = (v) => { try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch (e) {} };
  const items = (v) => v.split(',').map((x) => x.trim()).filter(Boolean);
  const name = (x) => x.split(':')[0].toUpperCase();
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const open = (v) => setTriggerValue('open', v + '|' + Date.now());
  if (d.mode === 'save') {  // the portfolio page: remember what was just checked
    if (d.v) put(String(d.v));
    root.innerHTML = '';
    return;
  }
  if (d.mode === 'offer') {  // the home page: offer the saved list back
    const v = get(), L = items(v);
    if (!L.length) { root.innerHTML = ''; return; }
    const shown = L.slice(0, 6).map(name).join(', ') + (L.length > 6 ? ' +' + (L.length - 6) + ' more' : '');
    root.innerHTML = '<div class="card"><span class="lab">Your portfolio</span><span class="list" title="' +
      esc(L.map(name).join(', ')) + '">' + esc(shown) + '</span><button class="go">Check it again</button>' +
      '<button class="link forget" title="Remove it from this browser">Forget</button></div>';
    root.querySelector('.go').onclick = () => open(get());
    root.querySelector('.forget').onclick = () => { put(''); root.innerHTML = ''; };
    return;
  }
  if (d.mode === 'add') {  // a report: add this company to the saved list
    const t = String(d.t || '').toUpperCase();
    const draw = () => {
      const L = items(get()), has = L.some((x) => name(x) === t);
      if (has) {
        root.innerHTML = '<div class="row"><span class="ok">✓ In your portfolio</span>' +
          '<button class="ghost open">Open my portfolio (' + L.length + ')</button></div>';
        root.querySelector('.open').onclick = () => open(get());
      } else if (L.length >= MAX) {
        root.innerHTML = '<div class="row"><span class="lab">Your portfolio is full (' + MAX + ')</span>' +
          '<button class="ghost open">Open it</button></div>';
        root.querySelector('.open').onclick = () => open(get());
      } else {
        root.innerHTML = '<div class="row"><button class="ghost add">+ Add ' + esc(t) + ' to my portfolio</button>' +
          (L.length ? '<button class="link open">Open my portfolio (' + L.length + ')</button>' : '') + '</div>';
        root.querySelector('.add').onclick = () => { put(items(get()).concat([t]).join(',')); draw(); };
        const o = root.querySelector('.open'); if (o) o.onclick = () => open(get());
      }
    };
    draw();
  }
}
"""
