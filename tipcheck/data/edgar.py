"""SEC EDGAR filings, through the SEC's free official JSON interfaces.

The SEC asks automated clients to send a User-Agent with a name and contact email and to
stay under 10 requests a second: https://www.sec.gov/os/accessing-edgar-data
"""
from __future__ import annotations

import time
from datetime import date

import httpx

from ..config import settings
from .base import NewsItem

# 8-K items that usually explain a big price move with real news.
MATERIAL_ITEMS = {
    "1.01": "material agreement",
    "2.01": "acquisition or sale of assets",
    "2.02": "results of operations",
    "5.01": "change in control",
    "7.01": "Regulation FD disclosure",
    "8.01": "other events",
}


class Edgar:
    def __init__(self, user_agent: str | None = None) -> None:
        ua = user_agent or settings.sec_user_agent
        if not ua:
            raise RuntimeError("Set SEC_USER_AGENT to a name and contact email, as the SEC requires")
        self.client = httpx.Client(headers={"User-Agent": ua}, timeout=30)
        self._ciks: dict[str, str] | None = None
        self._last = 0.0

    def _get(self, url: str) -> dict:
        wait = 0.15 - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        resp = self.client.get(url)
        resp.raise_for_status()
        return resp.json()

    def cik_map(self) -> dict[str, str]:
        if self._ciks is None:
            data = self._get("https://www.sec.gov/files/company_tickers.json")
            self._ciks = {
                row["ticker"].upper(): str(row["cik_str"]).zfill(10) for row in data.values()
            }
        return self._ciks

    def company_names(self) -> dict[str, str]:
        data = self._get("https://www.sec.gov/files/company_tickers.json")
        return {row["ticker"].upper(): row["title"] for row in data.values()}

    def filings(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        cik = self.cik_map().get(ticker.upper())
        if not cik:
            return []
        try:
            recent = self._get(f"https://data.sec.gov/submissions/CIK{cik}.json")["filings"]["recent"]
        except (httpx.HTTPError, KeyError):
            return []
        out = []
        for form, filed, items, acc, doc in zip(
            recent.get("form", []), recent.get("filingDate", []), recent.get("items", []),
            recent.get("accessionNumber", []), recent.get("primaryDocument", []),
        ):
            filed_d = date.fromisoformat(filed)
            if not (start <= filed_d <= end):
                continue
            if form not in {"8-K", "8-K/A", "10-Q", "10-K", "S-1", "S-3", "424B4", "424B5", "SC 13D", "SC TO-T"}:
                continue
            codes = tuple(i.strip() for i in (items or "").split(",") if i.strip())
            labels = [MATERIAL_ITEMS[c] for c in codes if c in MATERIAL_ITEMS]
            title = f"{form} filed" + (f": {', '.join(labels)}" if labels else "")
            url = (
                f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"
            )
            out.append(NewsItem(
                ticker=ticker, published=filed_d, title=title, source="SEC EDGAR",
                url=url, kind="filing", tags=(form, *codes),
            ))
        return out
