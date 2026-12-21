"""Small query helpers shared by the scan, the outcome tracker and the website."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Connection

from . import db
from .data.base import Bar, TickerInfo


def upsert_bars(conn: Connection, rows: list[Bar]) -> None:
    if not rows:
        return
    day = rows[0].date
    conn.execute(db.bars.delete().where(db.bars.c.date == day))
    for i in range(0, len(rows), 2000):
        conn.execute(db.bars.insert(), [
            {"ticker": b.ticker, "date": b.date, "open": b.open, "high": b.high, "low": b.low,
             "close": b.close, "volume": b.volume, "otc": b.otc}
            for b in rows[i:i + 2000]
        ])


def trading_days(conn: Connection, start: date | None = None, end: date | None = None) -> list[date]:
    q = select(db.bars.c.date).distinct().order_by(db.bars.c.date)
    if start:
        q = q.where(db.bars.c.date >= start)
    if end:
        q = q.where(db.bars.c.date <= end)
    return [r[0] for r in conn.execute(q)]


def last_trading_day(conn: Connection) -> date | None:
    return conn.execute(select(func.max(db.bars.c.date))).scalar()


def bars_on(conn: Connection, day: date) -> dict[str, Bar]:
    rows = conn.execute(select(db.bars).where(db.bars.c.date == day))
    return {r.ticker: _bar(r) for r in rows}


def history(conn: Connection, ticker: str, end: date, n: int = 130) -> list[Bar]:
    rows = conn.execute(
        select(db.bars).where(and_(db.bars.c.ticker == ticker, db.bars.c.date <= end))
        .order_by(db.bars.c.date.desc()).limit(n)
    ).all()
    return [_bar(r) for r in reversed(rows)]


def bars_after(conn: Connection, ticker: str, start: date, n: int) -> list[Bar]:
    rows = conn.execute(
        select(db.bars).where(and_(db.bars.c.ticker == ticker, db.bars.c.date > start))
        .order_by(db.bars.c.date).limit(n)
    ).all()
    return [_bar(r) for r in rows]


def _bar(r) -> Bar:  # noqa: ANN001
    return Bar(r.ticker, r.date, r.open, r.high, r.low, r.close, r.volume, bool(r.otc))


def cached_info(conn: Connection, ticker: str) -> TickerInfo | None:
    r = conn.execute(select(db.tickers).where(db.tickers.c.ticker == ticker)).first()
    if not r:
        return None
    return TickerInfo(r.ticker, r.name, r.market_cap, r.shares_outstanding, r.cik, r.exchange,
                      r.security_type)


def info_is_fresh(conn: Connection, ticker: str, max_age_days: int = 7) -> bool:
    r = conn.execute(select(db.tickers.c.updated_at).where(db.tickers.c.ticker == ticker)).scalar()
    if r is None:
        return False
    if r.tzinfo is None:
        r = r.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - r < timedelta(days=max_age_days)


def save_info(conn: Connection, info: TickerInfo) -> None:
    conn.execute(db.tickers.delete().where(db.tickers.c.ticker == info.ticker))
    conn.execute(db.tickers.insert().values(
        ticker=info.ticker, name=info.name, market_cap=info.market_cap,
        shares_outstanding=info.shares_outstanding, cik=info.cik, exchange=info.exchange,
        security_type=info.security_type,
        updated_at=datetime.now(timezone.utc),
    ))


def known_ticker(conn: Connection, ticker: str) -> bool:
    return conn.execute(
        select(db.bars.c.ticker).where(db.bars.c.ticker == ticker).limit(1)
    ).first() is not None
