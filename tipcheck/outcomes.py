"""Record what happened after every score: 5, 10 and 30 trading days later.

Returns are measured from the close on the scan day, which is the first price anyone
reading the flag that evening could act on.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import and_, select
from sqlalchemy.engine import Connection

from . import db, store

HORIZONS = (5, 10, 30)


def measure(close0: float, after: list, horizon: int) -> dict:
    window = after[:horizon]
    highs = [b.high for b in window]
    lows = [b.low for b in window]
    peak_i = max(range(len(highs)), key=highs.__getitem__)
    halved = next((i + 1 for i, lo in enumerate(lows) if lo <= close0 * 0.5), None)
    return {
        "end_date": window[-1].date,
        "ret": window[-1].close / close0 - 1,
        "max_drawdown": min(lows) / close0 - 1,
        "max_runup": max(highs) / close0 - 1,
        "days_to_peak": peak_i + 1,
        "days_to_halved": halved,
        "fell_50": halved is not None,
    }


def update_outcomes(conn: Connection, as_of: date | None = None) -> int:
    days = store.trading_days(conn, end=as_of)
    if not days:
        return 0
    index = {d: i for i, d in enumerate(days)}
    last_i = len(days) - 1
    done = {(r.score_id, r.horizon) for r in conn.execute(select(db.outcomes.c.score_id, db.outcomes.c.horizon))}
    written = 0
    for s in conn.execute(select(db.scores)).all():
        start_i = index.get(s.scan_date)
        if start_i is None:
            continue
        for h in HORIZONS:
            if (s.id, h) in done or last_i - start_i < h:
                continue
            after = store.bars_after(conn, s.ticker, s.scan_date, h)
            after = [b for b in after if as_of is None or b.date <= as_of]
            delisted = len(after) < h
            if not after:
                continue
            row = measure(s.close, after, h)
            conn.execute(db.outcomes.insert().values(score_id=s.id, horizon=h, delisted=delisted, **row))
            written += 1
    return written


def outcomes_for(conn: Connection, score_id: int) -> dict[int, dict]:
    rows = conn.execute(select(db.outcomes).where(db.outcomes.c.score_id == score_id)).all()
    return {r.horizon: dict(r._mapping) for r in rows}


def outcome_rows(conn: Connection, horizon: int, version: str | None = None,
                 modes: tuple[str, ...] = ("live", "sample")) -> list[dict]:
    q = (
        select(db.scores, db.outcomes.c.ret, db.outcomes.c.max_drawdown, db.outcomes.c.max_runup,
               db.outcomes.c.days_to_peak, db.outcomes.c.days_to_halved, db.outcomes.c.fell_50,
               db.outcomes.c.delisted, db.scans.c.mode)
        .join(db.outcomes, and_(db.outcomes.c.score_id == db.scores.c.id, db.outcomes.c.horizon == horizon))
        .join(db.scans, and_(db.scans.c.date == db.scores.c.scan_date,
                             db.scans.c.detector_version == db.scores.c.detector_version))
        .where(db.scans.c.mode.in_(modes))
    )
    if version:
        q = q.where(db.scores.c.detector_version == version)
    return [dict(r._mapping) for r in conn.execute(q)]
