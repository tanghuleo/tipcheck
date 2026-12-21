"""The daily scan.

1. Download every U.S. stock's bar for the day (one API call) and store it.
2. Screen for candidates with fixed, published rules (SCREEN below).
3. Score every candidate with the frozen detector, flagged or not.
4. Save the scores and write the day's ledger file with its SHA-256 fingerprint.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.engine import Connection

from . import db, ledger, store
from .data.base import MarketData, TickerInfo
from .detector.base import Detector, StockContext, Verdict

# The candidate screen is part of the frozen test: changing it changes what gets scored.
SCREEN = {
    "version": "screen-1.0",
    "min_day_change": 0.20,
    "min_close": 0.20,
    "min_dollar_volume": 200_000,
    "min_rel_volume": 3.0,
    "min_history_days": 30,
    "rel_volume_lookback": 50,
}


@dataclass
class ScanResult:
    day: date
    universe: int
    verdicts: list[Verdict]
    file_hash: str | None
    skipped: bool = False

    @property
    def flagged(self) -> list[Verdict]:
        return [v for v in self.verdicts if v.flagged]


def screen(conn: Connection, day: date) -> list[str]:
    today = store.bars_on(conn, day)
    prior_days = [d for d in store.trading_days(conn, end=day - timedelta(days=1))][-1:]
    if not prior_days:
        return []
    prev = store.bars_on(conn, prior_days[0])
    picks = []
    for t, b in today.items():
        p = prev.get(t)
        if not p or p.close <= 0:
            continue
        if b.close < SCREEN["min_close"] or b.close * b.volume < SCREEN["min_dollar_volume"]:
            continue
        if b.close / p.close - 1 < SCREEN["min_day_change"]:
            continue
        hist = store.history(conn, t, day, SCREEN["rel_volume_lookback"] + 1)
        if len(hist) < SCREEN["min_history_days"]:
            continue
        base = median(h.volume for h in hist[:-1])
        if base <= 0 or b.volume / base < SCREEN["min_rel_volume"]:
            continue
        picks.append(t)
    return sorted(picks)


SHARE_SALE_LOOKBACK_DAYS = 120
REVERSE_SPLIT_LOOKBACK_DAYS = 365


def reverse_splits(md: MarketData, day: date) -> dict[str, date] | None:
    """Every reverse split in the year up to `day`, or None if the source can't say."""
    fn = getattr(md, "reverse_splits", None)
    if fn is None:
        return None
    try:
        return fn(day - timedelta(days=REVERSE_SPLIT_LOOKBACK_DAYS), day)
    except Exception as exc:  # a failed lookup must not stop the scan; points are skipped
        print(f"reverse split lookup failed: {exc}")
        return None


def build_context(conn: Connection, md: MarketData, ticker: str, day: date,
                  refresh_info: bool = True,
                  splits: dict[str, date] | None = None) -> StockContext | None:
    hist = store.history(conn, ticker, day, 130)
    if len(hist) < 2 or hist[-1].date != day:
        return None
    info: TickerInfo | None = None
    info_on = getattr(md, "info_on", None)
    if info_on is not None:  # providers that know historical size (the sample market)
        info = info_on(ticker, day)
    else:
        info = store.cached_info(conn, ticker)
        stale = not store.info_is_fresh(conn, ticker) or (info is not None and info.security_type is None)
        if refresh_info and stale:
            fresh = md.ticker_info(ticker)
            if fresh:
                store.save_info(conn, fresh)
                info = fresh
    news = md.news(ticker, day - timedelta(days=7), day)
    sales_fn = getattr(md, "share_sales", None)
    sales = sales_fn(ticker, day - timedelta(days=SHARE_SALE_LOOKBACK_DAYS), day) if sales_fn else None
    return StockContext(
        ticker=ticker, day=day, bars=hist,
        market_cap=info.market_cap if info else None,
        shares_outstanding=info.shares_outstanding if info else None,
        otc=hist[-1].otc, news=news,
        name=info.name if info else None,
        security_type=info.security_type if info else None,
        reverse_split=splits.get(ticker) if splits is not None else None,
        reverse_split_known=splits is not None,
        share_sales=sales,
    )


def score_day(conn: Connection, md: MarketData, detector: Detector,
              day: date) -> list[tuple[StockContext, Verdict]]:
    out = []
    picks = screen(conn, day)
    splits = reverse_splits(md, day) if picks else None
    for t in picks:
        ctx = build_context(conn, md, t, day, splits=splits)
        if ctx is not None:
            out.append((ctx, detector.score(ctx)))
    return out


def run_scan(conn: Connection, md: MarketData, detector: Detector, day: date,
             mode: str = "live", fetch: bool = True, write_ledger: bool = True,
             ledger_dir=None) -> ScanResult:
    existing = conn.execute(select(db.scans).where(
        (db.scans.c.date == day) & (db.scans.c.detector_version == detector.version)
    )).first()
    if existing:
        return ScanResult(day, existing.universe_size, [], existing.file_hash, skipped=True)

    if fetch:
        day_bars = md.grouped_daily(day)
        if not day_bars:
            return ScanResult(day, 0, [], None, skipped=True)  # market holiday
        store.upsert_bars(conn, day_bars)
        universe = len(day_bars)
    else:
        universe = len(store.bars_on(conn, day))

    scored = score_day(conn, md, detector, day)
    verdicts = [v for _, v in scored]
    for ctx, v in scored:
        conn.execute(db.scores.insert().values(
            scan_date=day, ticker=v.ticker, detector_version=v.version, score=v.score,
            flagged=v.flagged, close=ctx.today.close, pct_change=v.pct_change,
            rel_volume=v.rel_volume, market_cap=ctx.market_cap,
            signals=[s.to_dict() for s in v.signals],
            news={"explains": v.news_explains, "items": v.explaining_news,
                  "seen": v.news_seen, "checked": v.news_checked},
        ))

    path, digest = None, None
    if write_ledger:
        payload = {
            "date": day.isoformat(),
            "detector_version": detector.version,
            "screen": SCREEN,
            "mode": mode,
            "universe_size": universe,
            "scores": [
                {
                    "ticker": v.ticker,
                    "score": v.score,
                    "flagged": v.flagged,
                    "close": round(ctx.today.close, 4),
                    "pct_change": round(v.pct_change or 0, 4),
                    "rel_volume": round(v.rel_volume or 0, 2),
                    "signals": sorted(s.key for s in v.signals if s.fired),
                    "news_explains": v.news_explains,
                    "news_checked": v.news_checked,
                    "news_seen": v.news_seen,
                }
                for ctx, v in sorted(scored, key=lambda cv: cv[1].ticker)
            ],
        }
        path, digest = ledger.write_day(day, detector.version, payload, ledger_dir)

    conn.execute(db.scans.insert().values(
        date=day, detector_version=detector.version, universe_size=universe,
        candidates=len(verdicts), flagged=sum(v.flagged for v in verdicts), mode=mode,
        file_path=str(path) if path else None, file_hash=digest,
    ))
    return ScanResult(day, universe, verdicts, digest)


def check_ticker(conn: Connection, md: MarketData, detector: Detector, ticker: str,
                 day: date | None = None) -> Verdict | None:
    """On-demand check for any stock, from the stored daily bars. Not part of the ledger."""
    day = day or store.last_trading_day(conn)
    if day is None:
        return None
    hist = store.history(conn, ticker, day, 1)
    if not hist:
        return None
    ctx = build_context(conn, md, ticker, hist[-1].date)
    if ctx is None or len(ctx.bars) < 21:
        return None
    return detector.score(ctx)
