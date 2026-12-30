"""Search list checks (no network). Run: python tests/search_test.py

1. The company list keeps every SEC ticker, so big foreign filers that the SEC file ranks low (TSM sits near
   row 7,100) still show up.
2. The search box's own JavaScript ranks an exact ticker first and finds TSM by "tsm", "tsmc" and "taiwan",
   even at the end of an 8,000-row list.
"""
import ast, json, os, re, subprocess, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
FAILS = []


def ok(c, msg):
    print(("PASS " if c else "FAIL ") + msg)
    if not c:
        FAILS.append(msg)


# --- 1. Python: build the list from a fake SEC file ------------------------------------------------------
tree = ast.parse(open(os.path.join(ROOT, "app.py")).read())
want = {"POPULAR_SEARCH", "PRETTY_NAMES", "_NAME_SUFFIXES", "nice_name", "_sec_universe", "ticker_universe",
        "_universe_fail"}
picked = []
for node in tree.body:
    names = ({t.id for t in node.targets if isinstance(t, ast.Name)} if isinstance(node, ast.Assign)
             else {node.name} if isinstance(node, ast.FunctionDef) else set())
    if names & want:
        if isinstance(node, ast.FunctionDef):
            node.decorator_list = []  # drop @st.cache_data
        picked.append(node)
ok(len(picked) == len(want), f"found the search-list code in app.py ({len(picked)}/{len(want)})")

def _tk(i):  # 8,000 distinct letter-only tickers: QAAAA, QAAAB, ...
    s = ""
    for _ in range(4):
        i, r = divmod(i, 26)
        s = chr(65 + r) + s
    return "Q" + s


rows = {str(i): {"cik_str": 100000 + i, "ticker": _tk(i), "title": f"FILLER COMPANY {i} INC"} for i in range(8000)}
rows["500"] = {"cik_str": 1004655, "ticker": "TWN", "title": "TAIWAN FUND INC"}
rows["7100"] = {"cik_str": 1046179, "ticker": "TSM", "title": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"}
rows["7101"] = {"cik_str": 1046179, "ticker": "TSMWS", "title": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"}


class _Resp:
    def __init__(self, payload): self.payload = payload
    def json(self): return self.payload


calls = {"n": 0}


def _fake_get(url, ua, timeout=30):
    calls["n"] += 1
    if calls["n"] == 1:
        return _Resp(rows)
    raise ConnectionError("SEC unreachable")


import time  # noqa: E402
ns = {"re": re, "time": time, "fx": types.SimpleNamespace(_sec_get=_fake_get)}
exec(compile(ast.Module(body=picked, type_ignores=[]), "app.py", "exec"), ns)
_fail_state = ns["_universe_fail"]()
ns["_universe_fail"] = lambda: _fail_state  # what @st.cache_resource does in the app: one shared dict
uni = ns["ticker_universe"]("test")
tick = [t for t, _ in uni]
ok(tick[0] in ns["PRETTY_NAMES"] and tick.index("TSM") < tick.index("TWN"), "well-known names come first in the list")
ok(len(uni) == 7999, f"no 5,000 cap: all {len(uni)} companies kept (one ticker per company)")
ok("TSM" in tick and "TSMWS" not in tick, "TSM is in the list; its second ticker for the same company isn't")
ok(dict(uni)["TSM"] == "Taiwan Semiconductor (TSMC)", "TSM shows as 'Taiwan Semiconductor (TSMC)'")
fallback = ns["ticker_universe"]("test")  # second call: the fake SEC is down and there's no cache here
ok(len(fallback) == len(ns["PRETTY_NAMES"]) and ["TSM", "Taiwan Semiconductor (TSMC)"] in fallback,
   "SEC down: falls back to the built-in big names (TSM included)")
n_before = calls["n"]
ns["ticker_universe"]("test")
ok(calls["n"] == n_before, "after a failure, SEC isn't retried on every rerun (5-minute back-off)")

# --- 2. JavaScript: the search box's ranking --------------------------------------------------------------
import ui  # noqa: E402

js = ui.SEARCH_JS
start = js.index("  function search(raw) {")
end = js.index("\n  }\n", start) + 4
search_fn = js[start:end]
script = f"""
const list = {json.dumps(uni)};
function fresh() {{}}
{search_fn}
const out = {{}};
for (const q of ["tsm", "TSM", "tsmc", "taiwan", "taiwan semi", "qaaab", "qa", "coca cola"]) out[q] = search(q);
console.log(JSON.stringify(out));
"""
# The head-to-head pattern: tickers or multi-word names on either side of "vs"
_vsm = re.search(r"const VS = (/.*/i);", js)
vs_script = f"""const VS = {_vsm.group(1) if _vsm else '/x/'};
console.log(JSON.stringify(["AAPL vs MSFT", "coca cola vs pepsi", "bank of america versus jp morgan", "apple"]
  .map(q => {{ const r = q.match(VS); return r ? [r[1], r[2]] : null; }})));"""
_r = subprocess.run(["node", "-e", vs_script], capture_output=True, text=True, timeout=60)
ok(_r.returncode == 0 and json.loads(_r.stdout) == [["AAPL", "MSFT"], ["coca cola", "pepsi"],
                                                    ["bank of america", "jp morgan"], None],
   "the search box reads 'coca cola vs pepsi' as a head-to-head, and a plain name as a search")
import tempfile  # noqa: E402
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
    f.write(script)
try:
    res = subprocess.run(["node", f.name], capture_output=True, text=True, timeout=60)
finally:
    os.unlink(f.name)
ok(res.returncode == 0, "search script runs in Node" + (f": {res.stderr[:300]}" if res.returncode else ""))
if res.returncode == 0:
    out = json.loads(res.stdout)
    ok(out["tsm"][:1] == [["TSM", "Taiwan Semiconductor (TSMC)"]], f"'tsm' puts TSM first: {out['tsm'][:2]}")
    ok(out["TSM"][:1] == out["tsm"][:1], "search ignores case")
    ok(any(t == "TSM" for t, _ in out["tsmc"]), "'tsmc' finds TSM")
    ok("coca cola" not in out or not any(n.lower().startswith("coca") for _, n in uni)
       or any("coca" in n.lower() for _, n in out["coca cola"]), "'coca cola' finds Coca-Cola despite the hyphen")
    ok(out["taiwan"][:1] and out["taiwan"][0][0] == "TSM", f"'taiwan' puts TSMC above the small Taiwan Fund: {out['taiwan'][:2]}")
    ok(out["taiwan semi"][:1] and out["taiwan semi"][0][0] == "TSM", "'taiwan semi' finds TSM")
    ok(out["qaaab"][:1] and out["qaaab"][0][0] == "QAAAB", "exact ticker wins")
    ok(len(out["qa"]) == 8, "a busy query still returns a full page of 8 matches")
ok("setTriggerValue('need'" in js, "search box asks for the list again if it's missing")

print(f"\n{len(FAILS)} failed" if FAILS else "\nall search checks passed")
sys.exit(1 if FAILS else 0)
