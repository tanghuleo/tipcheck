"""Massive (formerly Polygon.io) adapter.

The free Basic plan allows 5 calls a minute. One grouped-daily call returns every U.S.
stock's bar for a day, so the full-market scan needs one call per trading day. Ticker
details and news are only fetched for the handful of stocks the scan scores.

Docs: https://massive.com/docs/rest/stocks/aggregates/daily-market-summary
"""
from __future__ import annotations

import time
from collections import deque
from datetime import date, datetime, timezone

import httpx

from ..config import settings
from .base import Bar, NewsItem, TickerInfo
from .edgar import Edgar
from .yahoo import YahooHeadlines


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = max(1, per_minute)
        self.calls: deque[float] = deque()

    def wait(self) -> None:
        now = time.monotonic()
        while self.calls and now - self.calls[0] > 60:
            self.calls.popleft()
        if len(self.calls) >= self.per_minute:
            time.sleep(60 - (now - self.calls[0]) + 0.5)
        self.calls.append(time.monotonic())


class MassiveData:
    name = "Massive"

    def __init__(self, api_key: str | None = None) -> None:
        key = api_key or settings.massive_api_key
        if not key:
            raise RuntimeError("Set MASSIVE_API_KEY to use DATA_SOURCE=massive")
        self.client = httpx.Client(
            base_url=settings.massive_base_url,
            headers={"Authorization": f"Bearer {key}"},
            timeout=60,
        )
        self.limiter = RateLimiter(settings.massive_calls_per_minute)
        self.edgar = Edgar() if settings.sec_user_agent else None
        self.yahoo = YahooHeadlines()

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(4):
            self.limiter.wait()
            resp = self.client.get(path, params=params)
            if resp.status_code == 429:
                time.sleep(15 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        resp.raise_for_status()
        return {}

    def grouped_daily(self, day: date) -> list[Bar]:
        data = self._get(
            f"/v2/aggs/grouped/locale/us/market/stocks/{day.isoformat()}",
            {"adjusted": "true", "include_otc": "true"},
        )
        out = []
        for r in data.get("results") or []:
            try:
                out.append(Bar(
                    ticker=r["T"], date=day, open=float(r["o"]), high=float(r["h"]),
                    low=float(r["l"]), close=float(r["c"]), volume=float(r.get("v") or 0),
                    otc=bool(r.get("otc", False)),
                ))
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def ticker_info(self, ticker: str) -> TickerInfo | None:
        try:
            r = self._get(f"/v3/reference/tickers/{ticker}").get("results") or {}
        except httpx.HTTPStatusError:
            return None
        if not r:
            return None
        return TickerInfo(
            ticker=ticker,
            name=r.get("name"),
            market_cap=r.get("market_cap"),
            shares_outstanding=r.get("share_class_shares_outstanding")
            or r.get("weighted_shares_outstanding"),
            cik=r.get("cik"),
            exchange=r.get("primary_exchange"),
            security_type=r.get("type"),
        )

    def news(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        items: list[NewsItem] = []
        try:
            data = self._get("/v2/reference/news", {
                "ticker": ticker,
                "published_utc.gte": start.isoformat(),
                "published_utc.lte": end.isoformat() + "T23:59:59Z",
                "limit": 50,
                "order": "desc",
            })
            for r in data.get("results") or []:
                published = datetime.fromisoformat(r["published_utc"].replace("Z", "+00:00"))
                items.append(NewsItem(
                    ticker=ticker,
                    published=published.astimezone(timezone.utc).date(),
                    title=r.get("title", ""),
                    source=(r.get("publisher") or {}).get("name", "News"),
                    url=r.get("article_url", ""),
                ))
        except httpx.HTTPError as exc:
            items.append(NewsItem(ticker=ticker, published=end, title=f"Massive news failed: {exc}"[:200],
                                  source="Massive", kind="error"))
        if self.edgar:
            items.extend(self.edgar.filings(ticker, start, end))
        if self.yahoo:
            seen = {n.title.strip().lower() for n in items}
            items.extend(n for n in self.yahoo.news(ticker, start, end)
                         if n.title.strip().lower() not in seen)
        return items

    def reverse_splits(self, start: date, end: date) -> dict[str, date]:
        """Latest reverse split per ticker with an execution date in [start, end].
        One call covers the whole market (Stocks Basic keeps two years of splits)."""
        out: dict[str, date] = {}
        data = self._get("/stocks/v1/splits", {
            "adjustment_type": "reverse_split",
            "execution_date.gte": start.isoformat(),
            "execution_date.lte": end.isoformat(),
            "limit": 5000,
        })
        pages = 0
        while True:
            for r in data.get("results") or []:
                try:
                    d = date.fromisoformat(r["execution_date"])
                    t = r["ticker"].upper()
                except (KeyError, TypeError, ValueError):
                    continue
                if t not in out or d > out[t]:
                    out[t] = d
            nxt = data.get("next_url")
            pages += 1
            if not nxt or pages >= 10:
                return out
            data = self._get(nxt)

    def exchanges(self) -> dict[str, str]:
        """The exchange code of every listed U.S. stock and fund, used to pick the right chart.
        About a dozen calls. Over-the-counter stocks aren't included; their bars say so."""
        out: dict[str, str] = {}
        data = self._get("/v3/reference/tickers", {"market": "stocks", "active": "true", "limit": 1000})
        for _ in range(40):
            for r in data.get("results") or []:
                if r.get("ticker") and r.get("primary_exchange"):
                    out[r["ticker"]] = r["primary_exchange"]
            nxt = data.get("next_url")
            if not nxt:
                break
            data = self._get(nxt)
        return out

    def share_sales(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        return self.edgar.share_sales(ticker, start, end) if self.edgar else []
