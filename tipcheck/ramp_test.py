"""Offline test of a candidate warning sign: a slow climb on light trading ("ramp").

Not used by the site or the nightly scan. The rule below was written down and committed
before it was run on any data, so the test cases can't have shaped its numbers.

Why: the historical study missed 11 of the 21 cases it could test. Most of those stocks
never had the one-day jump on heavy trading that the candidate screen looks for. They
climbed steadily on light trading, often soon after listing, then collapsed. FINRA calls
this a ramp-and-dump: promotion that is "slower, more deliberate".

RULE ramp-1 (fixed; any change is a new name). On trading day d, a stock triggers when all
of these hold, using only daily bars up to and including d:
  a. Recently listed: at most 250 trading days since its first bar. A stock whose first
     bar is within 5 trading days of the start of the available data has an unknown age
     and does not count as recently listed.
  b. At least 16 bars, so a 15-day window exists.
  c. Climb: the close is at least 1.8 times the lowest close of the previous 15 trading
     days, and at least as high as every close in those 15 days.
  d. Steady: at least 9 of the last 15 daily closes are at or above the day before.
  e. Light trading: the median daily dollar volume (close times volume) over the last 15
     trading days is at most $2,000,000.
  f. The close is at least $1.00.
The first trigger is the one that counts.

HOW IT IS SCORED (also fixed in advance)
  Design cases: the 23 regulator-named cases in study_cases.py. The 11 misses shaped the
    idea, so results on them are reported but are not evidence.
  Held-out cases: stocks named in reporting but never used here (HELD_OUT below). Caught if
    the first trigger comes on or before both the reference date and the collapse.
  Ordinary recent listings, from the nightly scan's private price database, excluding every
    named ticker:
    - Collapses: a recently listed stock closing at half or less of its highest close of the
      previous 10 trading days. Recall is the share of those collapses that had a trigger in
      the 30 trading days before.
    - Precision: of first triggers with 30 trading days after them, the share that halved
      within those 30 days, next to the same share for every recently listed stock-day.
    - Alerts per trading day across the whole database.
Only counts, dates and named-case tickers are printed: the results are public and the data
plan doesn't allow publishing prices or naming ordinary stocks as near-pumps.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from sqlalchemy import func, select

from . import db
from .data.base import Bar

RULE = "ramp-1"
MAX_AGE = 250
UNKNOWN_AGE_MARGIN = 5
WINDOW = 15
CLIMB = 1.8
MIN_UP_DAYS = 9
MAX_MEDIAN_DOLLAR_VOLUME = 2_000_000
MIN_PRICE = 1.0

COLLAPSE_LOOKBACK = 10
LEAD_DAYS = 30
OUTCOME_DAYS = 30

# Named in reporting, never used to design the rule. Collapse dates from the report.
BEAR_CAVE = "https://thebearcave.substack.com/p/problems-in-chinatown-part-3"
HELD_OUT = [
    {"ticker": "CRE", "company": "Cre8 Enterprise", "ref": "2025-08-12", "source": BEAR_CAVE},
    {"ticker": "STFS", "company": "Star Fashion Culture", "ref": "2025-08-20", "source": BEAR_CAVE},
    {"ticker": "RAY", "company": "Raytech Holding", "ref": "2025-08-29", "source": BEAR_CAVE},
]


def triggers(bars: list[Bar], data_start_index: int = 0) -> list[int]:
    """Indexes of the days on which ramp-1 fires. `bars` are one stock's daily bars in date
    order; `data_start_index` is where the available data starts relative to the stock's
    first bar (0 when the first bar is the start of the data)."""
    out = []
    if data_start_index < UNKNOWN_AGE_MARGIN:
        return out  # first bar too close to the start of the data: age unknown
    for i in range(WINDOW, len(bars)):
        if i > MAX_AGE:
            break
        b = bars[i]
        if b.close < MIN_PRICE:
            continue
        prev = [x.close for x in bars[i - WINDOW:i]]
        if b.close < CLIMB * min(prev) or b.close < max(prev):
            continue
        ups = sum(1 for j in range(i - WINDOW + 1, i + 1) if bars[j].close >= bars[j - 1].close)
        if ups < MIN_UP_DAYS:
            continue
        dv = median(x.close * x.volume for x in bars[i - WINDOW + 1:i + 1])
        if dv > MAX_MEDIAN_DOLLAR_VOLUME:
            continue
        out.append(i)
    return out


def score_case(case: dict, md, plan_start: date) -> dict:  # noqa: ANN001
    from .study import find_collapse
    ref = date.fromisoformat(case["ref"])
    bars = md.daily_bars(case["ticker"], plan_start, min(ref + timedelta(days=60), date.today()))
    row = {k: case[k] for k in ("ticker", "company", "ref", "source") if k in case}
    if not bars:
        return {**row, "status": "no prices"}
    # Trading days between the start of the data and the first bar decide whether age is known.
    start_gap = 0 if bars[0].date <= plan_start + timedelta(days=7) else UNKNOWN_AGE_MARGIN
    col = find_collapse(bars, ref)
    deadline = min(d for d in [ref, col.day] if d is not None)
    hits = [i for i in triggers(bars, start_gap) if bars[i].date <= deadline]
    row.update({"first_bar": bars[0].date.isoformat(), "age_known": start_gap >= UNKNOWN_AGE_MARGIN,
                "collapse_day": col.day and col.day.isoformat(), "collapse": col.how})
    if not hits:
        return {**row, "status": "missed"}
    first = bars[hits[0]].date
    lead = None
    if col.day:
        lead = sum(1 for b in bars if first < b.date <= col.day)
    return {**row, "status": "caught", "first_trigger": first.isoformat(), "lead_trading_days": lead}


def database_test(conn, exclude: set[str]) -> dict:  # noqa: ANN001
    days = [r[0] for r in conn.execute(select(db.bars.c.date).distinct().order_by(db.bars.c.date))]
    if len(days) < 60:
        return {"error": "not enough days in the database"}
    day_index = {d: i for i, d in enumerate(days)}
    firsts = dict(conn.execute(select(db.bars.c.ticker, func.min(db.bars.c.date)).group_by(db.bars.c.ticker)).all())
    young = [t for t, d in firsts.items()
             if t not in exclude and day_index[d] >= UNKNOWN_AGE_MARGIN]
    n_collapses = collapses_warned = 0
    n_trig = trig_halved = 0
    base_days = base_halved = 0
    all_triggers = stocks_triggered = 0
    for t in young:
        rows = conn.execute(select(db.bars).where(db.bars.c.ticker == t).order_by(db.bars.c.date)).all()
        bars = [Bar(ticker=t, date=r.date, open=r.open, high=r.high, low=r.low, close=r.close,
                    volume=r.volume) for r in rows]
        hits = triggers(bars, data_start_index=UNKNOWN_AGE_MARGIN)
        all_triggers += len(hits)
        stocks_triggered += bool(hits)
        # Collapses
        for i in range(COLLAPSE_LOOKBACK, min(len(bars), MAX_AGE + 1)):
            peak = max(b.close for b in bars[i - COLLAPSE_LOOKBACK:i])
            if peak > 0 and bars[i].close <= 0.5 * peak:
                n_collapses += 1
                if any(i - LEAD_DAYS <= h < i for h in hits):
                    collapses_warned += 1
                break  # first collapse only
        # Precision of the first trigger
        if hits and hits[0] + OUTCOME_DAYS < len(bars):
            n_trig += 1
            c0 = bars[hits[0]].close
            if min(b.close for b in bars[hits[0] + 1:hits[0] + 1 + OUTCOME_DAYS]) <= 0.5 * c0:
                trig_halved += 1
        # Base rate: every recently listed stock-day with 30 days after it
        for i in range(WINDOW, min(len(bars) - OUTCOME_DAYS, MAX_AGE + 1)):
            if bars[i].close < MIN_PRICE:
                continue
            base_days += 1
            if min(b.close for b in bars[i + 1:i + 1 + OUTCOME_DAYS]) <= 0.5 * bars[i].close:
                base_halved += 1

    def share(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None
    n_all = conn.execute(select(func.count(func.distinct(db.bars.c.ticker)))).scalar()
    return {
        "first_day": days[0].isoformat(), "last_day": days[-1].isoformat(), "trading_days": len(days),
        "stocks": n_all, "recently_listed": len(young),
        "collapses": n_collapses, "collapses_warned": collapses_warned,
        "recall": share(collapses_warned, n_collapses),
        "first_triggers_scored": n_trig, "first_triggers_halved": trig_halved,
        "precision": share(trig_halved, n_trig),
        "base_rate_halved": share(base_halved, base_days), "base_stock_days": base_days,
        "trigger_days": all_triggers, "trigger_days_per_trading_day": share(all_triggers, len(days)),
        "stocks_triggered": stocks_triggered,
    }


def run(out: Path, log=print) -> dict:  # noqa: ANN001
    from .data.massive import MassiveData
    from .study import PLAN_HISTORY_DAYS, StudyData
    from .study_cases import CASES
    md = StudyData(MassiveData(), splits={})
    plan_start = date.today() - timedelta(days=PLAN_HISTORY_DAYS)
    design, held = [], []
    for c in CASES:
        log(f"design case {c['ticker']}")
        design.append(score_case(c, md, plan_start))
    for c in HELD_OUT:
        log(f"held-out case {c['ticker']}")
        held.append(score_case(c, md, plan_start))
    exclude = {c["ticker"] for c in CASES + HELD_OUT}
    from .ramp_leads import run_leads
    leads = run_leads(md, plan_start, exclude, log)
    with db.get_engine().connect() as conn:
        log("ordinary recent listings")
        dbt = database_test(conn, exclude)
    result = {"rule": RULE, "run_date": date.today().isoformat(), "design_cases": design,
              "held_out_cases": held, "forum_leads": leads, "recent_listings": dbt}
    out.mkdir(parents=True, exist_ok=True)
    (out / "ramp-test.json").write_text(json.dumps(result, indent=1, default=str))
    return result
