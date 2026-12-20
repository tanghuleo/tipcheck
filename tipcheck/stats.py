"""Scoreboard statistics: does a flag carry information beyond "the stock spiked"?

Flagged stocks are compared with candidates from the same screen on the same days that the
detector scored low (the control group), and with one matched control each, chosen for a
similar one-day move and company size.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.engine import Connection

from . import db, store
from .detector.base import FLAG_THRESHOLD, WARN_THRESHOLD
from .outcomes import outcome_rows

BANDS = [(0, 19), (20, 34), (35, 59), (60, 79), (80, 100)]


@dataclass
class Group:
    n: int = 0
    median_ret: float | None = None
    share_fell_50: float | None = None
    share_up_25: float | None = None


@dataclass
class Scoreboard:
    horizon: int
    version: str | None
    flagged: Group
    control: Group
    diff_median: float | None = None
    diff_ci: tuple[float, float] | None = None
    lift_fell_50: float | None = None
    bands: list[dict] = field(default_factory=list)
    matched_n: int = 0
    matched_median_gap: float | None = None
    matched_share_worse: float | None = None
    median_days_to_peak: float | None = None
    median_days_to_halved: float | None = None
    regulatory: list[dict] = field(default_factory=list)
    tips_group: Group | None = None
    pending: int = 0
    first_day: object = None
    last_day: object = None
    total_flags: int = 0


def _group(rows: list[dict]) -> Group:
    if not rows:
        return Group()
    rets = [r["ret"] for r in rows]
    return Group(
        n=len(rows),
        median_ret=median(rets),
        share_fell_50=sum(bool(r["fell_50"]) for r in rows) / len(rows),
        share_up_25=sum(x >= 0.25 for x in rets) / len(rows),
    )


def bootstrap_diff(a: list[float], b: list[float], n: int = 2000, seed: int = 1) -> tuple[float, float] | None:
    if len(a) < 5 or len(b) < 5:
        return None
    rng = random.Random(seed)
    diffs = sorted(
        median(rng.choices(a, k=len(a))) - median(rng.choices(b, k=len(b))) for _ in range(n)
    )
    return diffs[int(0.025 * n)], diffs[int(0.975 * n) - 1]


def _match(flagged: list[dict], controls: list[dict]) -> list[tuple[dict, dict]]:
    by_day: dict = {}
    for c in controls:
        by_day.setdefault(c["scan_date"], []).append(c)
    pairs = []
    for f in flagged:
        pool = by_day.get(f["scan_date"], [])
        if not pool:
            continue

        def dist(c: dict) -> float:
            move = abs((f["pct_change"] or 0) - (c["pct_change"] or 0)) / 0.25
            if f["market_cap"] and c["market_cap"]:
                size = abs(math.log(f["market_cap"]) - math.log(c["market_cap"]))
            else:
                size = 1.0
            return move + size

        pairs.append((f, min(pool, key=dist)))
    return pairs


def first_in_episode(rows: list[dict], gap_days: int = 20) -> list[dict]:
    """Keep one row per stock per episode: a stock that scores again within `gap_days` of its
    previous scored day is the same move, and counting it twice would inflate the sample."""
    out, last_seen = [], {}
    for r in sorted(rows, key=lambda r: (r["ticker"], r["scan_date"])):
        prev = last_seen.get(r["ticker"])
        last_seen[r["ticker"]] = r["scan_date"]
        if prev is not None and (r["scan_date"] - prev).days <= gap_days:
            continue
        out.append(r)
    return out


def scoreboard(conn: Connection, horizon: int = 30, version: str | None = None,
               modes: tuple[str, ...] = ("live", "sample")) -> Scoreboard:
    rows = outcome_rows(conn, horizon, version, modes)
    flagged = first_in_episode([r for r in rows if r["score"] >= FLAG_THRESHOLD])
    control = first_in_episode([r for r in rows if r["score"] < WARN_THRESHOLD])
    sb = Scoreboard(horizon=horizon, version=version, flagged=_group(flagged), control=_group(control))

    if flagged and control:
        sb.diff_median = sb.flagged.median_ret - sb.control.median_ret
        sb.diff_ci = bootstrap_diff([r["ret"] for r in flagged], [r["ret"] for r in control])
        if sb.control.share_fell_50:
            sb.lift_fell_50 = sb.flagged.share_fell_50 / sb.control.share_fell_50

    for lo, hi in BANDS:
        band = first_in_episode([r for r in rows if lo <= r["score"] <= hi])
        g = _group(band)
        sb.bands.append({"label": f"{lo}-{hi}", "lo": lo, "hi": hi, "n": g.n,
                         "median_ret": g.median_ret, "share_fell_50": g.share_fell_50})

    pairs = _match(flagged, control)
    if pairs:
        gaps = [f["ret"] - c["ret"] for f, c in pairs]
        sb.matched_n = len(pairs)
        sb.matched_median_gap = median(gaps)
        sb.matched_share_worse = sum(g < 0 for g in gaps) / len(gaps)

    if flagged:
        sb.median_days_to_peak = median(r["days_to_peak"] for r in flagged)
        halved = [r["days_to_halved"] for r in flagged if r["days_to_halved"]]
        sb.median_days_to_halved = median(halved) if halved else None

    sb.regulatory = regulatory_matches(conn, version)
    sb.tips_group = tipped_outcomes(conn, horizon)

    q = select(db.scores.c.ticker, db.scores.c.scan_date).select_from(
        db.scores.join(db.scans, (db.scans.c.date == db.scores.c.scan_date)
                       & (db.scans.c.detector_version == db.scores.c.detector_version))
    ).where(db.scores.c.flagged.is_(True), db.scans.c.mode.in_(modes))
    if version:
        q = q.where(db.scores.c.detector_version == version)
    episodes = first_in_episode([dict(r._mapping) for r in conn.execute(q)])
    sb.total_flags = len(episodes)
    if episodes:
        sb.first_day = min(r["scan_date"] for r in episodes)
        sb.last_day = max(r["scan_date"] for r in episodes)
    sb.pending = max(0, sb.total_flags - sb.flagged.n)
    return sb


def regulatory_matches(conn: Connection, version: str | None = None) -> list[dict]:
    """Suspended or charged stocks that the detector had flagged before the event."""
    out = []
    evs = conn.execute(select(db.events).where(db.events.c.kind.in_(["suspension", "charge", "halt"]))).all()
    for e in evs:
        if not e.ticker:
            continue
        q = select(func.min(db.scores.c.scan_date)).where(
            db.scores.c.ticker == e.ticker, db.scores.c.flagged.is_(True), db.scores.c.scan_date <= e.date)
        if version:
            q = q.where(db.scores.c.detector_version == version)
        first = conn.execute(q).scalar()
        out.append({"ticker": e.ticker, "date": e.date, "kind": e.kind, "title": e.title, "url": e.url,
                    "flagged_on": first, "days_earlier": (e.date - first).days if first else None})
    return sorted(out, key=lambda r: r["date"], reverse=True)


def tipped_outcomes(conn: Connection, horizon: int, min_tips: int = 5) -> Group | None:
    """Stocks that 5+ people reported tips for within a week, and what they did next."""
    rows = conn.execute(
        select(db.tips.c.ticker, func.min(db.tips.c.date), func.count())
        .group_by(db.tips.c.ticker).having(func.count() >= min_tips)
    ).all()
    results = []
    for ticker, first, _ in rows:
        start = store.history(conn, ticker, first, 1)
        after = store.bars_after(conn, ticker, first, horizon)
        if not start or len(after) < horizon:
            continue
        c0 = start[-1].close
        results.append({"ret": after[-1].close / c0 - 1,
                        "fell_50": any(b.low <= c0 * 0.5 for b in after)})
    return _group(results) if results else None


def ticker_record(conn: Connection, horizon: int = 30) -> dict:
    """One-line track record shown on every verdict."""
    sb = scoreboard(conn, horizon)
    return {"n": sb.flagged.n, "median_ret": sb.flagged.median_ret,
            "control_median": sb.control.median_ret, "share_fell_50": sb.flagged.share_fell_50,
            "horizon": horizon}
