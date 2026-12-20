"""Sanity checks any detector must pass before it is frozen for a test window."""
from __future__ import annotations

from dataclasses import replace

from ..data.sample import SampleMarket
from .base import Detector, StockContext


def check(detector: Detector, market: SampleMarket | None = None, samples: int = 300) -> list[str]:
    problems: list[str] = []
    m = market or SampleMarket(days=120, n_stocks=120, seed=11)
    days = m.days
    idx_of = {s.ticker: i for i, s in enumerate(m.stocks)}
    n = 0
    for day_i in range(60, len(days) - 5, 3):
        day = days[day_i]
        for t, i in list(idx_of.items())[:: max(1, len(idx_of) // 20)]:
            bars = [m.bars[d][i] for d in days[: day_i + 1]][-130:]
            info = m.info_on(t, day)
            ctx = StockContext(t, day, bars, info.market_cap if info else None, None, False,
                               m.news(t, days[day_i - 5], day))
            v = detector.score(ctx)
            if not 0 <= v.score <= 100:
                problems.append(f"{t} {day}: score {v.score} is outside 0-100")
            if v.version != detector.version:
                problems.append(f"{t} {day}: verdict version {v.version} != detector version {detector.version}")
            # The detector only ever receives bars up to the scan day, so it cannot see the
            # future. What it must also be is deterministic and leave its inputs untouched.
            snapshot = list(ctx.bars)
            again = detector.score(replace(ctx, bars=list(bars)))
            if again.score != v.score:
                problems.append(f"{t} {day}: the same inputs gave a different score (not deterministic)")
            if ctx.bars != snapshot:
                problems.append(f"{t} {day}: the detector changed its input data")
            n += 1
            if n >= samples:
                return problems
    return problems
