"""The detector interface.

Any engine that turns a stock's recent history into a score from 0 to 100 plus a list of
signals can run the site. The engine must be pure: same inputs, same output, and it may
only look at data dated on or before the scan date. Its `version` string is frozen into
every ledger row, so changing the rules means changing the version.
"""
from __future__ import annotations

import importlib
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Protocol

from ..data.base import Bar, NewsItem

FLAG_THRESHOLD = 60
WARN_THRESHOLD = 35


@dataclass
class StockContext:
    ticker: str
    day: date
    bars: list[Bar]  # oldest first, last bar is `day`
    market_cap: float | None = None
    shares_outstanding: float | None = None
    otc: bool = False
    news: list[NewsItem] = field(default_factory=list)
    name: str | None = None
    security_type: str | None = None  # CS, WARRANT, RIGHT, UNIT, PFD, ETF ... when known
    # None means the data source can't tell; the detector then adds no points.
    reverse_split: date | None = None  # latest reverse split on or before `day`
    reverse_split_known: bool = False
    share_sales: list[NewsItem] | None = None  # offering filings in the months before `day`

    @property
    def today(self) -> Bar:
        return self.bars[-1]


@dataclass
class Signal:
    key: str
    label: str
    fired: bool
    points: int
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Verdict:
    ticker: str
    day: date
    score: int
    signals: list[Signal]
    news_explains: bool
    explaining_news: list[str]
    version: str
    pct_change: float | None = None
    rel_volume: float | None = None
    # Every headline and filing the news check read, so a later review can see why news
    # did or didn't count: {"date", "source", "title", "counts"}.
    news_seen: list[dict] = field(default_factory=list)
    news_checked: bool = True  # False when a news source failed to answer

    @property
    def flagged(self) -> bool:
        return self.score >= FLAG_THRESHOLD

    @property
    def level(self) -> str:
        if self.score >= FLAG_THRESHOLD:
            return "pump"
        if self.score >= WARN_THRESHOLD:
            return "warn"
        return "clear"


def level_for(score: int | None) -> str:
    if score is None:
        return "none"
    if score >= FLAG_THRESHOLD:
        return "pump"
    if score >= WARN_THRESHOLD:
        return "warn"
    return "clear"


LEVEL_TEXT = {
    "pump": "Shows a pump-like pattern",
    "warn": "Some warning signs",
    "clear": "No pump pattern found",
    "none": "Not enough data",
}


class Detector(Protocol):
    version: str

    def score(self, ctx: StockContext) -> Verdict: ...


def load_detector(spec: str | None = None) -> Detector:
    """`core` for the scanner's rules (the default), `reference` for the simple built-in rules, or `package.module:callable` for another engine.
    The callable is called with no arguments and must return a Detector."""
    from ..config import settings

    spec = spec or settings.detector
    if spec == "core":
        from .core import CoreDetector
        return CoreDetector()
    if spec == "reference":
        from .reference import ReferenceDetector
        return ReferenceDetector()
    module_name, _, attr = spec.partition(":")
    factory = getattr(importlib.import_module(module_name), attr or "create_detector")
    return factory()
