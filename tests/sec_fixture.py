import os
def _d(s): return f"20{s[:2]}-{s[2:4]}-{s[4:]}" if s else None
def load(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "cost_sec.txt")):
    gaap = {}
    for line in open(path):
        tag, rows = line.strip().split(" :: ")
        facts = []
        for r in rows.split(" | "):
            s, e, v, f = r.split(",")
            o = {"end": _d(e), "val": int(v) * 1_000_000, "form": "10-K", "filed": _d(f)}
            if s: o["start"] = _d(s)
            facts.append(o)
        # add a quarterly fact the parser must ignore
        if tag == "NetIncomeLoss": facts.append({"start": "2026-05-11", "end": "2026-08-30", "val": 1, "form": "10-K", "filed": "2026-10-07"})
        gaap[tag] = {"units": {"USD": facts}}
    return {"entityName": "COSTCO WHOLESALE CORP /NEW", "facts": {"us-gaap": gaap}}
