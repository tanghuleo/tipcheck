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


# Filings that mean a deal to buy the company is real: merger proxies and tender offers.
DEAL_FORMS = {"DEFM14A", "PREM14A", "SC TO-T", "SC 14D9"}

# Filings that register or price a sale of new shares. Shelf registrations (S-3, F-3) are
# left out: they only allow a later sale. A 424B prospectus is the sale itself, and S-1/F-1
# are new registrations, including the resale filings behind equity lines of credit.
SHARE_SALE_FORMS = {"S-1", "S-1/A", "F-1", "F-1/A", "424B1", "424B3", "424B4", "424B5"}

NEWS_FORMS = {"8-K", "8-K/A", "10-Q", "10-K", "S-1", "S-3", "424B4", "424B5", "SC 13D"} | DEAL_FORMS


class Edgar:
    def __init__(self, user_agent: str | None = None) -> None:
        ua = user_agent or settings.sec_user_agent
        if not ua:
            raise RuntimeError("Set SEC_USER_AGENT to a name and contact email, as the SEC requires")
        self.client = httpx.Client(headers={"User-Agent": ua}, timeout=30)
        self._ciks: dict[str, str] | None = None
        self._subs: dict[str, dict | None] = {}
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

    def _recent(self, cik: str) -> dict | None:
        if cik not in self._subs:
            try:
                self._subs[cik] = self._get(f"https://data.sec.gov/submissions/CIK{cik}.json")["filings"]["recent"]
            except (httpx.HTTPError, KeyError):
                self._subs[cik] = None
        return self._subs[cik]

    def _rows(self, ticker: str, start: date, end: date, forms: set[str]) -> list[NewsItem] | None:
        cik = self.cik_map().get(ticker.upper())
        if not cik:
            return []
        recent = self._recent(cik)
        if recent is None:
            return None
        out = []
        for form, filed, items, acc, doc in zip(
            recent.get("form", []), recent.get("filingDate", []), recent.get("items", []),
            recent.get("accessionNumber", []), recent.get("primaryDocument", []),
        ):
            filed_d = date.fromisoformat(filed)
            if not (start <= filed_d <= end) or form not in forms:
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

    def filings(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        rows = self._rows(ticker, start, end, NEWS_FORMS)
        if rows is None:
            return [NewsItem(ticker=ticker, published=end, title="SEC EDGAR did not answer",
                             source="SEC EDGAR", kind="error")]
        return rows

    def share_sales(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        return self._rows(ticker, start, end, SHARE_SALE_FORMS) or []
