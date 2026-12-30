"""The leaderboard's saved copy.

The app scores the home-page leaderboard in the background, which takes a few minutes for 200 companies. So that a
restarted app shows the table straight away, the hourly keep-awake job reads the app's latest complete scores
(?lb=json) and saves them to the repository's lb-data branch. On start-up the app loads that copy, checks it, and
shows it while it rescores in the background.

Only pure functions live here, so they can be tested without Streamlit or the network.
"""
from __future__ import annotations

import os as _os
_FILE_MTIME = _os.path.getmtime(__file__)  # lets app.py spot a stale copy after a deploy

import json
import math
import time

MAX_AGE = 3 * 86400  # a copy older than this is ignored: the chain has stopped, and prices have moved too far
MIN_SHARE = 0.5      # a copy covering under half of today's list is ignored (the list changed since it was saved)


def _clean(v):
    """JSON-safe: NaN and infinities become null, numpy numbers become plain ones."""
    if v is None or isinstance(v, (str, bool)):
        return v
    if isinstance(v, (int, float)) or hasattr(v, "item"):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(f):
            return None
        return int(f) if isinstance(v, int) and not isinstance(v, bool) else f
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return str(v)


def export(rows: list[dict] | None, version: str, scored: float, total: int) -> str:
    """The text the app shows at ?lb=json. `complete` is False until a full scoring run (or a loaded copy) exists,
    and the keep-awake job saves nothing then."""
    good = [r for r in rows or [] if not r.get("error") and r.get("score") is not None]
    return json.dumps({"version": version, "scored": round(scored or 0), "total": total,
                       "complete": bool(rows), "rows": _clean(good)}, separators=(",", ":"), allow_nan=False)


def load(text: str, version: str, tickers: set[str], now: float | None = None) -> tuple[list[dict], float] | None:
    """(rows, when they were scored) from a saved copy, or None when it can't be trusted: another score model,
    too old, too few of today's companies, or malformed. Rows for companies no longer on the list are dropped."""
    now = time.time() if now is None else now
    try:
        snap = json.loads(text)
        if snap.get("version") != version or not snap.get("complete"):
            return None
        scored = float(snap.get("scored") or 0)
        if not 0 < now - scored < MAX_AGE:
            return None
        rows = []
        for r in snap.get("rows") or []:
            if (isinstance(r, dict) and r.get("ticker") in tickers and isinstance(r.get("score"), (int, float))
                    and 0 <= r["score"] <= 10 and isinstance(r.get("head"), str) and isinstance(r.get("level"), str)):
                rows.append({**r, "red": int(r.get("red") or 0), "amber": int(r.get("amber") or 0)})
        if len({r["ticker"] for r in rows}) < MIN_SHARE * len(tickers):
            return None
        return rows, scored
    except (ValueError, TypeError, AttributeError):
        return None
