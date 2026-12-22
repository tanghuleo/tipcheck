"""Score approved creator calls against prices, the market and the detector.

Pump overlap rate: the share of a creator's calls on stocks the detector flagged within five
trading days of the call, before or after. It is a statement about the stocks' price
patterns, not about the creator's intent, and the site words it that way.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from sqlalchemy import select
from sqlalchemy.engine import Connection

from .. import db, store
from ..config import settings

OVERLAP_WINDOW = 5


def benchmark() -> str:
    return "MKT0" if settings.data_source == "sample" else os.environ.get("BENCHMARK", "SPY")


@dataclass
class CallResult:
    id: int
    ticker: str
    direction: str
    call_date: date
    quote: str
    source_url: str
    ret: float | None = None
    bench_ret: float | None = None
    excess: float | None = None
    right: bool | None = None
    flagged_near: date | None = None
    screened: bool = False  # the detector ran on at least one day near the call
    days_measured: int = 0


@dataclass
class ReportCard:
    creator: dict
    calls: list[CallResult] = field(default_factory=list)

    @property
    def scored(self) -> list[CallResult]:
        return [c for c in self.calls if c.excess is not None]

    @property
    def n(self) -> int:
        return len(self.calls)

    @property
    def median_excess(self) -> float | None:
        s = self.scored
        return median(c.excess for c in s) if s else None

    @property
    def hit_rate(self) -> float | None:
        s = self.scored
        return sum(bool(c.right) for c in s) / len(s) if s else None

    @property
    def screened(self) -> list[CallResult]:
        return [c for c in self.calls if c.screened]

    @property
    def overlap_rate(self) -> float | None:
        """Only calls made while the detector was running count: a call from before the first
        scan could never have been flagged, and counting it would make the rate look low."""
        s = self.screened
        return sum(c.flagged_near is not None for c in s) / len(s) if s else None


def _trading_offset(days: list[date], d: date, k: int) -> date | None:
    after = [x for x in days if x >= d]
    if not after:
        return None
    i = days.index(after[0]) + k
    return days[i] if 0 <= i < len(days) else None


def score_call(conn: Connection, row, days: list[date], bench: str) -> CallResult:  # noqa: ANN001
    c = CallResult(row.id, row.ticker, row.direction, row.call_date, row.quote or "", row.source_url or "")
    start_hist = store.history(conn, row.ticker, row.call_date, 1)
    bench_start = store.history(conn, bench, row.call_date, 1)
    horizon = max(1, round((row.horizon_days or 90) * 5 / 7))
    after = store.bars_after(conn, row.ticker, row.call_date, horizon)
    bench_after = store.bars_after(conn, bench, row.call_date, horizon)
    if start_hist and after and bench_start and bench_after:
        n = min(len(after), len(bench_after))
        c.days_measured = n
        c.ret = after[n - 1].close / start_hist[-1].close - 1
        c.bench_ret = bench_after[n - 1].close / bench_start[-1].close - 1
        signed = c.ret if row.direction == "up" else -c.ret
        signed_bench = c.bench_ret if row.direction == "up" else -c.bench_ret
        c.excess = signed - signed_bench
        c.right = c.excess > 0
    lo = _trading_offset(days, row.call_date, -OVERLAP_WINDOW) or row.call_date
    hi = _trading_offset(days, row.call_date, OVERLAP_WINDOW) or (days[-1] if days else row.call_date)
    c.screened = conn.execute(select(db.scans.c.date).where(
        db.scans.c.date >= lo, db.scans.c.date <= hi).limit(1)).first() is not None
    c.flagged_near = conn.execute(select(db.scores.c.scan_date).where(
        db.scores.c.ticker == row.ticker, db.scores.c.flagged.is_(True),
        db.scores.c.scan_date >= lo, db.scores.c.scan_date <= hi).order_by(db.scores.c.scan_date)).scalar()
    return c


def report_card(conn: Connection, creator_id: int) -> ReportCard | None:
    cr = conn.execute(select(db.creators).where(db.creators.c.id == creator_id)).first()
    if not cr:
        return None
    days = store.trading_days(conn)
    bench = benchmark()
    rows = conn.execute(select(db.calls).where(db.calls.c.creator_id == creator_id, db.calls.c.status == "approved")
                        .order_by(db.calls.c.call_date.desc())).all()
    return ReportCard(dict(cr._mapping), [score_call(conn, r, days, bench) for r in rows])


# A report card is public only after this many reviewed calls with a measured result, so one
# lucky or unlucky call doesn't define anyone. Communities never get one.
MIN_PUBLIC_CALLS = 10


def is_public(card: "ReportCard") -> bool:
    return card.creator.get("platform") != "community" and len(card.scored) >= MIN_PUBLIC_CALLS


def all_cards(conn: Connection, public_only: bool = True) -> list[ReportCard]:
    ids = [r.id for r in conn.execute(select(db.creators.c.id))]
    cards = [c for c in (report_card(conn, i) for i in ids) if c]
    return [c for c in cards if is_public(c)] if public_only else cards
