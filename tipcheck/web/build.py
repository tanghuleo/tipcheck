"""Build the whole site as plain files for GitHub Pages: `python -m tipcheck build --out _site`.

Every page is rendered by the same FastAPI app the server uses, through its test client, so
the static site and the server can't drift apart. What changes on a static host:

* Stock pages are written for every stock worth a page: anything the nightly scan scored in
  the last 30 scans, anything ever flagged or promoted, and any stock whose own numbers show
  warning signs. Every other stock with prices goes into /api/index.json, and the 404 page
  shows it from there with a "no pump pattern" result.
* Verdicts come from the scan's stored scores where the scan scored the stock that day, so the
  pages match the public ledger. Other stocks are scored from stored prices. News is looked up
  only for the few of those that show warning signs (at most LIVE_NEWS_LIMIT); the rest are
  marked as news not checked, which holds them under the flag line.
* Tip counts, "were you going to buy?" and handles need a server, so they're hidden.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

from sqlalchemy import func, select

from . import tradingview

LIVE_NEWS_LIMIT = 15
RECENT_SCANS = 30


class OfflineMarket:
    """Market data for the build: prices from the database only. News and filings are looked
    up through the real source for tickers in `live`; for the rest, the news check reports that
    it didn't run, so the detector holds the stock under the flag line instead of guessing."""

    name = "offline"

    def __init__(self, real=None, live: set[str] | None = None):  # noqa: ANN001
        self.real = real
        self.live = live or set()

    def ticker_info(self, ticker: str):  # noqa: ANN201
        return None  # keep whatever the nightly scan cached

    def news(self, ticker: str, start: date, end: date):  # noqa: ANN201
        if self.real is not None and ticker in self.live:
            return self.real.news(ticker, start, end)
        from ..data.base import NewsItem
        return [NewsItem(ticker=ticker, published=end, title="not checked for this page",
                         source="news check", kind="error")]

    def share_sales(self, ticker: str, start: date, end: date):  # noqa: ANN201
        if self.real is not None and ticker in self.live:
            fn = getattr(self.real, "share_sales", None)
            return fn(ticker, start, end) if fn else None
        return None


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode()
    path.write_bytes(data)


def build(out: Path, live_news: bool = True) -> dict:
    from ..config import settings
    from fastapi.testclient import TestClient

    from .. import db, store
    from ..creators.score import all_cards
    from ..data.base import get_market_data
    from ..detector.base import LEVEL_TEXT, level_for
    from ..scan import check_ticker
    from . import app as web

    was_static = settings.static_site
    web.use_static(True)
    try:
        return _build(out, live_news, settings, web, db, store, all_cards, get_market_data,
                      LEVEL_TEXT, level_for, check_ticker, TestClient)
    finally:
        web.use_static(was_static)
        web._md = None


def _build(out, live_news, settings, web, db, store, all_cards, get_market_data,  # noqa: ANN001, ANN202
           LEVEL_TEXT, level_for, check_ticker, TestClient):
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    det = web.detector()
    real = None
    if live_news and settings.data_source != "sample":
        try:
            real = get_market_data()
        except Exception as exc:  # no key: build anyway, with news unchecked
            print(f"news lookups off: {exc}")
    web._exchanges = {}
    if real is not None and hasattr(real, "exchanges"):
        try:
            web._exchanges = real.exchanges()
        except Exception as exc:  # those pages go without a chart rather than show a wrong one
            print(f"exchange list failed: {exc}")
        print(f"exchanges known for {len(web._exchanges)} stocks")
    offline = OfflineMarket(real)
    web._md = offline

    with db.get_engine().connect() as conn:
        last_day = store.last_trading_day(conn)
        if last_day is None:
            raise RuntimeError("No prices in the database yet; run a scan first.")
        today = store.bars_on(conn, last_day)
        scan_days = [r[0] for r in conn.execute(
            select(db.scans.c.date).order_by(db.scans.c.date.desc()).limit(RECENT_SCANS))]
        notable = set(r[0] for r in conn.execute(
            select(db.scores.c.ticker).where(db.scores.c.scan_date.in_(scan_days)).distinct()))
        notable |= set(r[0] for r in conn.execute(
            select(db.scores.c.ticker).where(db.scores.c.flagged.is_(True)).distinct()))
        notable |= set(r[0] for r in conn.execute(
            select(db.calls.c.ticker).where(db.calls.c.status == "approved").distinct()))
        notable |= set(r[0] for r in conn.execute(select(db.events.c.ticker).distinct()))

        # Score every other stock from stored prices.
        index, warn_unscored = {}, []
        for t, bar in today.items():
            if t in notable:
                continue
            v = check_ticker(conn, offline, det, t, last_day)
            if v is None:
                continue
            if v.level != "clear":
                notable.add(t)
                warn_unscored.append((v.score, t))
                continue
            # The first two places held the price and day change, which the data plan doesn't
            # let us publish. They stay as nulls so older readers still find the score.
            index[t] = [None, None, v.score, tradingview.symbol(t, web._exchanges.get(t), bar.otc)]
        print(f"{len(index)} stocks with no warning signs, {len(notable)} get their own page")
        # Look up news for the highest-scoring of those, so their pages aren't left unchecked.
        if real is not None:
            offline.live = {t for _, t in sorted(warn_unscored, reverse=True)[:LIVE_NEWS_LIMIT]}
        notable &= set(today) | set(r[0] for r in conn.execute(
            select(db.scores.c.ticker).where(db.scores.c.flagged.is_(True)).distinct()))
        slugs: list[str] = []  # creator scorecards were dropped on Dec 22, 2026
        n_flags = conn.execute(select(func.count()).select_from(db.scores)
                               .where(db.scores.c.flagged.is_(True),
                                      db.scores.c.detector_version == det.version)).scalar() or 0
        record = web.record_line(conn)

    client = TestClient(web.app)

    def page(url: str, dest: str, ok=(200,)) -> bytes | None:  # noqa: ANN001
        r = client.get(url, follow_redirects=False)
        if r.status_code not in ok:
            print(f"skip {url}: {r.status_code}")
            return None
        _write(out / dest, r.content)
        return r.content

    for url, dest in [("/", "index.html"), ("/flagged", "flagged.html"), ("/scoreboard", "scoreboard.html"),
                      ("/scoreboard?h=5", "scoreboard/5.html"), ("/scoreboard?h=10", "scoreboard/10.html"),
                      ("/method", "method.html"), ("/tip", "tip.html"), ("/promoters", "promoters.html"),
                      ("/about", "about.html"), ("/privacy", "privacy.html"), ("/offline", "offline.html"),
                      ("/manifest.webmanifest", "manifest.webmanifest"), ("/sw.js", "sw.js"),
                      ("/robots.txt", "robots.txt"), ("/sitemap.xml", "sitemap.xml"),
                      ("/favicon.ico", "favicon.ico"), ("/favicon.svg", "favicon.svg"),
                      ("/apple-touch-icon.png", "apple-touch-icon.png"), ("/og.png", "og.png")]:
        page(url, dest)
    for p in range(2, max(1, -(-n_flags // 50)) + 1):
        page(f"/flagged?page={p}", f"flagged/{p}.html")
    for name in ("192", "512", "maskable-512", "apple-180"):
        page(f"/icons/{name}.png", f"icons/{name}.png")
    for s in slugs:
        page(f"/promoter/{s}", f"promoter/{s}.html")

    # The stock page, its JSON and its preview card all need the same view: work it out once.
    orig_view, memo = web.stock_view, {}

    def view_once(conn, ticker):  # noqa: ANN001, ANN202
        if ticker not in memo:
            memo[ticker] = orig_view(conn, ticker)
        return memo[ticker]

    web.stock_view = view_once
    built = 0
    try:
        for i, t in enumerate(sorted(notable)):
            memo.clear()
            if page(f"/stock/{t}", f"stock/{t}.html") is None:
                continue
            built += 1
            page(f"/api/check/{t}", f"api/check/{t}.json")
            if web.has_card(memo[t]):
                page(f"/card/{t}.png", f"card/{t}.png")
            if i and i % 250 == 0:
                print(f"{i} of {len(notable)} stock pages")
    finally:
        web.stock_view = orig_view

    # The 404 page doubles as the page for every stock without warning signs.
    with db.get_engine().connect():
        from starlette.requests import Request
        req = Request({"type": "http", "method": "GET", "path": "/404", "headers": [], "query_string": b"",
                       "server": ("localhost", 80), "scheme": "https", "root_path": "", "app": web.app})
        _write(out / "404.html", web.render(req, "notfound.html", status_code=404, canonical="").body)
    # /check?t=XYZ from the search box: send the browser on to /stock/XYZ.
    _write(out / "check.html", (out / "404.html").read_bytes())

    # Today's level for every stock with its own page, for the email-alert Worker (worker/).
    levels = {}
    for t in sorted(notable):
        f = out / "api" / "check" / f"{t}.json"
        if f.exists():
            c = json.loads(f.read_text())
            if c.get("known") and c.get("level") in ("warn", "pump"):
                levels[t] = [c["level"], c.get("score"), c.get("headline")]
    _write(out / "api/levels.json", json.dumps({
        "as_of": last_day.isoformat(), "as_of_text": web.nice_date(last_day), "levels": levels,
    }, separators=(",", ":")))
    _write(out / "api/index.json", json.dumps({
        "as_of": last_day.isoformat(), "as_of_text": web.nice_date(last_day),
        "site_url": settings.site_url, "detector_version": det.version, "record": record,
        "clear_text": LEVEL_TEXT[level_for(0)], "stocks": index,
    }, separators=(",", ":")))
    shutil.copytree(Path(web.HERE) / "static", out / "static", dirs_exist_ok=True)
    host = settings.site_url.split("://", 1)[-1].split("/", 1)[0]
    if host and "localhost" not in host and "." in host and not host.endswith("github.io"):
        _write(out / "CNAME", host + "\n")
    _write(out / ".nojekyll", "")
    summary = {"day": last_day.isoformat(), "stock_pages": built, "in_index": len(index),
               "news_looked_up": len(offline.live), "promoters": len(slugs)}
    print(f"static site: {summary}")
    return summary


__all__ = ["build", "OfflineMarket", "replace"]
