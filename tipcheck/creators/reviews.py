"""Apply the published call reviews (reviews/calls.csv) to the database.

The database lives in the Actions cache and can be rebuilt from scratch, which gives calls new
ids. So each decision is kept in the repo, matched to its call by source link, date, ticker and
direction, and applied again on every run. Calls with no decision stay pending and never
appear on the site. The rules every decision follows are in reviews/RULES.md.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import Connection

from .. import db

REVIEWS = Path(__file__).resolve().parents[2] / "reviews" / "calls.csv"
FIELDS = ["creator", "call_date", "ticker", "direction", "source_url", "decision", "reason", "reviewed"]
DECISIONS = {"approved", "rejected"}


def _key(source_url: str, call_date: str, ticker: str, direction: str) -> tuple[str, str, str, str]:
    return (source_url or "", call_date, ticker.upper(), direction)


def load(path: Path = REVIEWS) -> dict[tuple[str, str, str, str], dict]:
    if not path.exists():
        return {}
    out = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("decision") not in DECISIONS:
                continue
            out[_key(row["source_url"], row["call_date"], row["ticker"], row["direction"])] = row
    return out


def apply_reviews(conn: Connection, path: Path = REVIEWS) -> int:
    """Set each reviewed call's status. Returns how many calls changed."""
    reviews = load(path)
    if not reviews:
        return 0
    changed = 0
    for c in conn.execute(select(db.calls)).all():
        r = reviews.get(_key(c.source_url, c.call_date.isoformat(), c.ticker, c.direction))
        if not r:
            continue
        reason = (r.get("reason") or "")[:200] or None
        when = datetime.fromisoformat(r["reviewed"]).replace(tzinfo=timezone.utc) if r.get("reviewed") else None
        if c.status == r["decision"] and c.reject_reason == reason:
            continue
        conn.execute(db.calls.update().where(db.calls.c.id == c.id).values(
            status=r["decision"], reject_reason=reason, reviewed_at=when))
        changed += 1
    return changed


def export_calls(conn: Connection) -> list[dict]:
    """Every call with the post it came from, for review."""
    q = (select(db.calls, db.creators.c.name.label("creator"), db.creators.c.platform,
                db.creators.c.slug, db.creator_items.c.title.label("item_title"),
                db.creator_items.c.text.label("item_text"))
         .join(db.creators, db.creators.c.id == db.calls.c.creator_id)
         .outerjoin(db.creator_items, db.creator_items.c.id == db.calls.c.item_id)
         .order_by(db.creators.c.name, db.calls.c.call_date))
    rows = []
    for r in conn.execute(q):
        d = dict(r._mapping)
        for k, v in d.items():
            if hasattr(v, "isoformat"):
                d[k] = v.isoformat()
        rows.append(d)
    return rows
