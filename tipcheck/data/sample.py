"""A fictional stock market for demos and tests.

Every ticker here is invented and contains a digit (for example K7RB), which real U.S.
listings don't use, so a sample page can never be mistaken for a real company. The market
mixes ordinary stocks, legitimate news-driven jumps, momentum spikes that fade a little,
and pump-and-dump schemes (quiet small company, sharp rise on no news, collapse), so the
detector and the scoreboard have something realistic to work on.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, timedelta

from .base import Bar, NewsItem, TickerInfo

BENCHMARK = "MKT0"

_SYL_A = ["Var", "Quel", "Ostr", "Bel", "Kor", "Tav", "Mer", "Zen", "Hal", "Nov", "Pyr", "Lum",
          "Cad", "Ser", "Vel", "Dra", "Ith", "Ord", "Fen", "Gal"]
_SYL_B = ["onix", "tra", "ivo", "anta", "ex", "ora", "ium", "yte", "ala", "eon", "is", "ar"]
_SECTORS = ["Bio", "Minerals", "Digital", "Energy", "Therapeutics", "Logistics", "Foods",
            "Networks", "Holdings", "Robotics"]
_LEGIT_NEWS = [
    "reports quarterly revenue up {n}% and raises full-year outlook",
    "agrees to be acquired at a {n}% premium",
    "wins FDA approval for lead product",
    "signs multi-year supply contract with national retailer",
]


@dataclass
class _Stock:
    ticker: str
    name: str
    shares: float
    price: float
    base_volume: float
    vol: float
    kind: str  # normal | legit | momentum | pump


def weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def last_weekday(on_or_before: date) -> date:
    d = on_or_before
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


class SampleMarket:
    name = "Sample market (fictional)"
    _shared: "SampleMarket | None" = None

    def __init__(self, end: date | None = None, days: int = 260, n_stocks: int = 420, seed: int = 7) -> None:
        end = last_weekday(end or date.today())
        self.days = weekdays(end - timedelta(days=int(days * 7 / 5) + 10), end)[-days:]
        self.rng = random.Random(seed)
        self.stocks: list[_Stock] = []
        self.bars: dict[date, list[Bar]] = {d: [] for d in self.days}
        self.news_items: dict[str, list[NewsItem]] = {}
        self._make_stocks(n_stocks)
        self._simulate()

    @classmethod
    def shared(cls) -> "SampleMarket":
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    # ---- generation -------------------------------------------------------------------
    def _ticker(self, used: set[str]) -> str:
        letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
        while True:
            t = (self.rng.choice(letters) + str(self.rng.randint(1, 9))
                 + self.rng.choice(letters) + self.rng.choice(letters))
            if t not in used:
                used.add(t)
                return t

    def _make_stocks(self, n: int) -> None:
        used: set[str] = {BENCHMARK}
        self.stocks.append(_Stock(BENCHMARK, "Sample Market Index Fund", 1e9, 400.0, 6e7, 0.009, "index"))
        for _ in range(n):
            small = self.rng.random() < 0.45
            price = math.exp(self.rng.uniform(math.log(0.8), math.log(12))) if small else \
                math.exp(self.rng.uniform(math.log(8), math.log(300)))
            shares = self.rng.uniform(4e6, 4e7) if small else self.rng.uniform(5e7, 2e9)
            name = (self.rng.choice(_SYL_A) + self.rng.choice(_SYL_B) + " "
                    + self.rng.choice(_SECTORS))
            self.stocks.append(_Stock(
                ticker=self._ticker(used), name=name, shares=shares, price=price,
                base_volume=shares * self.rng.uniform(0.002, 0.012),
                vol=self.rng.uniform(0.03, 0.07) if small else self.rng.uniform(0.012, 0.03),
                kind="normal",
            ))

    def _simulate(self) -> None:
        rng = self.rng
        n_days = len(self.days)
        # Schedule events: day index -> (kind, params). Leave 70 days of quiet history first.
        events: dict[str, list[tuple[int, str]]] = {}
        movers = [s for s in self.stocks if s.kind == "normal"]
        for s in movers:
            r = rng.random()
            small = s.shares < 5e7
            if small and r < 0.30:
                events.setdefault(s.ticker, []).append((rng.randint(70, n_days - 3), "pump"))
            elif r < 0.42:
                events.setdefault(s.ticker, []).append((rng.randint(70, n_days - 3), "legit"))
            elif r < 0.55:
                events.setdefault(s.ticker, []).append((rng.randint(70, n_days - 3), "momentum"))

        for s in self.stocks:
            price = s.price
            plan = {day: kind for day, kind in events.get(s.ticker, [])}
            if plan:
                s.kind = next(iter(plan.values()))
            # A pump target is quiet beforehand: low volatility and thin trading.
            quiet = s.kind == "pump"
            drift_days: dict[int, tuple[float, float]] = {}  # day -> (log return, volume mult)
            for start, kind in plan.items():
                if kind == "pump":
                    ramp = rng.randint(1, 4)
                    total = math.log(1 + rng.uniform(0.6, 2.5))
                    for k in range(ramp):
                        drift_days[start + k] = (total / ramp, rng.uniform(12, 60))
                    dump_len = rng.randint(4, 18)
                    fall = math.log(rng.uniform(0.12, 0.45))  # ends at 12-45% of peak
                    for k in range(dump_len):
                        drift_days[start + ramp + k] = (fall / dump_len, rng.uniform(3, 10) * (1 - k / dump_len) + 1)
                elif kind == "legit":
                    jump = math.log(1 + rng.uniform(0.22, 0.6))
                    drift_days[start] = (jump, rng.uniform(5, 15))
                    for k in range(1, 6):
                        drift_days[start + k] = (rng.uniform(-0.01, 0.015), rng.uniform(1.5, 3))
                    n = rng.randint(12, 45)
                    self.news_items.setdefault(s.ticker, []).append(NewsItem(
                        ticker=s.ticker, published=self.days[start],
                        title=f"{s.name} {rng.choice(_LEGIT_NEWS).format(n=n)}",
                        source="Sample Newswire", kind="news",
                    ))
                elif kind == "momentum":
                    jump = math.log(1 + rng.uniform(0.25, 0.7))
                    drift_days[start] = (jump, rng.uniform(5, 12))
                    fade = math.log(rng.uniform(0.75, 1.05))
                    for k in range(1, 11):
                        drift_days[start + k] = (fade / 10, rng.uniform(1.5, 3))

            for i, d in enumerate(self.days):
                vol = s.vol * (0.45 if quiet and i < min(plan or {n_days: 0}) else 1)
                vmult = 1.0
                if i in drift_days:
                    lr, vmult = drift_days[i]
                    lr += rng.gauss(0, vol * 0.5)
                else:
                    lr = rng.gauss(0.0002, vol)
                open_ = price * math.exp(rng.gauss(0, vol * 0.3))
                close = max(0.05, price * math.exp(lr))
                hi = max(open_, close) * (1 + abs(rng.gauss(0, vol * 0.5)))
                lo = min(open_, close) * (1 - abs(rng.gauss(0, vol * 0.5)))
                base = s.base_volume * (0.4 if quiet and i < min(plan or {n_days: 0}) else 1)
                volume = max(100.0, base * vmult * math.exp(rng.gauss(0, 0.35)))
                self.bars[d].append(Bar(s.ticker, d, round(open_, 4), round(hi, 4),
                                        round(max(0.01, lo), 4), round(close, 4), round(volume)))
                price = close
            s.price = price

    # ---- MarketData interface ------------------------------------------------------------
    def grouped_daily(self, day: date) -> list[Bar]:
        return list(self.bars.get(day, []))

    def ticker_info(self, ticker: str) -> TickerInfo | None:
        for s in self.stocks:
            if s.ticker == ticker:
                last_close = self.bars[self.days[-1]][self.stocks.index(s)].close
                return TickerInfo(ticker, s.name + " (fictional)", s.shares * last_close, s.shares,
                                  None, "SAMPLE")
        return None

    def info_on(self, ticker: str, day: date) -> TickerInfo | None:
        """Market cap as of a given day (used when backfilling history)."""
        for idx, s in enumerate(self.stocks):
            if s.ticker == ticker:
                close = self.bars[day][idx].close if day in self.bars else s.price
                return TickerInfo(ticker, s.name + " (fictional)", s.shares * close, s.shares,
                                  None, "SAMPLE")
        return None

    def news(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        return [n for n in self.news_items.get(ticker, []) if start <= n.published <= end]

    def kind_of(self, ticker: str) -> str:
        for s in self.stocks:
            if s.ticker == ticker:
                return s.kind
        return "unknown"
