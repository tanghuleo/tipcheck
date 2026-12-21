"""Database tables (SQLAlchemy Core). SQLite for development, PostgreSQL in production.

Everything the public site shows is read from these tables, and the daily ledger files
are written from the same `scores` rows, so the site and the published evidence can't disagree.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, MetaData, String, Table,
    Text, UniqueConstraint, create_engine, event,
)
from sqlalchemy.engine import Engine

from .config import settings

metadata = MetaData()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# One row per stock per trading day, from the full-market daily file.
bars = Table(
    "bars", metadata,
    Column("ticker", String(16), primary_key=True),
    Column("date", Date, primary_key=True),
    Column("open", Float, nullable=False),
    Column("high", Float, nullable=False),
    Column("low", Float, nullable=False),
    Column("close", Float, nullable=False),
    Column("volume", Float, nullable=False),
    Column("otc", Boolean, default=False),
)

tickers = Table(
    "tickers", metadata,
    Column("ticker", String(16), primary_key=True),
    Column("name", String(200)),
    Column("market_cap", Float),
    Column("shares_outstanding", Float),
    Column("cik", String(12)),
    Column("exchange", String(40)),
    Column("security_type", String(16)),
    Column("updated_at", DateTime(timezone=True)),
)

# One row per daily scan. file_hash is the SHA-256 of the published ledger file.
scans = Table(
    "scans", metadata,
    Column("id", Integer, primary_key=True),
    Column("date", Date, nullable=False),
    Column("detector_version", String(40), nullable=False),
    Column("universe_size", Integer, nullable=False),
    Column("candidates", Integer, nullable=False),
    Column("flagged", Integer, nullable=False),
    # live = scanned on the day, before outcomes were known (the forward test)
    # replay = scored later from stored history (useful, but not evidence)
    # sample = the fictional demo market
    Column("mode", String(10), nullable=False, default="live"),
    Column("file_path", String(300)),
    Column("file_hash", String(64)),
    Column("commit", String(64)),
    Column("created_at", DateTime(timezone=True), default=utcnow),
    UniqueConstraint("date", "detector_version"),
)

# Every candidate the scan scored, flagged or not. Unflagged rows are the control group.
scores = Table(
    "scores", metadata,
    Column("id", Integer, primary_key=True),
    Column("scan_date", Date, nullable=False, index=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("detector_version", String(40), nullable=False),
    Column("score", Integer, nullable=False),
    Column("flagged", Boolean, nullable=False),
    Column("close", Float, nullable=False),
    Column("pct_change", Float),
    Column("rel_volume", Float),
    Column("market_cap", Float),
    Column("signals", JSON, nullable=False),
    Column("news", JSON),
    UniqueConstraint("scan_date", "ticker", "detector_version"),
)

# What happened after each score: 5, 10 and 30 trading days later.
outcomes = Table(
    "outcomes", metadata,
    Column("score_id", Integer, ForeignKey("scores.id"), primary_key=True),
    Column("horizon", Integer, primary_key=True),
    Column("end_date", Date),
    Column("ret", Float),
    Column("max_drawdown", Float),
    Column("max_runup", Float),
    Column("days_to_peak", Integer),
    Column("days_to_halved", Integer),
    Column("fell_50", Boolean),
    Column("delisted", Boolean, default=False),
)

# Tips pasted by users. Only the ticker, date and channel are stored, never the message.
tips = Table(
    "tips", metadata,
    Column("id", Integer, primary_key=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("date", Date, nullable=False),
    Column("channel", String(30), nullable=False),
    Column("device_hash", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), default=utcnow),
    UniqueConstraint("ticker", "date", "device_hash"),
)

# "Were you planning to buy?" answers after a check.
decisions = Table(
    "decisions", metadata,
    Column("id", Integer, primary_key=True),
    Column("ticker", String(16), nullable=False),
    Column("date", Date, nullable=False),
    Column("was_planning", Boolean, nullable=False),
    Column("still_planning", Boolean),
    Column("amount", Float),
    Column("device_hash", String(64), nullable=False),
    UniqueConstraint("ticker", "date", "device_hash"),
)

# Public credit: a user says they reported a stock, under a handle they chose.
credits = Table(
    "credits", metadata,
    Column("id", Integer, primary_key=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("date", Date, nullable=False),
    Column("handle", String(40), nullable=False),
    Column("device_hash", String(64), nullable=False),
    UniqueConstraint("ticker", "device_hash"),
)

# Outside events: SEC trading suspensions, exchange halts, Fair Fund claims processes.
events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True),
    Column("ticker", String(16), index=True),
    Column("company", String(200)),
    Column("date", Date, nullable=False),
    Column("kind", String(20), nullable=False),  # suspension | fair_fund | charge | halt
    Column("title", String(400)),
    Column("url", String(400)),
    UniqueConstraint("kind", "url"),
)

creators = Table(
    "creators", metadata,
    Column("id", Integer, primary_key=True),
    Column("slug", String(80), unique=True, nullable=False),
    Column("name", String(120), nullable=False),
    Column("platform", String(40)),
    Column("url", String(300)),
    Column("followers", Integer),
    Column("claimed", Boolean, default=False),
    Column("statement", Text),
)

creator_sources = Table(
    "creator_sources", metadata,
    Column("id", Integer, primary_key=True),
    Column("creator_id", Integer, ForeignKey("creators.id"), nullable=False),
    Column("kind", String(20), nullable=False),  # rss | youtube | reddit | x | manual
    Column("url", String(400), nullable=False),
    Column("last_checked", DateTime(timezone=True)),
)

creator_items = Table(
    "creator_items", metadata,
    Column("id", Integer, primary_key=True),
    Column("creator_id", Integer, ForeignKey("creators.id"), nullable=False),
    Column("url", String(400), unique=True, nullable=False),
    Column("title", String(400)),
    Column("published", Date),
    Column("text", Text),
    Column("audio_url", String(600)),
    Column("transcribed", Boolean, default=False),
    Column("extracted", Boolean, default=False),
)

# A dated stock call by a creator. Nothing is public until a person approves it.
calls = Table(
    "calls", metadata,
    Column("id", Integer, primary_key=True),
    Column("creator_id", Integer, ForeignKey("creators.id"), nullable=False),
    Column("item_id", Integer, ForeignKey("creator_items.id")),
    Column("ticker", String(16), nullable=False, index=True),
    Column("direction", String(8), nullable=False),  # up | down
    Column("call_date", Date, nullable=False),
    Column("horizon_days", Integer, default=90),
    Column("quote", Text),
    Column("source_url", String(400)),
    Column("status", String(12), nullable=False, default="pending"),  # pending | approved | rejected
    Column("extracted_by", String(40)),
    Column("reviewed_at", DateTime(timezone=True)),
    Column("reject_reason", String(200)),
)

# Error reports from the public ("this page is wrong").
corrections = Table(
    "corrections", metadata,
    Column("id", Integer, primary_key=True),
    Column("page", String(300), nullable=False),
    Column("message", Text, nullable=False),
    Column("contact", String(200)),
    Column("created_at", DateTime(timezone=True), default=utcnow),
    Column("resolved", Boolean, default=False),
)

_engine: Engine | None = None


def get_engine(url: str | None = None) -> Engine:
    global _engine
    if url is not None:
        eng = create_engine(url, future=True)
        _setup(eng)
        return eng
    if _engine is None:
        _engine = create_engine(settings.database_url, future=True)
        _setup(_engine)
    return _engine


def set_engine(engine: Engine) -> None:
    global _engine
    _engine = engine


def _setup(engine: Engine) -> None:
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _pragma(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    metadata.create_all(engine)
    _add_missing_columns(engine)


def _add_missing_columns(engine: Engine) -> None:
    """Add columns introduced after a database was first created (create_all skips them)."""
    from sqlalchemy import inspect, text
    have = {c["name"] for c in inspect(engine).get_columns("tickers")}
    if "security_type" not in have:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE tickers ADD COLUMN security_type VARCHAR(16)"))
    # "Latest trading day" and "list of trading days" read bars by date; without this index
    # each lookup scans every stored price (over a million rows after six months).
    with engine.begin() as conn:
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bars_date ON bars (date)"))


def today() -> date:
    return datetime.now(timezone.utc).date()
