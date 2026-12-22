"""The historical test (study/results.json), shaped for the Track record page.

It is a backtest: the frozen detector replayed on past days, using only what was public on
each day. It is shown apart from the live record, which counts only flags published before
the outcome was known.
"""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from statistics import median

from .detector.base import FLAG_THRESHOLD, WARN_THRESHOLD

RESULTS = Path(__file__).resolve().parent.parent / "study" / "results.json"

MISS_REASON = {
    "never passed the candidate screen": "Never passed the screen: it climbed steadily instead of jumping 20%+ on heavy volume in one day",
    "spiked only in its first 30 trading days (the screen needs 30 days of history)":
        "Too new: it jumped in its first 30 trading days, before the screen has enough history",
}


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def _group(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0, "median_ret": None, "share_halved": None, "share_up_25": None}
    rets = [r["ret_30"] for r in rows]
    return {"n": len(rows), "median_ret": median(rets),
            "share_halved": sum(r["halved"] for r in rows) / len(rows),
            "share_up_25": sum(x >= 0.25 for x in rets) / len(rows)}


@lru_cache(maxsize=1)
def load(path: Path = RESULTS) -> dict | None:
    if not path.exists():
        return None
    raw = json.loads(path.read_text())
    s = raw["summary"]
    cases = []
    for c in raw["cases"]:
        status = c.get("status", "")
        w, f = c.get("first_warning"), c.get("first_flag")
        if status.startswith("not testable"):
            result, note = "untestable", "Not testable: the free data plan's two years of prices start too late"
        elif w:
            result = "flagged" if f else "warned"
            lead = w.get("trading_days_before_collapse")
            if lead is not None:
                note = f"{lead} trading days before the collapse"
            else:
                note = f"{w.get('trading_days_before_action')} trading days before the regulator acted"
        else:
            result, note = "missed", MISS_REASON.get(status, "Missed")
        cases.append({
            "ticker": c["ticker"], "company": c.get("company"), "action": c.get("action"),
            "source": c.get("source"), "action_date": _d(c.get("ref")), "result": result, "note": note,
            "warning_date": _d(w["date"]) if w else None, "warning_score": w["score"] if w else None,
            "flag_date": _d(f["date"]) if f else None,
        })
    rows = (raw.get("control") or {}).get("rows") or []
    control = {
        "pool": (raw.get("control") or {}).get("pool"),
        "first_day": _d((raw.get("control") or {}).get("first_day")),
        "last_day": _d((raw.get("control") or {}).get("last_day")),
        "flagged": _group([r for r in rows if r["score"] >= FLAG_THRESHOLD]),
        "warned": _group([r for r in rows if WARN_THRESHOLD <= r["score"] < FLAG_THRESHOLD]),
        "clear": _group([r for r in rows if r["score"] < WARN_THRESHOLD]),
        "all": _group(rows),
    }
    return {"version": raw.get("detector_version"), "run_date": _d(raw.get("run_date")), "summary": s,
            "cases": sorted(cases, key=lambda c: c["action_date"] or date.min, reverse=True),
            "by_ticker": {c["ticker"]: c for c in cases}, "control": control}
