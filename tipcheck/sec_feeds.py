"""Import outside events from the SEC.

- Trading suspensions: https://www.sec.gov/enforcement-litigation/trading-suspensions/rss
  The SEC lists suspensions by company name, not ticker, so names are matched to tickers
  through the SEC's own company_tickers.json. Unmatched names are stored without a ticker
  for a person to match by hand.
- Distributions to harmed investors (Fair Funds):
  https://www.sec.gov/enforcement-litigation/distributions-harmed-investors
  Case names are matched against companies the site has flagged, so people who checked
  those stocks can be told when a claims process opens.

Both parsers were checked against the live pages on Dec 21 2026 (25 suspensions, 290 case links).
The SEC changes its site layout from time to time, so recheck them if the counts drop to zero.

The SEC's ticker list only covers companies that still trade, and suspended companies are
often delisted soon after. Names it can't match are tried against the scan's own ticker list,
and suspensions saved without a ticker are matched again on later runs.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

import httpx
from sqlalchemy import select
from sqlalchemy.engine import Connection

from . import db
from .config import settings

SUSPENSIONS_RSS = "https://www.sec.gov/enforcement-litigation/trading-suspensions/rss"
DISTRIBUTIONS_PAGE = "https://www.sec.gov/enforcement-litigation/distributions-harmed-investors"

_SUFFIX = re.compile(r"\b(inc|corp|corporation|co|company|ltd|limited|plc|holdings?|group|llc|sa|nv|the)\b\.?", re.I)


def normalize(name: str) -> str:
    name = _SUFFIX.sub(" ", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def _client() -> httpx.Client:
    if not settings.sec_user_agent:
        raise RuntimeError("Set SEC_USER_AGENT to a name and contact email, as the SEC requires")
    return httpx.Client(headers={"User-Agent": settings.sec_user_agent}, timeout=30, follow_redirects=True)


def parse_suspensions_rss(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate")
        try:
            d = parsedate_to_datetime(pub).date() if pub else date.today()
        except (TypeError, ValueError):
            d = date.today()
        if title:
            out.append({"company": title, "date": d, "url": link, "title": f"SEC trading suspension: {title}"})
    return out


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):  # noqa: ANN001
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag == "a" and self._href is not None:
            text = " ".join("".join(self._text).split())
            if text:
                self.links.append((text, self._href))
            self._href = None


def parse_distribution_links(html: str) -> list[tuple[str, str]]:
    p = _LinkParser()
    p.feed(html)
    return [(t, h) for t, h in p.links if "distributions-harmed-investors/" in h or "/enforce/" in h]


def match_tickers(names: dict[str, str], company: str) -> str | None:
    """names: ticker -> company title. Exact normalized match only, to avoid false links."""
    target = normalize(company)
    hits = [t for t, n in names.items() if normalize(n) == target]
    return hits[0] if len(hits) == 1 else None


def import_all(conn: Connection) -> dict:
    client = _client()
    names_resp = client.get("https://www.sec.gov/files/company_tickers.json")
    names_resp.raise_for_status()
    names = {r["ticker"].upper(): r["title"] for r in names_resp.json().values()}
    added = {"suspension": 0, "fair_fund": 0}

    scan_names = {r.ticker: r.name for r in conn.execute(select(db.tickers.c.ticker, db.tickers.c.name)) if r.name}

    def ticker_for(company: str) -> str | None:
        return match_tickers(names, company) or match_tickers(scan_names, company)

    rss = client.get(SUSPENSIONS_RSS)
    rss.raise_for_status()
    for s in parse_suspensions_rss(rss.text):
        if _exists(conn, "suspension", s["url"]):
            continue
        conn.execute(db.events.insert().values(
            ticker=ticker_for(s["company"]), company=s["company"], date=s["date"],
            kind="suspension", title=s["title"], url=s["url"]))
        added["suspension"] += 1
    for row in conn.execute(select(db.events.c.id, db.events.c.company).where(
            (db.events.c.kind == "suspension") & db.events.c.ticker.is_(None))).all():
        t = ticker_for(row.company or "")
        if t:
            conn.execute(db.events.update().where(db.events.c.id == row.id).values(ticker=t))
            added["matched_later"] = added.get("matched_later", 0) + 1

    page = client.get(DISTRIBUTIONS_PAGE)
    page.raise_for_status()
    flagged_names = {
        r.ticker: r.name for r in conn.execute(
            select(db.tickers.c.ticker, db.tickers.c.name).where(
                db.tickers.c.ticker.in_(select(db.scores.c.ticker).where(db.scores.c.flagged.is_(True)))))
        if r.name
    }
    for text, href in parse_distribution_links(page.text):
        url = href if href.startswith("http") else "https://www.sec.gov" + href
        for ticker, name in flagged_names.items():
            if normalize(name) and normalize(name) in normalize(text):
                if not _exists(conn, "fair_fund", url):
                    conn.execute(db.events.insert().values(
                        ticker=ticker, company=name, date=date.today(), kind="fair_fund",
                        title=f"SEC distribution to harmed investors: {text}", url=url))
                    added["fair_fund"] += 1
    return added


def _exists(conn: Connection, kind: str, url: str) -> bool:
    return conn.execute(select(db.events.c.id).where(
        (db.events.c.kind == kind) & (db.events.c.url == url))).first() is not None
