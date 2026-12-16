"""
Look and feel for the 10-K Forensic Auditor: one stylesheet plus small HTML builders.

Every animation is decorative and switched off for people who ask their OS for reduced motion.
Colour is never the only signal: verdicts, flags and rings always carry text too.
"""
from __future__ import annotations

import html
import re

GITHUB_URL = "https://github.com/HrishabBhatia/10k-forensic-auditor"

CSS = """
<style>
@property --p {syntax: '<number>'; inherits: false; initial-value: 0;}
:root {
  --bg:#0B0F14; --card:#10161E; --panel:rgba(255,255,255,.028); --line:rgba(255,255,255,.08);
  --line2:rgba(255,255,255,.15); --text:#E6EDF3; --muted:#93A1B3; --soft:#C9D4E0;
  --g:#3DDC97; --b:#5AA9E6; --a:#FFB547; --r:#FF6B6B; --ease:cubic-bezier(.2,.8,.2,1);
}
.stApp {
  background:
    radial-gradient(900px 480px at 8% -6%, rgba(61,220,151,.10), transparent 62%),
    radial-gradient(820px 460px at 96% -4%, rgba(90,169,230,.09), transparent 60%),
    var(--bg) !important;
}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stDecoration"] {display: none;}
.block-container {max-width: 1220px; padding-top: 3.6rem; padding-bottom: 2rem;}

/* ---------- motion ---------- */
@keyframes fadeUp {from {opacity:0; transform:translateY(14px);} to {opacity:1; transform:none;}}
@keyframes fadeDown {from {opacity:0; transform:translateY(-10px);} to {opacity:1; transform:none;}}
@keyframes shine {to {background-position: 200% center;}}
@keyframes ping {0% {box-shadow:0 0 0 0 rgba(61,220,151,.7);} 80%,100% {box-shadow:0 0 0 9px rgba(61,220,151,0);}}
@keyframes sweep {from {transform:translateX(-110%);} to {transform:translateX(110%);}}
@keyframes shimmer {0% {background-position:100% 50%;} 100% {background-position:0 50%;}}
@keyframes spin {to {transform: rotate(360deg);}}
@keyframes ringfill {from {--p: 0;}}
@keyframes pulse {0%,100% {box-shadow:0 0 0 0 rgba(255,107,107,.7);} 50% {box-shadow:0 0 0 7px rgba(255,107,107,0);}}
@keyframes drift {from {transform: translate3d(-3%, -2%, 0) scale(1);} to {transform: translate3d(3%, 2%, 0) scale(1.08);}}

/* ---------- top nav ---------- */
.topnav {display:flex; align-items:center; justify-content:space-between; gap:16px; padding:0 2px 10px;
         animation: fadeDown .6s var(--ease) both;}
.brand {display:flex; align-items:center; gap:10px; font-weight:750; font-size:1.02rem; letter-spacing:-.01em; color:var(--text);}
.brand .mark {height:32px; padding:0 9px; border-radius:10px; display:grid; place-items:center; flex:none;
              background:linear-gradient(135deg,#3DDC97,#5AA9E6); color:#06120C; font-weight:900; font-size:.8rem;
              box-shadow:0 8px 22px -8px rgba(61,220,151,.7);}
.brand .dim {color:var(--muted); font-weight:500;}
.navlinks {display:flex; align-items:center; gap:22px; font-size:.9rem;}
.navlinks a {color:var(--muted) !important; text-decoration:none !important; transition:color .2s;}
.navlinks a:hover {color:var(--text) !important;}
.navlinks a.pill-link {border:1px solid var(--line2); padding:7px 14px; border-radius:999px; transition:border-color .2s, color .2s;}
.navlinks a.pill-link:hover {border-color:rgba(61,220,151,.6); color:var(--g) !important;}
@media (max-width: 640px) {.navlinks a:not(.pill-link) {display:none;} .brand .dim {display:none;}}

/* ---------- hero ---------- */
.hero {position:relative; text-align:center; padding:40px 0 22px;}
.hero::before {content:""; position:absolute; inset:-40px -10% auto; height:420px; z-index:-1; pointer-events:none;
               background: radial-gradient(420px 240px at 30% 40%, rgba(61,220,151,.16), transparent 70%),
                           radial-gradient(420px 240px at 70% 30%, rgba(90,169,230,.14), transparent 70%);
               filter: blur(10px); animation: drift 14s ease-in-out infinite alternate;}
.eyebrow {display:inline-flex; gap:9px; align-items:center; font-size:.8rem; font-weight:600; color:#BFEFD9;
          background:rgba(61,220,151,.08); border:1px solid rgba(61,220,151,.28); padding:6px 14px; border-radius:999px;
          animation: fadeUp .6s .05s var(--ease) both;}
.eyebrow .dot {width:7px; height:7px; border-radius:50%; background:var(--g); animation: ping 2s infinite;}
.hero .h1 {font-size:clamp(2.2rem, 5.4vw, 4rem); line-height:1.04; letter-spacing:-.04em; font-weight:800;
           margin:22px auto 16px; max-width:900px; color:var(--text); animation: fadeUp .7s .12s var(--ease) both;}
.grad {background:linear-gradient(90deg,#3DDC97 0%,#5AA9E6 50%,#3DDC97 100%); background-size:200% auto;
       -webkit-background-clip:text; background-clip:text; color:transparent; animation: shine 6s linear infinite;}
.lede {color:var(--muted); font-size:1.13rem; max-width:690px; margin:0 auto !important; line-height:1.6; text-align:center;
       animation: fadeUp .7s .2s var(--ease) both;}

/* ---------- search bar ---------- */
.st-key-searchbar {max-width:820px; margin:18px auto 0; animation: fadeUp .7s .28s var(--ease) both;}
.st-key-searchbar_compact {margin:0 0 6px; animation: fadeDown .5s var(--ease) both;}
[class*="st-key-searchbar"] [data-baseweb="input"] {border-radius:14px; background:rgba(255,255,255,.035);
    transition: box-shadow .25s, border-color .25s, background .25s;}
[class*="st-key-searchbar"] [data-baseweb="input"]:focus-within {box-shadow:0 0 0 4px rgba(61,220,151,.16);
    border-color:var(--g); background:rgba(255,255,255,.05);}
.st-key-searchbar [data-baseweb="input"] {height:56px;}
.st-key-searchbar input {height:100%; font-size:1.06rem; padding-left:18px;}
.st-key-searchbar button {min-height:56px; border-radius:14px;}
.st-key-searchbar_compact [data-baseweb="input"] {height:46px;}
.st-key-searchbar_compact input {height:100%;}
.st-key-searchbar_compact button {min-height:46px; border-radius:12px;}
[class*="st-key-searchbar"] [data-testid="stForm"] {border:0; padding:0;}
[class*="st-key-searchbar"] [data-testid="InputInstructions"] {display:none;}

/* ---------- buttons ---------- */
button[data-testid^="stBaseButton-primary"] {background:linear-gradient(135deg,#3DDC97,#2FC6A6) !important;
    color:#06120C !important; border:0 !important; font-weight:700 !important;
    box-shadow:0 10px 26px -12px rgba(61,220,151,.8); transition: transform .15s var(--ease), box-shadow .2s, filter .2s;}
button[data-testid^="stBaseButton-primary"] p, button[data-testid^="stBaseButton-primary"] span {color:#06120C !important; font-weight:700;}
button[data-testid^="stBaseButton-primary"]:hover {transform:translateY(-1px); filter:brightness(1.06);
    box-shadow:0 14px 32px -12px rgba(61,220,151,.95);}
button[data-testid^="stBaseButton-primary"]:active {transform:none;}
button[data-testid^="stBaseButton-secondary"], [data-testid="stPopover"] button {transition: border-color .2s, color .2s, transform .15s, background .2s;}
button[data-testid^="stBaseButton-secondary"]:hover {transform:translateY(-1px);}

/* ---------- chips ---------- */
[class*="st-key-chips"] button {border-radius:999px !important; min-height:34px !important; padding:4px 12px !important;
    background:rgba(255,255,255,.03) !important; border:1px solid var(--line2) !important;}
[class*="st-key-chips"] button p {font-size:.86rem !important;}
[class*="st-key-chips"] button:hover {border-color:rgba(61,220,151,.65) !important; color:var(--g) !important;
    background:rgba(61,220,151,.07) !important; box-shadow:0 8px 22px -14px rgba(61,220,151,.9);}
.st-key-chips_quick {animation: fadeUp .7s .36s var(--ease) both; margin-top:4px;}
.chip-label {font-size:.78rem; color:var(--muted); text-transform:uppercase; letter-spacing:.1em; font-weight:700; padding-right:4px;}

/* ---------- landing sections ---------- */
.stats {display:flex; justify-content:center; flex-wrap:wrap; gap:14px 48px; margin:34px 0 8px;
        animation: fadeUp .7s .44s var(--ease) both;}
.stat {text-align:center;} .stat b {display:block; font-size:1.55rem; font-weight:800; letter-spacing:-.02em; color:var(--text);}
.stat span {color:var(--muted); font-size:.86rem;}
.section {margin:64px 0 0;}
.kicker {font-size:.76rem; font-weight:800; letter-spacing:.16em; text-transform:uppercase; color:var(--g);}
.section-h {font-size:clamp(1.5rem, 3vw, 2.1rem); font-weight:800; letter-spacing:-.03em; margin:8px 0 22px; color:var(--text);}
.grid3 {display:grid; grid-template-columns:repeat(3,1fr); gap:16px;}
.grid5 {display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:14px;}
.grid5 .card {padding:20px 18px;}
.card {background:var(--panel); border:1px solid var(--line); border-radius:18px; padding:22px;
       transition: transform .3s var(--ease), border-color .3s, background .3s, box-shadow .3s; animation: fadeUp .7s var(--ease) both;}
.card:hover {transform:translateY(-4px); border-color:rgba(61,220,151,.35); background:rgba(61,220,151,.035);
             box-shadow:0 18px 40px -24px rgba(61,220,151,.5);}
.grid3 .card:nth-child(2), .grid5 .card:nth-child(2) {animation-delay:.07s;}
.grid3 .card:nth-child(3), .grid5 .card:nth-child(3) {animation-delay:.14s;}
.grid5 .card:nth-child(4) {animation-delay:.21s;} .grid5 .card:nth-child(5) {animation-delay:.28s;}
.ico {width:42px; height:42px; border-radius:12px; display:grid; place-items:center; margin-bottom:14px;
      background:rgba(61,220,151,.1); color:var(--g);}
.ico.blue {background:rgba(90,169,230,.12); color:var(--b);} .ico.amber {background:rgba(255,181,71,.12); color:var(--a);}
.card-t {font-weight:750; font-size:1.06rem; margin-bottom:6px; color:var(--text);}
.card p {color:var(--muted); font-size:.93rem; line-height:1.58; margin:0;}
.card code {display:inline-block; white-space:normal; font-size:.76rem; color:var(--soft); background:rgba(255,255,255,.06);
            padding:2px 7px; border-radius:6px; margin:0 0 8px;}
.step-n {font-size:.8rem; font-weight:800; color:var(--g); letter-spacing:.1em; margin-bottom:10px;}
@media (max-width: 1100px) {.grid5 {grid-template-columns:repeat(3,minmax(0,1fr));}}
@media (max-width: 860px) {.grid3, .grid5 {grid-template-columns:1fr;}}

/* ---------- report header ---------- */
.cohead {display:flex; gap:16px; align-items:center; margin:14px 0 2px; animation: fadeUp .5s var(--ease) both;}
.mono {width:56px; height:56px; border-radius:16px; display:grid; place-items:center; flex:none; font-weight:800; font-size:1.35rem;
       background:linear-gradient(135deg,rgba(61,220,151,.28),rgba(90,169,230,.28)); border:1px solid var(--line2); color:var(--text);}
.coname {font-size:clamp(1.4rem,3vw,1.9rem); font-weight:800; letter-spacing:-.025em; line-height:1.15; color:var(--text);}
.cometa {display:flex; flex-wrap:wrap; gap:7px; margin-top:7px; align-items:center;}
.tag {font-size:.76rem; padding:3px 10px; border-radius:999px; background:rgba(255,255,255,.05); border:1px solid var(--line); color:var(--soft); white-space:nowrap;}
.tag.tick {background:rgba(61,220,151,.12); border-color:rgba(61,220,151,.38); color:var(--g); font-weight:800; letter-spacing:.05em;}
.tag.src {border-style:dashed;}

/* ---------- verdict ---------- */
.verdict {display:flex; gap:22px; align-items:center; padding:20px 24px; border-radius:20px; border:1px solid var(--line);
          margin:18px 0 14px; position:relative; overflow:hidden; animation: fadeUp .55s .06s var(--ease) both;}
.verdict::after {content:""; position:absolute; inset:0; pointer-events:none;
                 background:linear-gradient(105deg, transparent 35%, rgba(255,255,255,.07) 50%, transparent 65%);
                 animation: sweep 1.5s .5s var(--ease) both;}
.v-green {--c:#3DDC97; background:linear-gradient(100deg,rgba(61,220,151,.15),rgba(61,220,151,.02) 70%); border-color:rgba(61,220,151,.3);}
.v-amber {--c:#FFB547; background:linear-gradient(100deg,rgba(255,181,71,.15),rgba(255,181,71,.02) 70%); border-color:rgba(255,181,71,.3);}
.v-red   {--c:#FF6B6B; background:linear-gradient(100deg,rgba(255,107,107,.17),rgba(255,107,107,.02) 70%); border-color:rgba(255,107,107,.32);}
.v-gray  {--c:#8C9BB0; background:linear-gradient(100deg,rgba(140,155,176,.17),rgba(140,155,176,.02) 70%); border-color:rgba(140,155,176,.3);}
.ring {width:88px; height:88px; flex:none; border-radius:50%; position:relative; display:grid; place-items:center;
       background:conic-gradient(var(--c) calc(var(--p) * 1%), rgba(255,255,255,.08) 0);
       animation: ringfill 1.3s .25s var(--ease) both;}
.ring::before {content:""; position:absolute; inset:7px; border-radius:50%; background:var(--card);}
.ring .rv {position:relative; text-align:center; line-height:1.05;}
.ring .rv b {display:block; font-size:1.4rem; font-weight:800; color:var(--text);}
.ring .rv small {font-size:.62rem; color:var(--muted); text-transform:uppercase; letter-spacing:.1em; font-weight:700;}
.v-icon {width:64px; height:64px; flex:none; border-radius:50%; display:grid; place-items:center; font-weight:900; font-size:1.4rem;
         background:var(--c); color:#0B0F14;}
.v-label {font-size:.72rem; text-transform:uppercase; letter-spacing:.16em; color:var(--muted); font-weight:800;}
.v-head {font-size:clamp(1.2rem,2.4vw,1.5rem); font-weight:800; letter-spacing:-.02em; margin:3px 0 4px; color:var(--text);}
.v-sub {color:var(--soft); font-size:.97rem; line-height:1.5;}

/* ---------- plain-English callout ---------- */
.plain {display:flex; gap:14px; align-items:flex-start; padding:16px 18px; border-radius:16px; background:var(--panel);
        border:1px solid var(--line); line-height:1.68; font-size:1.0rem; margin-bottom:18px; color:var(--soft);
        animation: fadeUp .55s .12s var(--ease) both;}
.plain .pi {flex:none; width:32px; height:32px; border-radius:10px; display:grid; place-items:center;
            background:rgba(90,169,230,.13); color:var(--b); margin-top:2px;}
.plain b {color:var(--text);}

/* ---------- metrics ---------- */
[data-testid="stMetric"] {background:var(--panel); border:1px solid var(--line); border-radius:16px; padding:16px 18px 14px;
    height:100%; transition: transform .25s var(--ease), border-color .25s, box-shadow .25s; animation: fadeUp .55s var(--ease) both;}
[data-testid="stMetric"]:hover {transform:translateY(-3px); border-color:rgba(61,220,151,.38);
    box-shadow:0 16px 36px -22px rgba(61,220,151,.6);}
[data-testid="stColumn"]:nth-child(2) [data-testid="stMetric"] {animation-delay:.06s;}
[data-testid="stColumn"]:nth-child(3) [data-testid="stMetric"] {animation-delay:.12s;}
[data-testid="stColumn"]:nth-child(4) [data-testid="stMetric"] {animation-delay:.18s;}
[data-testid="stMetricLabel"] p {color:var(--muted) !important; font-size:.82rem !important; font-weight:600 !important;}
[data-testid="stMetricValue"] {font-weight:800 !important; letter-spacing:-.02em;}
.row-label {font-size:.74rem; font-weight:800; letter-spacing:.14em; text-transform:uppercase; color:var(--muted); margin:14px 0 8px;}

/* ---------- tabs ---------- */
.stTabs [role="tablist"] {gap:6px; background:rgba(255,255,255,.03); border:1px solid var(--line); padding:6px;
    border-radius:16px; margin-top:22px; overflow-x:auto;}
.stTabs [role="tab"] {height:44px; padding:0 18px; border-radius:11px; transition: background .25s, color .25s; white-space:nowrap;}
.stTabs [role="tab"]:hover {background:rgba(255,255,255,.05);}
.stTabs [role="tab"][aria-selected="true"] {background:rgba(61,220,151,.13); color:var(--g);}
.stTabs [role="tab"] p {font-weight:650; font-size:.95rem;}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
.stTabs [role="tabpanel"] {padding-top:18px; animation: fadeUp .45s var(--ease) both;}

/* ---------- content blocks ---------- */
.formula {font-size:1.02rem; padding:14px 18px; border-radius:14px; border:1px solid var(--line); background:var(--panel);
          margin-bottom:14px; color:var(--soft);}
.formula b {color:var(--g);} .formula .op {color:var(--muted); padding:0 6px;}
[data-testid="stPlotlyChart"] {background:var(--panel); border:1px solid var(--line); border-radius:18px; padding:6px 0 2px; overflow:hidden;
    transition: border-color .3s; animation: fadeUp .6s var(--ease) both;}
[data-testid="stPlotlyChart"]:hover {border-color:var(--line2);}
[data-testid="stDataFrame"] {border-radius:14px; overflow:hidden;}
[data-testid="stExpander"] details {border-radius:14px !important; border-color:var(--line) !important; background:var(--panel);}
[data-testid="stExpander"] summary:hover {color:var(--g);}
[data-testid="stCode"] pre {border-radius:12px !important;}
.flag {border-radius:14px; padding:14px 16px; margin-bottom:12px; border:1px solid var(--line); border-left:5px solid;
       transition: transform .2s var(--ease), border-color .2s; animation: fadeUp .5s var(--ease) both;}
.flag:hover {transform:translateX(3px);}
.flag-red   {border-left-color:var(--r); background:rgba(255,107,107,.07);}
.flag-amber {border-left-color:var(--a); background:rgba(255,181,71,.06);}
.flag-green {border-left-color:var(--g); background:rgba(61,220,151,.05);}
.flag-check {font-size:.72rem; text-transform:uppercase; letter-spacing:.08em; color:var(--muted); font-weight:700;}
.flag-title {font-weight:700; font-size:1.03rem; margin:7px 0 4px; color:var(--text);}
.flag-detail {font-size:.92rem; color:var(--soft); line-height:1.55;}
.pill {display:inline-block; font-size:.68rem; font-weight:800; letter-spacing:.08em; padding:2px 9px; border-radius:999px;
       margin-right:8px; color:#0B0F14;}
.flag-red .pill {background:var(--r); animation: pulse 1.6s ease-in-out infinite;}
.flag-amber .pill {background:var(--a);} .flag-green .pill {background:var(--g);}
.note {font-size:.86rem; color:var(--muted); line-height:1.5; margin:4px 0;}
.lead-in {color:var(--soft); line-height:1.6; margin-bottom:10px;}

/* ---------- memo and report documents ---------- */
.st-key-memo, .st-key-report {padding:8px 10px; background:var(--panel); border-radius:18px !important; animation: fadeUp .5s var(--ease) both;}
.st-key-memo h1, .st-key-report h1 {font-size:1.5rem !important; font-weight:800 !important; letter-spacing:-.02em;}
.st-key-memo h2, .st-key-report h2 {font-size:1.22rem !important; font-weight:750 !important; letter-spacing:-.01em;
    padding-top:1.1rem !important; margin-top:.4rem; border-top:1px solid var(--line);}
.st-key-memo h3, .st-key-report h3 {font-size:1.05rem !important; font-weight:700 !important;}
.st-key-memo li, .st-key-report li, .st-key-memo p, .st-key-report p {line-height:1.65; color:var(--soft);}
.st-key-memo strong, .st-key-report strong {color:var(--text);}
.st-key-memo table, .st-key-report table {font-size:.9rem;}

/* ---------- loading skeleton ---------- */
.skel {border-radius:16px; background:linear-gradient(90deg,rgba(255,255,255,.035) 25%,rgba(255,255,255,.085) 37%,rgba(255,255,255,.035) 63%);
       background-size:400% 100%; animation: shimmer 1.3s ease infinite;}
.skel-grid {display:grid; grid-template-columns:repeat(4,1fr); gap:14px; margin-top:16px;}
.skel-note {display:flex; align-items:center; gap:10px; color:var(--muted); font-size:.92rem; margin:16px 0 14px;}
.spin {width:15px; height:15px; border-radius:50%; border:2px solid rgba(61,220,151,.25); border-top-color:var(--g);
       animation: spin .8s linear infinite;}

/* ---------- footer ---------- */
.foot {margin-top:64px; padding:24px 0 6px; border-top:1px solid var(--line); display:flex; flex-wrap:wrap;
       justify-content:space-between; gap:10px 24px; color:var(--muted); font-size:.85rem;}
.foot a {color:var(--muted) !important; text-decoration:none !important; transition:color .2s;}
.foot a:hover {color:var(--g) !important;}

@media (prefers-reduced-motion: reduce) {
  .topnav, .hero::before, .eyebrow, .eyebrow .dot, .hero .h1, .grad, .lede, .st-key-searchbar, .st-key-searchbar_compact,
  .st-key-chips_quick, .stats, .card, .cohead, .verdict, .verdict::after, .ring, .plain, [data-testid="stMetric"],
  .stTabs [role="tabpanel"], [data-testid="stPlotlyChart"], .flag, .flag-red .pill, .skel, .st-key-memo, .st-key-report {animation: none !important;}
  .verdict::after {display:none;}
  .card, [data-testid="stMetric"], .flag, button {transition: none !important;}
  .card:hover, [data-testid="stMetric"]:hover, .flag:hover, button:hover {transform: none !important;}
}
</style>
"""


def _svg(paths: str, size: int = 20) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>')


ICON = {
    "wallet": _svg('<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/>'
                   '<path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>'),
    "flag": _svg('<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/>'),
    "doc": _svg('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h5"/><path d="M14 2v6h6"/>'
                '<circle cx="16.5" cy="16.5" r="3.5"/><path d="m21 21-1.9-1.9"/>'),
    "info": _svg('<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>', 18),
    "search": _svg('<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>'),
    "gauge": _svg('<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>'),
    "trend": _svg('<path d="M22 7 13.5 15.5 8.5 10.5 2 17"/><path d="M16 7h6v6"/>'),
    "coins": _svg('<circle cx="8" cy="8" r="6"/><path d="M18.09 10.37A6 6 0 1 1 10.34 18"/><path d="M7 6h1v4"/>'),
    "scale": _svg('<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/>'
                  '<path d="M7 21h10"/><path d="M12 3v18"/><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>'),
}

e = html.escape


def nav() -> str:
    return (
        '<nav class="topnav" aria-label="Site">'
        '<div class="brand"><span class="mark" aria-hidden="true">10-K</span>'
        '<span>Forensic Auditor <span class="dim">· owner earnings &amp; red flags</span></span></div>'
        '<div class="navlinks"><a href="#how-it-works">How it works</a><a href="#methodology">Methodology</a>'
        f'<a class="pill-link" href="{GITHUB_URL}" target="_blank" rel="noopener">GitHub ↗</a></div></nav>'
    )


def hero() -> str:
    return (
        '<section class="hero">'
        '<div class="eyebrow"><span class="dot" aria-hidden="true"></span>Free · No sign-up · Live SEC &amp; Yahoo data</div>'
        '<div class="h1" role="heading" aria-level="1">Find out if a company\'s profit is <span class="grad">real cash</span>.</div>'
        '<p class="lede">Buffett\'s owner earnings, Sloan\'s accruals test and a quote-by-quote read of the latest '
        '10-K, for any US-listed company in seconds.</p></section>'
    )


def stats() -> str:
    items = [("Live", "Yahoo Finance + SEC EDGAR"), ("10 yrs", "of as-filed SEC history"),
             ("$0", "no account, no API key"), ("Every", "quote straight from the 10-K")]
    return '<div class="stats">' + "".join(f'<div class="stat"><b>{a}</b><span>{b}</span></div>' for a, b in items) + "</div>"


def features() -> str:
    cards = [
        ("wallet", "", "Owner earnings",
         "What the business really earns for its owners after paying to keep it running, set against reported net income."),
        ("flag", "amber", "Accounting red flags",
         "Accruals, receivables and inventory outrunning sales, CapEx and stock-comp load. Each test explains itself in plain English."),
        ("doc", "blue", "10-K cross-examination",
         "Pulls the latest annual report from EDGAR and checks whether management's story matches the numbers, with quotes."),
    ]
    body = "".join(f'<div class="card"><div class="ico {c}">{ICON[i]}</div><div class="card-t">{t}</div><p>{d}</p></div>'
                   for i, c, t, d in cards)
    return f'<div class="section"><div class="kicker">What you get</div><div class="section-h">Three audits in one search</div><div class="grid3">{body}</div></div>'


def how_it_works() -> str:
    steps = [
        ("Search a company", "Type a ticker like NVDA or a name like Costco. Statements load live from Yahoo Finance, "
                             "with the SEC's own XBRL filings as backup."),
        ("Read the verdict", "Owner earnings, accruals and working-capital tests roll up into one verdict, a score ring "
                             "and a plain-English summary of what matters."),
        ("Cross-examine the 10-K", "One click pulls the latest annual report. See whether management explains the red "
                                   "flags, what the footnotes hide, and how candid the writing is."),
    ]
    body = "".join(f'<div class="card"><div class="step-n">STEP {i}</div><div class="card-t">{t}</div><p>{d}</p></div>'
                   for i, (t, d) in enumerate(steps, 1))
    return f'<div class="section" id="how-it-works"><div class="kicker">How it works</div><div class="section-h">From ticker to verdict in three steps</div><div class="grid3">{body}</div></div>'


def methodology() -> str:
    cards = [
        ("coins", "", "Owner earnings",
         "<code>NI + D&amp;A − CapEx − ΔWC</code><br>Buffett (1986). Optional Greenwald split strips out growth CapEx: "
         "average PP&amp;E-to-sales × the rise in sales."),
        ("gauge", "amber", "Accruals ratio",
         "<code>(NI − OCF) ÷ avg. assets</code><br>Above 5% means profit is outrunning cash, which predicts weaker future "
         "earnings (Sloan, 1996)."),
        ("trend", "amber", "Working-capital bloat",
         "Receivables or inventory growing 5+ points faster than revenue, flagged only when the excess build is at "
         "least 0.5% of revenue."),
        ("flag", "", "CapEx &amp; stock comp",
         "CapEx above 80% of operating cash flow is a red line. Stock comp above 15% of OCF is flagged, since cash flow "
         "adds it back while owners pay through dilution."),
        ("scale", "blue", "Owner-earnings yield",
         "<code>Owner earnings ÷ market cap</code><br>Compared with the 10-year Treasury the way Buffett compares a "
         "business to a bond."),
    ]
    body = "".join(f'<div class="card"><div class="ico {c}">{ICON[i]}</div><div class="card-t">{t}</div><p>{d}</p></div>'
                   for i, c, t, d in cards)
    return (f'<div class="section" id="methodology"><div class="kicker">Methodology</div>'
            f'<div class="section-h">Every test, in one line</div><div class="grid5">{body}</div>'
            f'<p class="note" style="margin-top:14px">Thresholds are adjustable under Settings. Full write-up in the '
            f'<a href="{GITHUB_URL}#readme" target="_blank" rel="noopener">README</a>.</p></div>')


def footer() -> str:
    return (
        '<footer class="foot"><div><b style="color:#E6EDF3">10-K Forensic Auditor</b> · built by Hrishab Bhatia</div>'
        '<div>Data: Yahoo Finance &amp; SEC EDGAR · Educational research tool, not investment advice</div>'
        f'<div><a href="{GITHUB_URL}" target="_blank" rel="noopener">Source code</a> · '
        '<a href="#methodology">Methodology</a></div></footer>'
    )


def skeleton(ticker: str) -> str:
    blocks = "".join('<div class="skel" style="height:98px"></div>' for _ in range(4))
    return (
        f'<div class="skel-note" role="status"><span class="spin" aria-hidden="true"></span>'
        f'Pulling {e(ticker)}\'s annual statements…</div>'
        '<div class="skel" style="height:58px;width:46%"></div>'
        '<div class="skel" style="height:118px;margin-top:16px"></div>'
        f'<div class="skel-grid">{blocks}</div>'
        '<div class="skel" style="height:300px;margin-top:16px"></div>'
    )


def company_header(company: str, ticker: str, tags: list[str], source: str) -> str:
    name = re.sub(r"^the\s+", "", (company or ticker).strip(), flags=re.I)
    initial = e(name[:1].upper())
    chips = "".join(f'<span class="tag">{e(t)}</span>' for t in tags if t)
    return (
        f'<div class="cohead"><div class="mono" aria-hidden="true">{initial}</div><div>'
        f'<div class="coname" role="heading" aria-level="2">{e(company)}</div>'
        f'<div class="cometa"><span class="tag tick">{e(ticker)}</span>{chips}'
        f'<span class="tag src">Source: {e(source)}</span></div></div></div>'
    )


def verdict_card(level: str, head: str, sub: str, passed: int, total: int) -> str:
    if level == "gray" or total == 0:
        lead = '<div class="v-icon" aria-hidden="true">i</div>'
    else:
        pct = round(100 * passed / total)
        lead = (f'<div class="ring" style="--p:{pct}" role="img" aria-label="{passed} of {total} checks passed">'
                f'<div class="rv"><b>{passed}/{total}</b><small>passed</small></div></div>')
    return (f'<div class="verdict v-{level}" role="status">{lead}<div><div class="v-label">Verdict</div>'
            f'<div class="v-head">{e(head)}</div><div class="v-sub">{e(sub)}</div></div></div>')


def plain_box(text: str) -> str:
    return (f'<div class="plain"><div class="pi">{ICON["info"]}</div>'
            f'<div><b>In plain English.</b> {e(text)}</div></div>')


def formula() -> str:
    return ('<div class="formula"><b>Owner earnings</b><span class="op">=</span>Net income<span class="op">+</span>'
            'D&amp;A<span class="op">−</span>CapEx<span class="op">−</span>Δ Working capital</div>')
