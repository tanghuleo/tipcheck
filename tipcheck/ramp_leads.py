"""Second held-out set for the ramp-1 test: tickers taken from a public post by a group of
people who say they lost money in these stocks. Claims, not findings: a ticker here is a lead
to check against price data, nothing more. Never shown on the site, and results are printed
as counts only.

Fixed before running (this commit is the record):
  - Leads already used anywhere in the ramp-1 test (design or held-out) are skipped.
  - Prices come from the same source and window as the other cases (two years).
  - A lead counts as a confirmed collapse when, within its first 250 trading days, a close is
    at or below half the highest close of the previous 10 trading days (the database test's
    definition). The first such day is the collapse.
  - A lead whose first bar is at the start of the price data has an unknown listing date, so
    ramp-1 can't fire on it; these are counted separately as not testable.
  - Caught: ramp-1's first trigger came in the 30 trading days before the collapse.
  - Also counted: leads where ramp-1 fired without a collapse in the 30 days after.
"""
from __future__ import annotations

from datetime import date, timedelta

from .ramp_test import COLLAPSE_LOOKBACK, LEAD_DAYS, MAX_AGE, OUTCOME_DAYS, UNKNOWN_AGE_MARGIN, triggers

SOURCE = "public post in a stock-scam victims' forum, December 2025"
LEADS = sorted(set("""
AGMH AIHS APM ARBB AXG BAOS BQ BTOG CCHH CCTG CHOW CJET CLEU CRE CUPR DKI DLXY DOGZ DTCK EDHL
EFTY ELPW EMPG ENGS EPSM EZH FATN FCHL FLYE FMFC HCHL JYD JDZG KXIN LAWR LHAI LXEH LZMH MAGH
MAMK MCTA MGN MGNC MIMI MLGO MSGY NUTR OST OTH OWLS PC PCLA PLTS PMEC PMI POAS POM PTHL PTLE
PTNM QMMM RAY RITR ROMA RYDE RYOJ SDM STFS SXTC SWIN THH TROO UFG VNTG XTKG YMAT NCI TCGL
""".split()))


def first_collapse(bars) -> int | None:  # noqa: ANN001
    for i in range(COLLAPSE_LOOKBACK, min(len(bars), MAX_AGE + 1)):
        peak = max(b.close for b in bars[i - COLLAPSE_LOOKBACK:i])
        if peak > 0 and bars[i].close <= 0.5 * peak:
            return i
    return None


def score_lead(bars, plan_start: date) -> str:  # noqa: ANN001
    """One of: no prices, age unknown, no collapse, caught, missed."""
    if not bars:
        return "no prices"
    if bars[0].date <= plan_start + timedelta(days=7):
        return "age unknown"
    hits = triggers(bars, UNKNOWN_AGE_MARGIN)
    col = first_collapse(bars)
    if col is None:
        return "no collapse"
    return "caught" if any(col - LEAD_DAYS <= h < col for h in hits) else "missed"


def false_alarm(bars, plan_start: date) -> bool | None:  # noqa: ANN001
    """For a lead with a known age where ramp-1 fired: True if no halving followed within 30
    trading days of the first trigger. None if it never fired or there's too little data."""
    if not bars or bars[0].date <= plan_start + timedelta(days=7):
        return None
    hits = triggers(bars, UNKNOWN_AGE_MARGIN)
    if not hits or hits[0] + OUTCOME_DAYS >= len(bars):
        return None
    c0 = bars[hits[0]].close
    return min(b.close for b in bars[hits[0] + 1:hits[0] + 1 + OUTCOME_DAYS]) > 0.5 * c0


def run_leads(md, plan_start: date, used: set[str], log=print) -> dict:  # noqa: ANN001
    leads = [t for t in LEADS if t not in used]
    counts = {"no prices": 0, "age unknown": 0, "no collapse": 0, "caught": 0, "missed": 0}
    fired = fired_no_halving = 0
    for n, t in enumerate(leads, 1):
        log(f"lead {n} of {len(leads)}")
        try:
            bars = md.daily_bars(t, plan_start, date.today())
        except Exception:  # noqa: BLE001
            bars = []
        counts[score_lead(bars, plan_start)] += 1
        fa = false_alarm(bars, plan_start)
        if fa is not None:
            fired += 1
            fired_no_halving += fa
    testable = counts["caught"] + counts["missed"]
    return {"source": SOURCE, "leads": len(LEADS), "already_used": len(LEADS) - len(leads),
            "new_leads": len(leads), **{k.replace(" ", "_"): v for k, v in counts.items()},
            "testable": testable, "first_triggers_scored": fired,
            "first_triggers_not_followed_by_halving": fired_no_halving}
