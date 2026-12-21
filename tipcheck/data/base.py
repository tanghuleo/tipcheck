"""Data adapter interface. The detector never talks to a data vendor directly, so the
vendor can change (Massive, Finviz, another provider) without touching detection code."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class Bar:
    ticker: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    otc: bool = False


@dataclass(frozen=True)
class TickerInfo:
    ticker: str
    name: str | None = None
    market_cap: float | None = None
    shares_outstanding: float | None = None
    cik: str | None = None
    exchange: str | None = None
    # Massive's security type: CS (common stock), WARRANT, RIGHT, UNIT, PFD, ETF, ...
    security_type: str | None = None


@dataclass(frozen=True)
class NewsItem:
    ticker: str
    published: date
    title: str
    source: str
    url: str = ""
    kind: str = "news"  # news | filing | error (the source did not answer)
    tags: tuple[str, ...] = field(default_factory=tuple)


class MarketData(Protocol):
    name: str

    def grouped_daily(self, day: date) -> list[Bar]:
        """Every stock's bar for one trading day. Empty list on a market holiday."""

    def ticker_info(self, ticker: str) -> TickerInfo | None:
        """Company name, size and identifiers, or None if unknown."""

    def news(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        """Headlines and filings for a ticker between two dates, inclusive. A source that
        fails adds one item with kind="error" instead of silently returning nothing."""

    # Optional (detectors treat a missing method as "unknown"):
    #   reverse_splits(start, end) -> dict[str, date]   latest reverse split per ticker
    #   share_sales(ticker, start, end) -> list[NewsItem]   offering filings


def get_market_data() -> MarketData:
    from ..config import settings

    if settings.data_source == "massive":
        from .massive import MassiveData
        return MassiveData()
    if settings.data_source == "sample":
        from .sample import SampleMarket
        return SampleMarket.shared()
    raise ValueError(f"Unknown DATA_SOURCE {settings.data_source!r}")
