"""Yahoo Finance's free per-ticker headline feed (RSS), a second news source.

Massive's free news feed misses many small-company press releases. On December 18, 2026 it
had no headlines for TKLF (half-year results) or FFBW (a buyout), and both were flagged as
moves with no news. Yahoo's feed had both. The feed needs no key; if it fails, the scan
records that and carries on with the other sources.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date, timezone
from email.utils import parsedate_to_datetime

import httpx

from .base import NewsItem

FEED = "https://feeds.finance.yahoo.com/rss/2.0/headline"


class YahooHeadlines:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=20, headers={"User-Agent": "tipcheck/1.0"},
                                              follow_redirects=True)

    def news(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        try:
            resp = self.client.get(FEED, params={"s": ticker, "region": "US", "lang": "en-US"})
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
        except (httpx.HTTPError, ET.ParseError) as exc:
            return [NewsItem(ticker=ticker, published=end, title=f"Yahoo headlines failed: {exc}"[:200],
                             source="Yahoo Finance", kind="error", tags=("optional",))]
        out = []
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            when = item.findtext("pubDate")
            if not title or not when:
                continue
            try:
                published = parsedate_to_datetime(when).astimezone(timezone.utc).date()
            except (TypeError, ValueError):
                continue
            if start <= published <= end:
                out.append(NewsItem(ticker=ticker, published=published, title=title,
                                    source="Yahoo Finance", url=(item.findtext("link") or "").strip()))
        return out
